"""Grass stage 2: fills the plant settings table the PS3 build leaves empty. Input is never changed.
Args: IN.ELF OUT.ELF PLANTS.DAT SURFINFO.DAT   (apply after patch_grassprobe.py)

The call of the grass tables' reset (0x12f4c8, at 0x12f678) goes to a new routine that runs the reset, then for every
surface named in plants.dat calls the game's own allocator (0x12f458) and writes the slot and the three densities, the
only values the surviving triangle code reads. They are baked into the executable here; surface ids are the row numbers
of surfinfo.dat. Colours, sizes, models and textures belong to the drawing, not written yet."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst, plants, surfinfo = sys.argv[1:5]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
SITE, RESET, ALLOC = 0x12F678, 0x12F4C8, 0x12F458
CAVE = cavelib.cave(d, int(sys.argv[5], 0) if len(sys.argv) > 5 else 0x749900)   # legacy: 0x749B00 on top of the skin/cutscene patches

def rows(path, comment):
    for line in open(path, encoding="latin1"):
        words = line.split()
        if words and not words[0].startswith(comment):
            yield words

surfaces = [r[0].upper() for r in rows(surfinfo, "#")]
assert len(surfaces) == 179 and surfaces[0] == "DEFAULT" and surfaces[9] == "GRASS_SHORT_LUSH", "unexpected surfinfo.dat"
table = {}
for r in rows(plants, ";"):
    assert len(r) == 18, r
    sid, pcd, slot, density = surfaces.index(r[0].upper()), int(r[1]), int(r[2]), float(r[17])
    assert sid < 178 and 0 <= pcd < 3 and 0 <= slot < 4, r
    entry = table.setdefault(sid, [slot, [0.0, 0.0, 0.0]])
    assert entry[0] == slot, ("slot differs", r)
    entry[1][pcd] = density
assert 0 < len(table) <= 57, "the game has room for 57 surfaces"
records = b"".join(struct.pack(">BBH3f", sid, slot, 0, *dens) for sid, (slot, dens) in sorted(table.items()))

word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
li = lambda r, v: D(14, r, 0, v)
addi = lambda r, a, v: D(14, r, a, v)
lis = lambda r, v: D(15, r, 0, v)
ori = lambda r, s, v: D(24, s, r, v)
lwz = lambda r, off, a: D(32, r, a, off)
lbz = lambda r, off, a: D(34, r, a, off)
stw = lambda r, off, a: D(36, r, a, off)
sth = lambda r, off, a: D(44, r, a, off)
ld = lambda r, off, a: D(58, r, a, off)
std = lambda r, off, a: D(62, r, a, off)
stdu = lambda r, off, a: D(62, r, a, off) | 1
cmpwi = lambda r, v: D(11, 0, r, v)
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)
mflr, mtlr, blr, nop = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000

assert word(SITE) == bl(SITE, RESET), "not the call of the reset"

def build(data_at):
    code = []
    here = lambda: CAVE + 4 * len(code)
    code += [mflr, std(0, 16, 1), stdu(1, -0xA0, 1), std(31, 0x70, 1), std(30, 0x78, 1), std(29, 0x80, 1)]
    code += [bl(here(), RESET), nop, std(3, 0x88, 1)]
    code += [lis(31, data_at >> 16), ori(31, 31, data_at & 0xFFFF), li(30, len(table))]
    loop = len(code)
    code += [lbz(3, 0, 31), li(4, 0)]
    code += [bl(here(), ALLOC), nop, cmpwi(3, 0)]
    skip_at = len(code)
    code.append(0)
    code += [lbz(5, 1, 31), sth(5, 0, 3)]
    for i, off in enumerate((0x20, 0x48, 0x70)):
        code += [lwz(5, 4 + 4 * i, 31), stw(5, off, 3)]
    code[skip_at] = 16 << 26 | 12 << 21 | 2 << 16 | (4 * (len(code) - skip_at))   # beq past the writes
    code += [addi(31, 31, 16), addi(30, 30, -1), cmpwi(30, 0)]
    code.append(16 << 26 | 4 << 21 | 2 << 16 | ((4 * (loop - len(code))) & 0xFFFC))  # bne loop
    code += [ld(3, 0x88, 1), ld(31, 0x70, 1), ld(30, 0x78, 1), ld(29, 0x80, 1)]
    code += [addi(1, 1, 0xA0), ld(0, 16, 1), mtlr, blr]
    return code

data_at = CAVE + 4 * len(build(0))
code = build(data_at)
blob = struct.pack(">%dI" % len(code), *code) + records

cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, SITE - BASE, bl(SITE, CAVE))
open(dst, "wb").write(d)
print("%d surfaces, code %x, data %x, end %x" % (len(table), CAVE, data_at, CAVE + len(blob)))
