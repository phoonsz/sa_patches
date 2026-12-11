"""Right-stick camera in aircraft; the Hydra gets the car camera and a d-pad thrust lever (2026-12-11).
Args: IN.ELF OUT.ELF. Car, bike and boat cameras are NOT changed.

How the game picks a vehicle camera (CCam::Process_FollowCar_SA 0x30f5d0, android Camera.cpp):
  - settings row nType (r29, row = 0x7bbad4 + nType*0x3c: distances, heights, turn rates/caps, pitch limits):
    0 car (default, 0x30f730), RC car 5 (models 0x1b9 0x1d0 0x234 0x252), RC heli 6 (0x1d1 0x1f5), bike 1 (type 2 or
    sub-type 9), heli 2 (type 3), plane 3 (type 4) except the Vortex 0x21b -> 0, boat 4 (sub-type 5).
  - right stick: CPad::AimWeaponLeftRight / UpDown return 0 for the driver of a heli/plane, a flying RC vehicle, and
    (with a pad) any vehicle with hydraulics (+0x38c & 0x20000): there the right stick works the hydraulics, so
    lowriders cannot move the camera; a Phoenix or Sabre can.
  - fixed pitch (bFixAlphaAngle, model list 0x3107f8..0x31083c + hydraulics cars): dumper, packer, dozer, Hydra,
    cement, tow truck, forklift, tractor, RC Tiger, Andromada.
The Hydra was all three: plane row, no stick (aircraft + the game sets the hydraulics flag, its nozzles use that
field) and fixed pitch. Owner: give it the same camera as an ordinary car, change nothing for cars.

1. Right stick in aircraft. The aircraft test in AimWeaponLeftRight 0x34f058 / UpDown 0x34f350 (`lwz r3,
   0x5a0(r28)` at 0x34f0d4 / 0x34f3c0) becomes a branch past it (-> 0x34f120 / 0x34f404): helicopters and planes
   get the stick with their own (stock) camera. The hydraulics test (0x34f148 / 0x34f42c) is skipped for model 520
   only; lowriders keep it.
2. Hydra = car camera: the plane row choice (`cmpwi r3, 0x21b` at 0x30f840, the Vortex exception) also sends model
   520 to row 0, and 0x310818 `cmpwi r5, 0x208` (the Hydra in the fixed-pitch list) compares with 0x7fff instead.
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
v1.7.0: car cameras back to stock (the 360/offset/pull changes of 1.3-1.6 are gone).
"""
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
TS = 0xA77E1C                            # CTimer::ms_fTimeStep

# ---- checks on the original code -----------------------------------------------------------------------------------
for at in (0x34F0D4, 0x34F3C0):
    assert get(at) == 0x807C05A0, "not lwz r3,0x5a0(r28) at %x" % at
assert get(0x30F840) == cmpwi(3, 0x21B) and get(0x30F844) == 0x4082_0008 and get(0x30F848) == mr(27, 29), \
    "plane camera row choice moved"
assert get(0x30F730) == li(29, 0), "car row is not 0"
assert get(0x310818) == cmpwi(5, 0x208) and get(0x31081C) >> 26 == 16, "fixed-pitch model list moved"
assert get(0x588CB0) == cmpwi(3, 0x208) and get(0x588CB8) == 0x4BB55269, "Hydra nozzle input not found"
assert get(0x588F14) == lis(4, 0x7C) and get(0x588F1C) == lhz(3, 0x87C, 29), "nozzle clamp moved"
for entry, m in ((0x120250, 0xC), (0x1202D8, 0xD)):
    assert get(entry) == stdu(1, -0x80, 1) and get(entry + 0x14) == li(3, m), "radio function %x moved" % entry
assert struct.unpack_from(">i", d, cavelib.fileoff(d, 0x7C7F18))[0] == 1
for at_ in (0x34F148, 0x34F42C):
    assert get(at_) == lwz(3, 0x38C, 3) and get(at_ + 4) == 0x5463039C, "hydraulics test moved at %x" % at_

at = cavelib.cave(d)
a = Asm(at)
# constants
a.L("c_acc"); a.word(struct.unpack(">I", struct.pack(">f", 0.004))[0])
a.L("c_max"); a.word(struct.unpack(">I", struct.pack(">f", -0.15))[0])
CH, CL = hi_lo(a.labels["c_acc"])

# ---- 3. Hydra lever ----
LH, LL = hi_lo(LAST)
TH, TL = hi_lo(TS)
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


# ---- 1b. Hydra: skip the "hydraulics installed -> right stick is not the camera" rule ----
for name, after, ret0 in (("hyd_lr", 0x34F168, 0x34F158), ("hyd_ud", 0x34F444, 0x34F43C)):
    a.L(name)
    a(lhz(4, 0x22, 3), cmpwi(4, 0x208)); a.j("beq", name + "_on")
    a(lwz(3, 0x38C, 3), 21 << 26 | 3 << 21 | 3 << 16 | 0 << 11 | 14 << 6 | 14 << 1, cmpwi(3, 0)); a.j("beq", name + "_on")
    a.j("b", ret0)                                   # hydraulics: right stick is not the camera (as before)
    a.L(name + "_on")
    a.j("b", after)


# ---- 2. Hydra gets the car camera row (like the Vortex) ----
a.L("hyd_row")
a(cmpwi(3, 0x21B)); a.j("beq", "hyd_row_car")
a(cmpwi(3, 0x208)); a.j("beq", "hyd_row_car")
a.j("b", 0x30F84C)                                   # other planes: plane row
a.L("hyd_row_car")
a.j("b", 0x30F848)                                   # r27 = r29 = 0 (car row)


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
put(0x30F840, b(0x30F840, a.labels["hyd_row"]))
put(0x310818, cmpwi(5, 0x7FFF))                      # Hydra out of the fixed-pitch model list (no model 0x7fff)
put(0x34F148, b(0x34F148, a.labels["hyd_lr"]))
put(0x34F42C, b(0x34F42C, a.labels["hyd_ud"]))
put(0x588CB8, b(0x588CB8, a.labels["noz"]))
put(0x120250, b(0x120250, a.labels["rup"]))
put(0x1202D8, b(0x1202D8, a.labels["rdn"]))
open(dst, "wb").write(d)
print("vehicle camera: right stick in aircraft, Hydra uses the car camera; Hydra lever on d-pad Up/Down, radio on Left/Right "
      "(%d bytes at %x)" % (len(blob), at))
