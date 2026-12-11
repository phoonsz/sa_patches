"""Free camera (right stick) in every vehicle, also aircraft (2026-12-10). Args: IN.ELF OUT.ELF

PS3 CPad::AimWeaponLeftRight 0x34f058 and CPad::AimWeaponUpDown 0x34f350 (android Pad.cpp) return 0 for the driver of a
helicopter or plane (vehicle type +0x5a0 = 3 / 4) and for a flying RC vehicle, so CCam::Process_FollowCar_SA gets no
stick input there (Hydra, Dodo, Maverick...). The test starts at the `lwz r3, 0x5a0(r28)` after the passenger check;
it becomes a branch to the code after it (0x34f120 / 0x34f404). Kept: the hydraulics check (the right stick works
the hydraulics in a car that has them) and the passenger / disabled-controls checks. The Hydra keeps its fixed camera
height (CCam bFixAlphaAngle), so there the stick turns the camera left and right."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
for at, to in ((0x34F0D4, 0x34F120), (0x34F3C0, 0x34F404)):
    assert struct.unpack_from(">I", d, at - BASE)[0] == 0x807C05A0, "not lwz r3,0x5a0(r28) at %x" % at
    struct.pack_into(">I", d, at - BASE, 0x48000000 | (to - at))
open(dst, "wb").write(d)
print("vehicle camera: aircraft / RC checks skipped at 34f0d4, 34f3c0")
