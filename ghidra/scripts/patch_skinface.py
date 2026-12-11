"""Face and chest of the skin in cutscenes. Apply after patch_skinbones.py (uses its mark). Args: IN.ELF OUT.ELF

The cutscene animations are made for CJ's cutscene skeleton: it has no brow/jaw bones 6, 7, 8 (a bone without a track
gets no rotation at all, which folds the face), and its breast bones 301/302 hang from the upper arms, not from the
spine. For the marked clump (the player's skin) these five bones now get the model's own bind rotation, computed from
the skin's inverse bind matrices (skinface.c, built with clang), just before the frames are updated (call at 0x2afa88
in RpAnimBlendClumpUpdateAnimations)."""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
SITE, UPDATE = 0x2AFA88, 0x600C4
CAVE = cavelib.cave(d, 0x749500)
GET_SKIN, FIRST_ATOMIC = 0x4A09C, 0x60ACC8
LLVM = r"C:\msys64\ucrt64\bin"

word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to, link=0: 0x48000000 | ((to - at) & 0x03FFFFFC) | link
cond = lambda at, to, bo, bi: 16 << 26 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
BEQ, BNE, BLT = (12, 2), (4, 2), (12, 0)
MFLR, MTLR, BLR, NOP = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000

# --- compile the C part -------------------------------------------------------------------------------------------------
here = os.path.dirname(os.path.abspath(__file__))
with tempfile.TemporaryDirectory() as t:
    obj, raw = os.path.join(t, "s.o"), os.path.join(t, "s.bin")
    subprocess.run([os.path.join(LLVM, "clang.exe"), "--target=powerpc64-unknown-linux-gnu", "-mabi=elfv1", "-mcpu=970",
                    "-mno-altivec", "-mno-vsx", "-O1", "-ffreestanding", "-fno-pic", "-fno-jump-tables", "-fno-stack-protector",
                    "-fno-asynchronous-unwind-tables", "-fno-vectorize", "-fno-slp-vectorize", "-fno-math-errno",
                    "-c", os.path.join(here, "skinface.c"), "-o", obj], check=True)
    rel = subprocess.run([os.path.join(LLVM, "llvm-readelf.exe"), "-r", "-S", obj], capture_output=True, text=True).stdout
    assert ".rela.text" not in rel, "the C code needs relocations:\n" + rel
    subprocess.run([os.path.join(LLVM, "llvm-objcopy.exe"), "-O", "binary", "--only-section=.text.entry", obj, raw], check=True)
    body = open(raw, "rb").read()
assert body, "no code"

# --- stub(r3 = the clump's frame, r26 = clump), in place of the call of UPDATE -----------------------------------------
code, labels, fix = [], {}, []
def emit(w): code.append(w)
def at(): return CAVE + 4 * len(code)
def jump(label, kind): fix.append((len(code), label, kind)); code.append(0)
def clump_data(r): emit(D(15, r, 0, 0x79)); emit(D(32, r, r, 0x7644))

emit(0xF821FF71)                      # stdu r1,-144(r1)
emit(MFLR); emit(D(62, 0, 1, 160))
emit(D(62, 3, 1, 112))                # std r3,112(r1)
clump_data(4)
emit(D(32, 5, 4, 8)); emit(D(11, 0, 5, 3)); jump("out", BLT)
emit(D(32, 5, 4, 16))                 # frame data
emit(D(34, 6, 5, 49))                 # mark of the third bone
emit(D(11, 0, 6, 0x5A)); jump("out", BNE)
emit(D(24, 26, 3, 0))                 # mr r3,r26
emit(b(at(), FIRST_ATOMIC, 1)); emit(NOP)
emit(D(11, 0, 3, 0)); jump("out", BEQ)
emit(D(32, 3, 3, 24))
emit(b(at(), GET_SKIN, 1)); emit(NOP)
emit(D(11, 0, 3, 0)); jump("out", BEQ)
emit(D(32, 4, 3, 12))                 # inverse bind matrices
emit(D(32, 5, 3, 0))                  # bone count
clump_data(3)
jump("body", "call"); emit(NOP)
labels["out"] = at()
emit(D(58, 3, 1, 112))
emit(b(at(), UPDATE, 1)); emit(NOP)
emit(D(58, 0, 1, 160)); emit(MTLR)
emit(D(14, 1, 1, 144)); emit(BLR)
labels["body"] = (at() + 15) & ~15
while at() < labels["body"]:
    emit(NOP)

for i, name, kind in fix:
    a = CAVE + 4 * i
    code[i] = b(a, labels[name], 1) if kind == "call" else cond(a, labels[name], *kind)
blob = struct.pack(">%dI" % len(code), *code) + body

assert word(SITE) == b(SITE, UPDATE, 1), "not the expected call"
cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, SITE - BASE, b(SITE, CAVE, 1))
open(dst, "wb").write(d)
print("stub %x, body %x, end %x (%d bytes of C)" % (CAVE, labels["body"], CAVE + len(blob), len(body)))
