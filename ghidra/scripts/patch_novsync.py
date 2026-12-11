"""No vsync: frames are shown as soon as they are ready (may tear). Input is never changed. Args: IN.ELF OUT.ELF

What the PS3 does: the end-of-frame routine 0x18f7c compares the setting word 0x77e5f4 with the last mode it set
(0x7cbeb0) and, when they differ, calls cellGcmSetFlipMode(setting ? 2 VSYNC : 1 HSYNC). The setting is only read
(0x18fa0, 0x18fd0), never written, and starts as 1 in the data segment, so the game always flips on vblank: a frame
that misses its vblank waits for the next one (30 -> 15 fps at 1080p).
Change: the initial value of 0x77e5f4 becomes 0, so the first frame switches the flip mode to HSYNC (no vsync wait).
The rest of the frame pacing is unchanged (the CPU still waits until the GPU is at most one frame behind, 0x18f7c)."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
SETTING = 0x77E5F4


def off(va):
    ph, n = struct.unpack_from(">Q", d, 0x20)[0], struct.unpack_from(">H", d, 0x38)[0]
    for i in range(n):
        t, _, o, v, _, fs, _, _ = struct.unpack_from(">IIQQQQQQ", d, ph + i * 56)
        if t == 1 and v <= va < v + fs:
            return va - v + o
    raise SystemExit("0x%x is not in a loaded segment" % va)


word = lambda va: struct.unpack_from(">I", d, off(va))[0]
assert word(0x18F98) == 0x3C800078 and word(0x18FA0) == 0x8084E5F4, "not lis r4,0x78 / lwz r4,-0x1a0c(r4)"
assert word(0x18FB0) == 0x38600002 and word(0x18FBC) == 0x38600001, "not li r3,2 (vsync) / li r3,1 (hsync)"
assert word(SETTING) == 1, "vsync setting is not 1"
struct.pack_into(">I", d, off(SETTING), 0)
open(dst, "wb").write(d)
print("vsync setting 0x%x: 1 -> 0 (flip mode HSYNC)" % SETTING)
