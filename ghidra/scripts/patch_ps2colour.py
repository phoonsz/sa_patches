"""Screen colour filter as on the PS2. Input is never changed. Args: IN.ELF OUT.ELF   (after patch_grassdraw_ps2.py)

PS2 (SLUS_209.46, 0x514210 -> filter 0x51a670), per channel, from the two filter colours of timecyc.dat:
    out = src*rgb1/128 + src*rgb2/128 * a2/128          (rgb already scaled by the shade factor; a1 is not used)
PS3 (0x5e6d18) draws out = src*mult + add, with mult/add taken from data/colorcycle.dat and only the hue of the two
filter colours. This patch makes mult the PS2 value and add 0; colorcycle.dat then has no effect on the picture.
The PS3 loader doubles timecyc's alpha, so with the PS2 timecyc.dat (a2 = 127 -> 254):
    mult = (rgb1*256 + rgb2*a2_ps3) / 32768
Later effects of the same function (night vision, brightness setting, flashes) still apply on top."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
A1_LOAD, HOOK, BACK = 0x5E7470, 0x5E7580, 0x5E75B0
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to: 0x48000000 | ((to - at) & 0x03FFFFFC)
li = lambda r, v: D(14, r, 0, v)
lis = lambda r, v: D(15, r, 0, v)
stw = lambda r, off, a: D(36, r, a, off)
lfs = lambda f, off, a: D(48, f, a, off)
fmuls = lambda t, a, c: 59 << 26 | t << 21 | a << 16 | c << 6 | 25 << 1
fmr = lambda t, s: 63 << 26 | t << 21 | s << 11 | 72 << 1

assert word(A1_LOAD) == D(34, 7, 1, 0x73), "not lbz r7,0x73(r1)"
assert word(HOOK) == fmuls(2, 2, 6) and word(HOOK + 4) == fmuls(3, 3, 6), "not the hue normalisation"
assert word(BACK - 4) == fmuls(3, 6, 17), "not the end of the matrix gain"

CAVE = cavelib.cave(d)

# in: f2, f3, f7 = rgb1*256 + rgb2*a2 for R, G, B.  r3 and f6 are free here; f1 and f5 are still needed afterwards.
code = [lis(3, 0x3800), stw(3, 0x18, 1), lfs(6, 0x18, 1),       # 1/32768
        fmuls(20, 2, 6), fmuls(2, 3, 6), fmuls(3, 7, 6),        # mult R, G, B  (m00, m11, m22)
        li(3, 0), stw(3, 0x18, 1), lfs(6, 0x18, 1)]             # 0
code += [fmr(r, 6) for r in (23, 24, 19, 25, 26, 21, 27, 28, 22)]   # the other six entries and the three offsets
code.append(b(CAVE + 4 * len(code), BACK))
blob = struct.pack(">%dI" % len(code), *code)

cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, A1_LOAD - BASE, li(7, 256))
struct.pack_into(">I", d, HOOK - BASE, b(HOOK, CAVE))
open(dst, "wb").write(d)
print("cave %x..%x" % (CAVE, CAVE + len(blob)))
