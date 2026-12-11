"""The cutscene animation is built for the skin, not for csplay. Apply after patch_cutscene.py / patch_skinface.py.
Args: IN.ELF OUT.ELF

The cutscene loader builds the animation associations (0x2aa6b4) from the model named in the .cut file, "csplay": one
slot per bone, in csplay's own bone order. The actor wears slot 299 (patch_cutscene.py), so each of its bones got the
track of whatever bone sits at that position in csplay: arms and legs received lip and face rotations. The lookup of the
model by name (call at 0x2aa8b8) now returns the skin's model for "csplay" while the player uses slot 299. This is the
runtime form of what PC mods do by renaming csplay inside cuts.img."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
SITE, GET_MODEL_INFO, FIND_PLAYER, SLOT = 0x2AA8B8, 0x2A377C, 0x361574, 299
CAVE = cavelib.cave(d, 0x749900)
MODEL_INFOS = 0xA2A344

word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to, link=0: 0x48000000 | ((to - at) & 0x03FFFFFC) | link
cond = lambda at, to, bo, bi: 16 << 26 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
BEQ, BNE = (12, 2), (4, 2)
MFLR, MTLR, BLR, NOP = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000

code, labels, fix = [], {}, []
def emit(w): code.append(w)
def at(): return CAVE + 4 * len(code)
def jump(label, kind): fix.append((len(code), label, kind)); code.append(0)

emit(0xF821FF71)                      # stdu r1,-144(r1)
emit(MFLR); emit(D(62, 0, 1, 160))
emit(D(62, 3, 1, 112))                # std r3,112(r1)   name
emit(D(62, 4, 1, 120))                # std r4,120(r1)
for i, ch in enumerate(b"csplay"):    # any case
    emit(D(34, 5, 3, i))              # lbz r5,i(r3)
    emit(D(24, 5, 5, 0x20))           # ori r5,r5,0x20
    emit(D(11, 0, 5, ch)); jump("normal", BNE)
emit(D(34, 5, 3, 6))
emit(D(11, 0, 5, 0)); jump("normal", BNE)
emit(D(14, 3, 0, -1))
emit(b(at(), FIND_PLAYER, 1)); emit(NOP)
emit(D(11, 0, 3, 0)); jump("normal", BEQ)
emit(D(42, 5, 3, 0x22))               # model index
emit(D(11, 0, 5, SLOT)); jump("normal", BNE)
entry = MODEL_INFOS + 4 * SLOT
emit(D(15, 3, 0, (entry + 0x8000) >> 16))
emit(D(32, 3, 3, entry & 0xFFFF))     # the skin's model info
emit(D(11, 0, 3, 0)); jump("out", BNE)
labels["normal"] = at()
emit(D(58, 3, 1, 112)); emit(D(58, 4, 1, 120))
emit(b(at(), GET_MODEL_INFO, 1)); emit(NOP)
labels["out"] = at()
emit(D(58, 0, 1, 160)); emit(MTLR)
emit(D(14, 1, 1, 144)); emit(BLR)

for i, name, kind in fix:
    a = CAVE + 4 * i
    code[i] = cond(a, labels[name], *kind)
blob = struct.pack(">%dI" % len(code), *code)

assert word(SITE) == b(SITE, GET_MODEL_INFO, 1), "not the expected call"
cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, SITE - BASE, b(SITE, CAVE, 1))
open(dst, "wb").write(d)
print("lookup %x, end %x" % (CAVE, CAVE + len(blob)))
