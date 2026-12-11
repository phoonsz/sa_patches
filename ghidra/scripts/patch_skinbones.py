"""The skin keeps its own bone positions. Apply after patch_skin.py (and patch_cutscene.py). Args: IN.ELF OUT.ELF

Cutscene animations carry a position for every bone, made for CJ's body; on another model they tear the mesh apart.
1. RpAnimBlendClumpUpdateAnimations (0x2af640) asks for the geometry's skin before choosing the bone callback
   (calls at 0x2af8a4 and 0x2af9a8). A routine there marks the bones (byte 1 of each frame's flags, from the third bone:
   root and pelvis stay animated) when the geometry is the one of the player wearing the skin (model 299), else clears them.
2. In the two callbacks (0x2b0568, 0x2b0d50) the weight of the animated position (f29) is zeroed for a marked bone, so
   the bone gets the model's bind position. Rotations are untouched."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
SLOT, MARK = 299, 0x5A
CAVE = cavelib.cave(d, 0x749400)
GET_SKIN, FIRST_ATOMIC, FIND_PLAYER = 0x4A09C, 0x60ACC8, 0x361574
CLUMP_DATA_HI, CLUMP_DATA_LO = 0x79, 0x7644          # gpAnimBlendClumpData = 0x797644
SKIN_CALLS = (0x2AF8A4, 0x2AF9A8)
WEIGHT_SITES = (0x2B0804, 0x2B0FD4)
FMULS = 0xEC3D05B2                                   # fmuls f1,f29,f22

word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to, link=0: 0x48000000 | ((to - at) & 0x03FFFFFC) | link
cond = lambda at, to, bo, bi: 16 << 26 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
BEQ, BNE, BGE = (12, 2), (4, 2), (4, 0)
MFLR, MTLR, BLR, NOP = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000

for s in SKIN_CALLS:
    assert word(s) == b(s, GET_SKIN, 1), "not the call of RpSkinGeometryGetSkin at %x" % s
for s in WEIGHT_SITES:
    assert word(s) == FMULS, "not 'fmuls f1,f29,f22' at %x: %08x" % (s, word(s))

# --- mark(r3 = geometry) -> RpSkin* ------------------------------------------------------------------------------------
code, labels, fix = [], {}, []
def emit(w): code.append(w)
def here(): return CAVE + 4 * len(code)
def jump(label, kind): fix.append((len(code), label, kind)); code.append(0)
def label(n): labels[n] = here()

emit(0xF821FF71)                      # stdu r1,-144(r1)
emit(MFLR); emit(D(62, 0, 1, 160))    # std r0,160(r1)
emit(D(62, 3, 1, 112))                # std r3,112(r1)   geometry
emit(D(62, 30, 1, 128))               # std r30,128(r1)
emit(D(14, 30, 0, 0))                 # li r30,0         the mark
emit(D(14, 3, 0, -1))
emit(b(here(), FIND_PLAYER, 1)); emit(NOP)
emit(D(11, 0, 3, 0)); jump("apply", BEQ)
emit(D(42, 4, 3, 0x22))               # lha r4,0x22(r3)  model index
emit(D(11, 0, 4, SLOT)); jump("apply", BNE)
emit(D(32, 3, 3, 0x18))               # lwz r3,0x18(r3)  the player's clump
emit(D(11, 0, 3, 0)); jump("apply", BEQ)
emit(b(here(), FIRST_ATOMIC, 1)); emit(NOP)
emit(D(11, 0, 3, 0)); jump("apply", BEQ)
emit(D(32, 4, 3, 24))                 # lwz r4,24(r3)    its geometry
emit(D(58, 5, 1, 112))                # ld r5,112(r1)
emit(0x7C042840)                      # cmplw r4,r5
jump("apply", BNE)
emit(D(14, 30, 0, MARK))
label("apply")
emit(D(15, 3, 0, CLUMP_DATA_HI)); emit(D(32, 3, 3, CLUMP_DATA_LO))
emit(D(32, 4, 3, 8))                  # lwz r4,8(r3)     bone count
emit(D(32, 5, 3, 16))                 # lwz r5,16(r3)    frame data, 24 bytes each
emit(D(14, 6, 0, 2))                  # li r6,2
label("loop")
emit(0x7C062000)                      # cmpw r6,r4
jump("done", BGE)
emit(D(7, 7, 6, 24))                  # mulli r7,r6,24
emit(0x7CE72A14)                      # add r7,r7,r5
emit(D(38, 30, 7, 1))                 # stb r30,1(r7)
emit(D(14, 6, 6, 1))
jump("loop", None)
label("done")
emit(D(58, 3, 1, 112))                # ld r3,112(r1)
emit(b(here(), GET_SKIN, 1)); emit(NOP)
emit(D(58, 30, 1, 128))
emit(D(58, 0, 1, 160)); emit(MTLR)
emit(D(14, 1, 1, 144)); emit(BLR)

# --- weight: r31 = frame data, f29 = weight of the animated position ----------------------------------------------------
label("weight")
emit(D(34, 3, 31, 1))                 # lbz r3,1(r31)
emit(D(11, 0, 3, MARK)); jump("keep", BNE)
emit(0xEFBDE828)                      # fsubs f29,f29,f29
label("keep")
emit(FMULS); emit(BLR)

for i, name, kind in fix:
    at = CAVE + 4 * i
    code[i] = b(at, labels[name]) if kind is None else cond(at, labels[name], *kind)
blob = struct.pack(">%dI" % len(code), *code)

cavelib.commit(d, CAVE, blob)
for s in SKIN_CALLS:
    struct.pack_into(">I", d, s - BASE, b(s, CAVE, 1))
for s in WEIGHT_SITES:
    struct.pack_into(">I", d, s - BASE, b(s, labels["weight"], 1))
open(dst, "wb").write(d)
print("mark %x, weight %x, end %x (%d bytes)" % (CAVE, labels["weight"], CAVE + len(blob), len(blob)))
