"""PS2 draw distance: no mobile cap on the time-cycle far clip. Input is never changed. Args: IN.ELF OUT.ELF

PS2 / PC: CTimeCycle::CalcColoursForPoint takes the far clip from timecyc.dat as is (only the camera-height rule:
above z 200 it blends toward 1000, above 500 at most 1000).
Mobile (android TimeCycle.cpp:243-276) and PS3: far clip = min(far clip, cap), cap 450 / 625 / 700 / 800 from the
visuals setting and plane/heli. PS3 0x37c774 loads 800 (0x37c03c), 0x37c80c.. pick 625 / 700, and at 0x37c88c:
  lfs f1,80(r29) ; fsub f2,f1,f29 ; fsel f1,f2,f29,f1 ; stfs f1,80(r29)
This patch: fsel -> nop, so the stored far clip is the timecyc value (the PS2 timecyc.dat is in mods)."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
FSEL = 0x37C894
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
assert word(FSEL - 8) == 0xC03D0050 and word(FSEL - 4) == 0xFC41E828, "not lfs f1,80(r29) / fsub f2,f1,f29"
assert word(FSEL) == 0xFC220F6E and word(FSEL + 4) == 0xD03D0050, "not fsel f1,f2,f29,f1 / stfs f1,80(r29)"
assert struct.unpack_from(">4f", d, 0x37C03C - BASE) == (800.0, 450.0, 625.0, 700.0), "caps moved"
struct.pack_into(">I", d, FSEL - BASE, 0x60000000)
open(dst, "wb").write(d)
print("far clip cap removed at %x" % FSEL)
