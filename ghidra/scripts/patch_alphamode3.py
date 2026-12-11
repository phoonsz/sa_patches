"""Texture alphamode 3 = blending WITHOUT the alpha test. Input is never changed. Args: IN.ELF OUT.ELF

The texture bind 0x240b8 reads the texdb alphamode ((flags at +0x14) >> 8 & 15) and does
    blend      = (mode == 2)       -> glEnable/glDisable(GL_BLEND 0xBE2)
    alpha test = (mode != 0)       -> glEnable/glDisable(GL_ALPHA_TEST 0xBC0), i.e. shader key bit 1:
                                      clip when texture alpha < 0.2 (generator 0x50bb8)
The PS2 blends every grass texel (GS TEST AFAIL keeps the colour), so the faint blade edges must not be cut.
Unused mode 3 is made to mean: blend = 1, alpha test = 0. Modes 0, 1 and 2 keep their behaviour.
Other readers of the mode only test == 0 / != 0, so 3 counts as an alpha texture there (unk_078000, unk_128000)."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
AT, BACK = 0x240E8, 0x24120
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
b = lambda at, to: 0x48000000 | ((to - at) & 0x03FFFFFC)
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
addi = lambda t, a, v: D(14, t, a, v)
ori = lambda a, s, v: D(24, s, a, v)
xori = lambda a, s, v: D(26, s, a, v)
cntlzw = lambda a, s: 31 << 26 | s << 21 | a << 16 | 26 << 1
orr = lambda a, s, r: 31 << 26 | s << 21 | a << 16 | r << 11 | 444 << 1
is_set = lambda a, s: 21 << 26 | s << 21 | a << 16 | 27 << 11 | 31 << 6 | 31 << 1   # rlwinm a,s,27,31,31 (cntlzw>>5)

assert word(AT - 4) == 0x5463C73E, "not rlwinm r3,r3,24,28,31 (the alphamode)"
assert word(AT) == 0x3083FFFE and word(AT + 24) == b(AT + 24, BACK), "not the alphamode tests"

CAVE = cavelib.cave(d)

code = [addi(4, 3, -3), cntlzw(4, 4), is_set(4, 4),       # r4 = mode == 3
        addi(0, 3, -2), cntlzw(0, 0), is_set(0, 0),       # r0 = mode == 2
        orr(0, 0, 4),                                     # blend = mode 2 or 3
        cntlzw(31, 3), is_set(31, 31),                    # r31 = mode == 0
        orr(31, 31, 4), xori(31, 31, 1),                  # alpha test = not (mode 0 or 3)
        ori(4, 0, 0)]                                     # r4 = blend
code.append(b(CAVE + 4 * len(code), BACK))
blob = struct.pack(">%dI" % len(code), *code)

cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, AT - BASE, b(AT, CAVE))
open(dst, "wb").write(d)
print("cave %x..%x" % (CAVE, CAVE + len(blob)))
