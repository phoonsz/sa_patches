"""Free camera (right stick) in every vehicle, also aircraft, except the Hydra (2026-12-11). Args: IN.ELF OUT.ELF

PS3 CPad::AimWeaponLeftRight 0x34f058 and CPad::AimWeaponUpDown 0x34f350 (android Pad.cpp) return 0 for the driver of a
helicopter or plane (vehicle type +0x5a0 = 3 / 4) and for a flying RC vehicle, so CCam::Process_FollowCar_SA gets no
stick input there (Dodo, Maverick, Shamal, RC...). The test starts at the `lwz r3, 0x5a0(r28)` after the passenger check
(r28 = the player's vehicle, the player drives it) and is replaced with:
    lhz r3, 0x22(r28) ; cmpwi r3, 520 ; beq <return 0> ; b <after the test>
so only the Hydra (model 520) keeps the old behaviour.
Why the Hydra is kept (owner test 2026-12-11, v1.0.0 of this patch had no exception): its right stick already moves
the thrust nozzles (CPad::GetCarGunUpDown -> right stick Y, CAutomobile special-part code), and the plane camera on a
string pulls the view back behind the jet, so the camera shook back to the centre. In the Hydra, L1/R1 (modern) or
L2/R2 (classic) look left / right as before.
Kept: the hydraulics check (the right stick works the hydraulics in a car that has them) and the passenger /
disabled-controls checks."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
LHZ_MODEL, CMP_HYDRA = 0xA07C0022, 0x2C030208     # lhz r3,0x22(r28) ; cmpwi r3,520


def put(va, w):
    struct.pack_into(">I", d, va - BASE, w)


for at, ret0, after in ((0x34F0D4, 0x34F110, 0x34F120), (0x34F3C0, 0x34F3FC, 0x34F404)):
    assert struct.unpack_from(">I", d, at - BASE)[0] == 0x807C05A0, "not lwz r3,0x5a0(r28) at %x" % at
    put(at, LHZ_MODEL)
    put(at + 4, CMP_HYDRA)
    put(at + 8, 0x41820000 | ((ret0 - (at + 8)) & 0xFFFC))     # beq ret0
    put(at + 12, 0x48000000 | ((after - (at + 12)) & 0x03FFFFFC))  # b after
open(dst, "wb").write(d)
print("vehicle camera: aircraft / RC free, Hydra kept (34f0d4, 34f3c0)")
