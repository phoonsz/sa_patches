"""Control scheme for the PS3 EBOOT, fixed by the patch (2026-12-10). Args: IN.ELF OUT.ELF --modern | --classic

PS3 gameplay input is the mobile CHID mapping table (button -> action), built by CHID::CheckForInputChange 0xdddcc from
the "Control Scheme" setting (value at 0x7e5810, menu Settings > Redefine Controls; android MobileSettings 34):
  1 -> FUN_000e4e80 "ButtonsPS3" classic table = the PS2 layout (android CHIDJoystickPS3): Cross accelerate / sprint,
       Square brake / jump, Circle fire, Triangle enter, R1 handbrake / target, L3 horn / crouch, Select camera,
       d-pad up/down radio, L2/R2 look left/right and weapon switch.
  0 -> FUN_000e5a78 "Standard" table (the modern layout, R2 accelerate / L2 brake).
Six places read the setting (two table choosers 0xdde48 / 0xde6c4, the Xbox chooser 0xdf1bc and the three aim-button
checks 0xdf3ec / 0xdffb4 / 0xe0894, which test L2 for standard and L1 for classic). Each `lwz r3, 0x448(r3)` becomes
`li r3, V`, so the table, the aim checks and the help icons always agree, whatever the saved menu setting says.

Cheats (same in both schemes, as on the PS2): cheats read the PC-style CControllerState that FUN_00629a70 fills
(bits 0x10 L1, 0x20 R1, 0x40 L2, 0x80 R2) and the joystick code FUN_0032d664 reads as buttons 5-8 = L2, R2, L1, R1, so
L1/L2 and R1/R2 were swapped and PS2 cheat sequences failed. The six `li` immediates are swapped (as patch_pad.py, which
is retired); verified earlier with the jetpack cheat (Left Right L1 L2 R1 R2 Up Down Left Right)."""
import struct, sys

src, dst = sys.argv[1:3]
if ("--modern" in sys.argv) == ("--classic" in sys.argv):
    sys.exit("give --modern or --classic")
V = 1 if "--classic" in sys.argv else 0
d = bytearray(open(src, "rb").read())
BASE = 0x10000
LWZ_SETTING, LI_R3 = 0x80630448, 0x38600000
for va in (0xDDE48, 0xDE6C4, 0xDF1BC, 0xDF3EC, 0xDFFB4, 0xE0894):
    assert struct.unpack_from(">I", d, va - BASE)[0] == LWZ_SETTING, "not lwz r3,0x448(r3) at %x" % va
    struct.pack_into(">I", d, va - BASE, LI_R3 | V)


def li(rt, v):
    return 14 << 26 | rt << 21 | v


for site, rt, old, new in ((0x629C5C, 3, 32, 128), (0x629C88, 3, 16, 64), (0x629D68, 29, 16, 64), (0x629D7C, 29, 32, 128),
                           (0x629DF4, 3, 64, 16), (0x629E04, 3, 128, 32)):
    assert struct.unpack_from(">I", d, site - BASE)[0] == li(rt, old), "shoulder bit not as expected at %x" % site
    struct.pack_into(">I", d, site - BASE, li(rt, new))
open(dst, "wb").write(d)
print("control scheme fixed to %s (6 reads), cheat shoulder order fixed" % ("classic (PS2)" if V else "modern (standard)"))
