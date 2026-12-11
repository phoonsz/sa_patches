"""Makes cutscenes show the skin instead of CJ. Apply after patch_skin.py. Input is never changed. Args: IN.ELF OUT.ELF

1. The cutscene loader (0x3e15c0) gives the actor "csplay" model 1 (at 0x3e2458). While the player uses the skin slot (299),
   it now gets 299.
2. When the cutscene is deleted (0x3e2668) every actor's model is removed (call at 0x3e2c40). Slot 299 is now kept, since
   the player is still using it."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
LOAD_SITE, REMOVE_SITE = 0x3E2458, 0x3E2C40
FIND_PLAYER, REMOVE_MODEL = 0x361574, 0x197F70
SLOT = 299
CAVE = cavelib.cave(d, 0x749380)
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to, link=0: 0x48000000 | ((to - at) & 0x03FFFFFC) | link
cond = lambda at, to, bo, bi: 16 << 26 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
mflr, mtlr, blr, nop = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000
BEQ, BNE = (12, 2), (4, 2)

assert word(LOAD_SITE) == D(14, 4, 0, 1), "not 'li r4,1'"
assert word(REMOVE_SITE) == b(REMOVE_SITE, REMOVE_MODEL, 1), "not the call of RemoveModel"

at = lambda i: CAVE + 4 * i
done = 14
actor = [
    mflr, D(62, 0, 1, 16), D(62, 1, 1, -0x90) | 1, D(62, 3, 1, 0x70),   # keep r3 (offset into the model list)
    D(14, 3, 0, -1), b(at(5), FIND_PLAYER, 1), nop,
    D(14, 4, 0, 1),                                                   # 7  csplay by default
    D(11, 0, 3, 0), cond(at(9), at(done), *BEQ),
    D(42, 5, 3, 0x22), D(11, 0, 5, SLOT), cond(at(12), at(done), *BNE),
    D(14, 4, 0, SLOT),
    D(58, 3, 1, 0x70), D(14, 1, 1, 0x90), D(58, 0, 1, 16), mtlr, blr,  # 14 done
]
keep_at = CAVE + 4 * len(actor)
keep = [D(11, 0, 3, SLOT), cond(keep_at + 4, keep_at + 12, *BNE), blr, b(keep_at + 12, REMOVE_MODEL)]
blob = struct.pack(">%dI" % (len(actor) + len(keep)), *(actor + keep))

cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, LOAD_SITE - BASE, b(LOAD_SITE, CAVE, 1))
struct.pack_into(">I", d, REMOVE_SITE - BASE, b(REMOVE_SITE, keep_at, 1))
open(dst, "wb").write(d)
print("actor %x, keep %x, end %x" % (CAVE, keep_at, CAVE + len(blob)))
