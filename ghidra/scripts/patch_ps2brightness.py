"""Brightness setting as on the PS2: it changes only the ambient light. Input is never changed. Args: IN.ELF OUT.ELF

The PS3 applies the menu brightness (0x7e55d0, 60 = neutral) twice: to the time-cycle ambient colour (0x378000 area,
same formula as the PS2's 0x27a9cc rescaled), and again to the whole picture in the screen colour filter (0x5e6d18:
above 60 a grey lift of (B-60)*0.003125, below 60 a multiply by 0.75 + B/240). The PS2 has no screen step.
The filter's test `cmpwi r3,60; beq +0x9c` (0x5e78f0) becomes `b +0x9c`: the screen step is always skipped."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE, CMP, BEQ = 0x10000, 0x5E78F0, 0x5E78F4
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
assert word(CMP) == 0x2C03003C, "not cmpwi r3,60"
assert word(BEQ) == 0x4182009C, "not beq +0x9c"
struct.pack_into(">I", d, BEQ - BASE, 0x4800009C)
open(dst, "wb").write(d)
print("brightness screen step skipped at %x" % BEQ)
