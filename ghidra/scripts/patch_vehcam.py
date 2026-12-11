"""Free camera in every vehicle, the Hydra too; Hydra thrust lever on the d-pad (2026-12-11). Args: IN.ELF OUT.ELF

1. Right stick in aircraft (and the Hydra). PS3 CPad::AimWeaponLeftRight 0x34f058 / AimWeaponUpDown 0x34f350 (android Pad.cpp) return 0
   for the driver of a helicopter or plane (vehicle type +0x5a0 = 3 / 4) and for a flying RC vehicle. The test at
   `lwz r3, 0x5a0(r28)` becomes a branch past it (0x34f0d4 -> 0x34f120, 0x34f3c0 -> 0x34f404). The hydraulics,
   passenger and disabled-controls checks stay.
   With a pad both functions also return 0 when the vehicle has hydraulics (flags +0x38c & 0x20000, tests at
   0x34f148 / 0x34f42c): the right stick works the hydraulics. The game sets that flag on the Hydra (its nozzles
   use the hydraulics field), so its camera never moved even standing still (owner test 1.5.0); model 520 skips
   that test now (its nozzles are on the d-pad lever).
2. 360-degree look in every vehicle. CCam::Process_FollowCar_SA (0x30f5d0) is a camera on a string: each frame
   f27 = (target - Beta) / max(1, step) (0x3102cc..0x3102e0, target = direction from the trailing string point, so
   the view drifts behind the travel direction), and at 0x310af8 the stick is added: f2 = f25*f29 + f27, capped at
   the row's fDiffBetaCap (0x24(r20): car 0.2, plane 0.1, heli 0.05 rad per step) and smoothed into BetaSpeed. Moving,
   the pull grows with the angle, so a held stick could not turn the view past about 90 degrees (owner: cars
   limited to ~180 in front) and in fast aircraft it snapped back.
   Now the stick moves a kept offset O (0xa5fbe8, += f25*f29 per step, wrapped to +-pi) and the camera aims at
   target + O with the game's own pull and smoothing: f2 = wrap(f27*m + O) / m. Without the stick the view keeps O,
   so it can look sideways or backwards for good and still follows the vehicle; push the stick back to centre it.
   The string point itself is placed from Beta (history[0]/[1] at 0x3110e0/0x311100/0x31117c/0x31119c: sin/cos
   of 0x94(r26)); those four loads now read Beta - O, so the string follows the un-offset direction and the
   offset is stable (v1.5.0 aimed at target + O while the string followed Beta: the camera chased itself and spun
   for ever after any touch of the stick - owner test).
   O starts at 0 for each new vehicle (pointer in 0xa5fbe0). The cap becomes max(row cap, 0.2) so aircraft turn
   the view as fast as cars. Aircraft also keep the 1.3 pitch rule (no pitch pull while the stick moves up/down).
   f1 must not be touched here: it holds pow(fDiffBetaRate, step), read at 0x310b00 (v1.4.0 broke the smoothing
   by loading the time step into f1 - owner: "even worse"). Both statics are keyboard-camera statics, unused with
   a pad. f26 = 0.0 in this function.
3. Hydra thrust lever on d-pad Up / Down. CPlane::ProcessControlInputs (0x5885a8) moved the nozzles (+0x87c,
   0 = jet, 5000 = vertical) with the right stick Y; that branch (0x588cb8) now goes to new code: a lever with three
   positions, kept in the keyboard-only static 0x7c7f18 (1 at start; the PS3 has no keyboard):
     1 hover (start)  --Down-->  0 jet: nozzles swing to 0, like holding the right stick forward
     0 jet            --Up--->   1 hover: nozzles back to vertical
     1 hover          --Up--->   2 reverse: nozzles stay vertical and the jet is pushed backwards
                                 (0.004 x time step per step along -forward, up to 0.15 backwards)
     2 reverse        --Down-->  1 hover
   The nozzles move 25 x time step per step (the game's rate, about 4 s end to end). Buttons: CHID::IsReleased
   (0xdec1c) of RADIO_PREV_STATION (0xc, d-pad Up) / RADIO_NEXT_STATION (0xd, Down), the same in both PS3 tables.
   A different Hydra than last time (pointer kept in 0xa5fbd8, a keyboard-camera static) starts in hover.
4. Radio on d-pad Left / Right in the Hydra. CPad::ChangeStationUp/DownJustDown (0x120250 / 0x1202d8) read mapping
   0xc / 0xd; they are rewritten (same logic) to read VITAL_STATS (0xe, d-pad Left) / GANG_IGNORE (0x2b, Right) when
   FindPlayerVehicle (0x361354) is a Hydra (model 520).
v1.5.0 spun (string followed Beta) and kept the Hydra lock; v1.4.0 kept an angle but clobbered f1; v1.3.0 only stopped the pull while the stick was held; v1.1.0 left the Hydra out; v1.2.0 used the keyboard nozzle toggle on d-pad Right (owner: bad). Both replaced."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())


def get(va):
    return struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]


def put(va, w):
    struct.pack_into(">I", d, cavelib.fileoff(d, va), w)


# ---- tiny PPC assembler with labels -------------------------------------------------------------------------------
D = lambda op, t, a, imm: op << 26 | t << 21 | a << 16 | (imm & 0xFFFF)
A = lambda op, xo, t, a, b, c: op << 26 | t << 21 | a << 16 | b << 11 | c << 6 | xo << 1
li = lambda t, v: D(14, t, 0, v)
addi = lambda t, a, v: D(14, t, a, v)
lis = lambda t, v: D(15, t, 0, v)
ori = lambda t, a, v: D(24, a, t, v)          # ori t, a, v (rS = a)
mr = lambda t, a: ori(t, a, 0)
lwz = lambda t, o, a: D(32, t, a, o)
stw = lambda t, o, a: D(36, t, a, o)
lhz = lambda t, o, a: D(40, t, a, o)
sth = lambda t, o, a: D(44, t, a, o)
lfs = lambda t, o, a: D(48, t, a, o)
stfs = lambda t, o, a: D(52, t, a, o)
stfd = lambda t, o, a: D(54, t, a, o)
ld = lambda t, o, a: D(58, t, a, o & ~3)
std = lambda t, o, a: D(62, t, a, o & ~3)
stdu = lambda t, o, a: D(62, t, a, (o & ~3) | 1)
cmpwi = lambda a, v, cr=0: 11 << 26 | cr << 23 | a << 16 | (v & 0xFFFF)
cmpw = lambda a, b, cr=0: 31 << 26 | cr << 23 | a << 16 | b << 11
add = lambda t, a, b: 31 << 26 | t << 21 | a << 16 | b << 11 | 266 << 1
subf = lambda t, a, b: 31 << 26 | t << 21 | a << 16 | b << 11 | 40 << 1        # t = b - a
fmuls = lambda t, a, c: A(59, 25, t, a, 0, c)
fmadds = lambda t, a, c, b: A(59, 29, t, a, b, c)    # t = a*c + b
fnmsubs = lambda t, a, c, b: A(59, 30, t, a, b, c)   # t = b - a*c
fmr = lambda t, b: 63 << 26 | t << 21 | b << 11 | 72 << 1
fsubs = lambda t, a, b: A(59, 20, t, a, b, 0)
fadds = lambda t, a, b: A(59, 21, t, a, b, 0)
fdivs = lambda t, a, b: A(59, 18, t, a, b, 0)
fsel = lambda t, a, b, c: A(63, 23, t, a, b, c)     # t = a >= 0 ? c : b
fneg = lambda t, b: 63 << 26 | t << 21 | b << 11 | 40 << 1
fcmpu = lambda a, b, cr=0: 63 << 26 | cr << 23 | a << 16 | b << 11
fctiwz = lambda t, b: 63 << 26 | t << 21 | b << 11 | 15 << 1
MFLR0, MTLR0, BLR, NOP = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000
COND = {"beq": (12, 2), "bne": (4, 2), "blt": (12, 0), "bge": (4, 0), "bgt": (12, 1), "ble": (4, 1)}


class Asm:
    def __init__(self, at):
        self.at, self.code, self.labels, self.fix = at, [], {}, []

    def __call__(self, *ws):
        self.code.extend(ws)

    def here(self):
        return self.at + 4 * len(self.code)

    def L(self, n):
        self.labels[n] = self.here()

    def j(self, kind, target):            # b / bl / conditional, target = label name or address
        self.fix.append((len(self.code), kind, target))
        self.code.append(0)

    def word(self, v):
        self.code.append(v)

    def link(self):
        for i, kind, t in self.fix:
            to = self.labels[t] if isinstance(t, str) else t
            frm = self.at + 4 * i
            off = to - frm
            if kind in ("b", "bl"):
                assert -0x2000000 <= off < 0x2000000
                self.code[i] = 18 << 26 | (off & 0x03FFFFFC) | (kind == "bl")
            else:
                bo, bi = COND[kind]
                assert -0x8000 <= off < 0x8000
                self.code[i] = 16 << 26 | bo << 21 | bi << 16 | (off & 0xFFFC)
        return b"".join(struct.pack(">I", w) for w in self.code)


def hi_lo(va):
    return (va + 0x8000) >> 16, va & 0xFFFF


IS_RELEASED, IS_ANALOG, IS_MAPPED, TOUCH_RADIO = 0xDEC1C, 0xDEA20, 0xDE9B4, 0x104684
FIND_PLAYER_VEHICLE = 0x361354
STATE_HI, STATE = 0x7C, 0x7F18           # 0x7c7f18 lever (int), 0x7c7f04 nozzle limit (short), 0x7c7ee8 rate
LAST = 0xA5FBD8                          # last Hydra pointer
OFFSET = 0xA5FBE8                        # look offset (float), keyboard-camera static
CAMVEH = 0xA5FBE0                        # vehicle the offset belongs to (word over a keyboard-camera guard byte)
TS = 0xA77E1C                            # CTimer::ms_fTimeStep

# ---- checks on the original code -----------------------------------------------------------------------------------
for at in (0x34F0D4, 0x34F3C0):
    assert get(at) == 0x807C05A0, "not lwz r3,0x5a0(r28) at %x" % at
assert get(0x310AF8) == fmadds(2, 25, 29, 27) and get(0x310AFC) == lfs(27, 0x24, 20), "camera blend moved"
assert get(0x310AF0) >> 26 == 18 and get(0x310B00) == fmr(22, 1), "pow result not in f1 at 0x310b00"
assert get(0x310694) == stfs(1, 0x1D8, 1) and get(0x310CC0) == lfs(25, 0x1D8, 1), "camera pitch pull moved"
assert get(0x310840) == lwz(3, 0x59C, 31), "r31 is not the vehicle in the camera"
assert get(0x588CB0) == cmpwi(3, 0x208) and get(0x588CB8) == 0x4BB55269, "Hydra nozzle input not found"
assert get(0x588F14) == lis(4, 0x7C) and get(0x588F1C) == lhz(3, 0x87C, 29), "nozzle clamp moved"
for entry, m in ((0x120250, 0xC), (0x1202D8, 0xD)):
    assert get(entry) == stdu(1, -0x80, 1) and get(entry + 0x14) == li(3, m), "radio function %x moved" % entry
assert struct.unpack_from(">i", d, cavelib.fileoff(d, 0x7C7F18))[0] == 1
STRING_BETA = ((0x3110E0, 1), (0x311100, 2), (0x31117C, 1), (0x31119C, 2))
for at_, reg in STRING_BETA:
    assert get(at_) == lfs(reg, 0x94, 26) and get(at_ + 4) in (0x4B31D1DD, 0x4B31D1BD, 0x4B31D129, 0x4B31D109) or \
        get(at_) == lfs(reg, 0x94, 26), "Beta load for the string point moved at %x" % at_
for at_ in (0x34F148, 0x34F42C):
    assert get(at_) == lwz(3, 0x38C, 3) and get(at_ + 4) == 0x5463039C, "hydraulics test moved at %x" % at_

at = cavelib.cave(d)
a = Asm(at)
# constants
a.L("c_acc"); a.word(struct.unpack(">I", struct.pack(">f", 0.004))[0])
a.L("c_max"); a.word(struct.unpack(">I", struct.pack(">f", -0.15))[0])
for v in (1.0, 3.14159265, 6.28318531, 0.2):
    a.word(struct.unpack(">I", struct.pack(">f", v))[0])
CH, CL = hi_lo(a.labels["c_acc"])

LH, LL = hi_lo(LAST)
TH, TL = hi_lo(TS)
# ---- 2. camera: 360 degree look, kept as an offset from the string direction (every vehicle) ----
# Live here (0x310af8..0x310b00): f1 = pow(fDiffBetaRate, step) (used at 0x310b00!), f25 stick, f26 0.0, f27 pull,
# f28 pitch stick, f29 stick mult, r20 settings row, r31 vehicle. Free: r3-r10, f0, f3-f13.
OH, OL = hi_lo(OFFSET)
VH, VL = hi_lo(CAMVEH)
a.L("cam")
a(lis(6, TH), lfs(6, TL, 6), lis(10, CH), lfs(8, CL + 8, 10))      # f6 = time step, f8 = 1.0
a(fsubs(7, 6, 8), fsel(7, 7, 8, 6))                  # f7 = max(1, time step): the game divided f27 by it
a(lis(9, VH), lwz(4, VL, 9), cmpw(4, 31)); a.j("beq", "cam_same")
a(stw(31, VL, 9), stfs(26, OL, 9))                   # another vehicle: look straight behind again
a.L("cam_same")
a(lfs(10, CL + 12, 10), lfs(11, CL + 16, 10), fneg(12, 10))         # pi, 2 pi, -pi
a(lfs(9, OL, 9), fmadds(9, 25, 29, 9))               # offset += stick
a(fcmpu(9, 10)); a.j("ble", "cam_o1")
a(fsubs(9, 9, 11))
a.L("cam_o1")
a(fcmpu(9, 12)); a.j("bge", "cam_o2")
a(fadds(9, 9, 11))
a.L("cam_o2")
a(stfs(9, OL, 9))
a(fmadds(5, 27, 7, 9))                               # (target + offset) - Beta
a(fcmpu(5, 10)); a.j("ble", "cam_d1")
a(fsubs(5, 5, 11))
a.L("cam_d1")
a(fcmpu(5, 12)); a.j("bge", "cam_d2")
a(fadds(5, 5, 11))
a.L("cam_d2")
a(fdivs(2, 5, 7))                                    # f2 = what the game would have, aimed at target + offset
a(lwz(3, 0x5A0, 31), cmpwi(3, 3)); a.j("beq", "cam_air")
a(cmpwi(3, 4)); a.j("bne", "cam_cap")
a.L("cam_air")
a(fcmpu(28, 26)); a.j("beq", "cam_cap")
a(stfs(26, 0x1D8, 1))                                # aircraft: no pitch pull while the stick moves up/down
a.L("cam_cap")
a(lfs(27, 0x24, 20), lfs(12, CL + 20, 10), fsubs(13, 27, 12), fsel(27, 13, 12, 27))  # cap = max(row cap, 0.2)
a.j("b", 0x310B00)

# ---- 3. Hydra lever ----
a.L("noz")
a(lis(9, LH), lwz(4, LL, 9), cmpw(4, 29)); a.j("beq", "noz_same")
a(stw(29, LL, 9), li(4, 1), lis(8, STATE_HI), stw(4, STATE, 8))
a.L("noz_same")
a(li(3, 0xC)); a.j("bl", IS_RELEASED)
a(cmpwi(3, 0)); a.j("beq", "noz_noup")
a(lis(8, STATE_HI), lwz(4, STATE, 8), cmpwi(4, 2)); a.j("bge", "noz_noup")
a(addi(4, 4, 1), stw(4, STATE, 8))
a.L("noz_noup")
a(li(3, 0xD)); a.j("bl", IS_RELEASED)
a(cmpwi(3, 0)); a.j("beq", "noz_nodn")
a(lis(8, STATE_HI), lwz(4, STATE, 8), cmpwi(4, 0)); a.j("ble", "noz_nodn")
a(addi(4, 4, -1), stw(4, STATE, 8))
a.L("noz_nodn")
a(lis(8, STATE_HI), lwz(4, STATE, 8), lhz(5, 0x7F04, 8), cmpwi(4, 0)); a.j("bne", "noz_t")
a(li(5, 0))
a.L("noz_t")
a(lis(6, TH), lfs(1, TL, 6), lfs(2, 0x7EE8, 8), fmuls(1, 1, 2), fctiwz(1, 1), stfd(1, 0x18, 1), lwz(6, 0x1C, 1))
a(lhz(7, 0x87C, 29), sth(7, 0x87E, 29), cmpw(7, 5)); a.j("bge", "noz_down")
a(add(7, 7, 6), cmpw(7, 5)); a.j("ble", "noz_store")
a(mr(7, 5)); a.j("b", "noz_store")
a.L("noz_down")
a(subf(7, 6, 7), cmpw(7, 5)); a.j("bge", "noz_store")
a(mr(7, 5))
a.L("noz_store")
a(sth(7, 0x87C, 29), cmpwi(4, 2)); a.j("bne", "noz_done")
a(lwz(3, 0x14, 29), cmpwi(3, 0)); a.j("beq", "noz_done")
a(lfs(3, 0x10, 3), lfs(4, 0x14, 3), lfs(5, 0x18, 3), lfs(6, 0x44, 29), lfs(7, 0x48, 29), lfs(8, 0x4C, 29))
a(fmuls(9, 6, 3), fmadds(9, 7, 4, 9), fmadds(9, 8, 5, 9))
a(lis(10, CH), lfs(10, CL + 4, 10), fcmpu(9, 10)); a.j("ble", "noz_done")
a(lfs(11, CL, 10), lis(6, TH), lfs(1, TL, 6), fmuls(11, 11, 1))
a(fnmsubs(6, 3, 11, 6), fnmsubs(7, 4, 11, 7), fnmsubs(8, 5, 11, 8))
a(stfs(6, 0x44, 29), stfs(7, 0x48, 29), stfs(8, 0x4C, 29))
a.L("noz_done")
a.j("b", 0x588F14)


# ---- 2b. the string point follows Beta - offset (0x3110e0.. history[0], 0x31117c.. history[1]) ----
for reg in (1, 2):
    a.L("beta_f%d" % reg)
    a(lfs(reg, 0x94, 26), lis(9, OH), lfs(0, OL, 9), fsubs(reg, reg, 0), BLR)

# ---- 1b. Hydra: skip the "hydraulics installed -> right stick is not the camera" rule ----
for name, after, ret0 in (("hyd_lr", 0x34F168, 0x34F158), ("hyd_ud", 0x34F444, 0x34F43C)):
    a.L(name)
    a(lhz(4, 0x22, 3), cmpwi(4, 0x208)); a.j("beq", name + "_on")
    a(lwz(3, 0x38C, 3), 21 << 26 | 3 << 21 | 3 << 16 | 0 << 11 | 14 << 6 | 14 << 1, cmpwi(3, 0)); a.j("beq", name + "_on")
    a.j("b", ret0)                                   # hydraulics: right stick is not the camera (as before)
    a.L(name + "_on")
    a.j("b", after)


# ---- 4. radio wrappers ----
def radio(name, normal, hydra):
    a.L(name)
    a(stdu(1, -0x80, 1), MFLR0, std(0, 0x90, 1), std(31, 0x78, 1), std(30, 0x70, 1), mr(31, 3), li(30, normal))
    a(li(3, -1), li(4, 0)); a.j("bl", FIND_PLAYER_VEHICLE)
    a(cmpwi(3, 0)); a.j("beq", name + "_m")
    a(lhz(3, 0x22, 3), cmpwi(3, 0x208)); a.j("bne", name + "_m")
    a(li(30, hydra))
    a.L(name + "_m")
    a(mr(3, 30)); a.j("bl", IS_ANALOG)
    a(cmpwi(3, 0)); a.j("beq", name + "_d")
    a(mr(3, 30)); a.j("bl", IS_RELEASED)
    a.j("b", name + "_end")
    a.L(name + "_d")
    a(mr(3, 30)); a.j("bl", IS_MAPPED)
    a(cmpwi(3, 0)); a.j("beq", name + "_t")
    a(mr(3, 30)); a.j("bl", IS_RELEASED)
    a(cmpwi(3, 0)); a.j("beq", name + "_t")
    a(li(3, 1)); a.j("b", name + "_end")
    a.L(name + "_t")
    a(mr(3, 31)); a.j("bl", TOUCH_RADIO)
    a.L(name + "_end")
    a(ld(0, 0x90, 1), MTLR0, ld(31, 0x78, 1), ld(30, 0x70, 1), addi(1, 1, 0x80), BLR)


radio("rup", 0xC, 0xE)
radio("rdn", 0xD, 0x2B)
blob = a.link()
cavelib.commit(d, at, blob)

b = lambda frm, to: 18 << 26 | ((to - frm) & 0x03FFFFFC)
put(0x34F0D4, b(0x34F0D4, 0x34F120))
put(0x34F3C0, b(0x34F3C0, 0x34F404))
put(0x310AF8, b(0x310AF8, a.labels["cam"]))
bl_ = lambda frm, to: 18 << 26 | ((to - frm) & 0x03FFFFFC) | 1
for at_, reg in STRING_BETA:
    put(at_, bl_(at_, a.labels["beta_f%d" % reg]))
put(0x34F148, b(0x34F148, a.labels["hyd_lr"]))
put(0x34F42C, b(0x34F42C, a.labels["hyd_ud"]))
put(0x588CB8, b(0x588CB8, a.labels["noz"]))
put(0x120250, b(0x120250, a.labels["rup"]))
put(0x1202D8, b(0x1202D8, a.labels["rdn"]))
open(dst, "wb").write(d)
print("vehicle camera: 360 look kept as an offset in every vehicle; Hydra lever on d-pad Up/Down, radio on Left/Right "
      "(%d bytes at %x)" % (len(blob), at))
