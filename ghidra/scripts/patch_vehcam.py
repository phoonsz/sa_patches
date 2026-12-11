"""Free camera (right stick) in every vehicle, the Hydra too; Hydra nozzles on d-pad Right (2026-12-11). Args: IN.ELF OUT.ELF

1. PS3 CPad::AimWeaponLeftRight 0x34f058 and CPad::AimWeaponUpDown 0x34f350 (android Pad.cpp) return 0 for the driver
   of a helicopter or plane (vehicle type +0x5a0 = 3 / 4) and for a flying RC vehicle, so CCam::Process_FollowCar_SA
   gets no stick input there. The test starts at `lwz r3, 0x5a0(r28)` after the passenger check; it becomes a branch
   past the test (0x34f0d4 -> 0x34f120, 0x34f3c0 -> 0x34f404). Kept: the hydraulics, passenger and
   disabled-controls checks (the right stick still works car hydraulics).
2. The Hydra (model 520) turns its thrust nozzles (+0x87c, 0 = jet, 5000 = hover) in CPlane::ProcessControlInputs
   (0x5885a8). With a pad (CHID input type 0/1, 0x588cb8) the nozzles follow the right stick Y (0x34aa08), which
   now also turns the camera: in v1.0.0 the two fought and the view shook back to the centre (owner test).
   The game has a second way, used with a keyboard (input type 2, 0x588e48): the nozzles keep swinging in one
   direction (static 0x7c7f18 = +1 / -1, rate 25 per step, about 4 s end to end) and CHID::IsReleased(0x57 =
   FLIGHT_DESCEND) reverses it. The Hydra now always takes that way (0x588cb8: `b 0x588e48`), and the reverse key is
   mapping 0x2b GANG_IGNORE = d-pad Right in both PS3 tables (classic and standard); nothing else reads it in a
   vehicle. Like a VTOL switch: press Right -> jet mode, press again -> hover. The direction is a game-wide static,
   so a new Hydra keeps the last direction (as with the PC keyboard).
v1.1.0 (kept the Hydra out of part 1) is replaced by this."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000


def get(va):
    return struct.unpack_from(">I", d, va - BASE)[0]


def put(va, w):
    struct.pack_into(">I", d, va - BASE, w)


def b(at, to):
    return 0x48000000 | ((to - at) & 0x03FFFFFC)


for at, to in ((0x34F0D4, 0x34F120), (0x34F3C0, 0x34F404)):
    assert get(at) == 0x807C05A0, "not lwz r3,0x5a0(r28) at %x" % at
    put(at, b(at, to))

assert get(0x588CB0) == 0x2C030208 and get(0x588CB8) == 0x4BB55269, "Hydra input-type test not found"   # bl 0xddf20
assert get(0x588E48) == 0x3C60007C and get(0x588E98) == 0x38600057, "keyboard nozzle branch not found"
put(0x588CB8, b(0x588CB8, 0x588E48))
put(0x588E98, 0x3860002B)                     # li r3, GANG_IGNORE (d-pad Right)
open(dst, "wb").write(d)
print("vehicle camera: free in every vehicle; Hydra nozzles on d-pad Right")
