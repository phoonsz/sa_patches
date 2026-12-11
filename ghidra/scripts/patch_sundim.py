"""PS2 sun dimming (CCoronas::ScreenMult feeding the lights). Input is never changed. Args: IN.ELF OUT.ELF

PS2 SetLightsWithTimeOfDayColour (0x111330) multiplies the world ambient, the ped/car/object ambient and the
directional light by gp-17576, the value CCoronas::Update raises by 0.03 per tick up to 1 and the sun corona lowers by
0.06 per tick down to 0.6 while it is in view. So the picture darkens and the yellow glow takes over (the PS2 look).
On the PS3 the corona code writes that value at 0x7c95fc, but the lighting function (0x60c400) and one more reader
(0x37d60c, the 1/mult term of the PS2 0x27890c) read 0x7c95f8, which is 1.0 and never written. So the dimming never
reaches the lights. This patch changes the 8 lfs offsets 0x95f8 -> 0x95fc."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
SITES = [0x37D60C, 0x60C454, 0x60C468, 0x60C480, 0x60C498, 0x60C4C0, 0x60C4DC, 0x60C56C]
assert struct.unpack_from(">f", d, 0x7C95FC - BASE)[0] == 1.0 and struct.unpack_from(">f", d, 0x7C95F8 - BASE)[0] == 1.0
for va in SITES:
    x = word(va)
    assert x >> 26 == 48 and (x & 0xFFFF) == 0x95F8, "unexpected word at %x: %08x" % (va, x)
    struct.pack_into(">I", d, va - BASE, (x & 0xFFFF0000) | 0x95FC)
open(dst, "wb").write(d)
print("patched", len(SITES), "loads")
