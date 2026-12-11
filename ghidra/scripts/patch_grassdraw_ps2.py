"""Grass drawing as on the PS2: compiles ../grassdraw/grass_ps2.rs and calls it from RenderScene (0x344b20) where the empty
CPlantMgr::Render (0x12f27c) was called. Input is never changed.
Args: IN.ELF OUT.ELF PLANTS.DAT SURFINFO.DAT WORKDIR   (apply after patch_plants.py; give the PS2 PLANTS.DAT)
Needs `rustup target add powerpc64-unknown-linux-gnu`."""
import json, os, struct, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst, plants, surfinfo, work = sys.argv[1:6]
# --no-submit (diagnostic): everything is computed and written to the buffers, nothing is sent to the GPU
NO_SUBMIT = "--no-submit" in sys.argv
# --degenerate (diagnostic): submitted as usual, but every plant has zero size (no pixels)
DEGENERATE = "--degenerate" in sys.argv
here = os.path.dirname(os.path.abspath(__file__))
d = bytearray(open(src, "rb").read())
BASE = 0x10000
STUB_SITE, RENDER_STUB = None, 0x12F27C
CAVE = cavelib.cave(d, 0x74B000)
SCENE, SCENE_END = 0x344B20, 0x345000
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)
sites = [va for va in range(SCENE, SCENE_END, 4) if word(va) == bl(va, RENDER_STUB)]
assert len(sites) == 1, sites
os.makedirs(work, exist_ok=True)

# ---- the table
PS2_GRASS = os.path.join(here, "..", "..", "ps2", "MODELS", "GRASS")


def grass_model(slot, shape):
    """(32 x (x, y, z, u, v), 48 indices) of PS2 GRASS{slot+2}_{shape+1}.DFF (RW 3.5 PC-style geometry, 1 UV set)."""
    g = open(os.path.join(PS2_GRASS, "GRASS%d_%d.DFF" % (slot + 2, shape + 1)), "rb").read()

    def find(a, b, want):
        while a + 12 <= b:
            kind, size = struct.unpack_from("<II", g, a)
            if kind == want:
                return a
            a += 12 + size
        raise ValueError(want)
    end = lambda h: h + 12 + struct.unpack_from("<I", g, h + 4)[0]
    clump = find(0, len(g), 0x10)
    glist = find(clump + 12, end(clump), 0x1A)
    geo = find(glist + 12, end(glist), 0x0F)
    st = find(geo + 12, end(geo), 0x01)
    mesh = find(find(geo + 12, end(geo), 0x03) + 12, end(find(geo + 12, end(geo), 0x03)), 0x50E)
    flags, tris, nverts, morphs = struct.unpack_from("<IIII", g, st + 12)
    sets = (flags >> 16) & 0xFF or (2 if flags & 0x80 else 1 if flags & 0x04 else 0)
    assert nverts == 32 and morphs == 1 and sets >= 1 and not flags & 0x01000000
    at = st + 28 + (4 * nverts if flags & 0x08 else 0)
    uvs = [struct.unpack_from("<2f", g, at + 8 * i) for i in range(nverts)]
    morph = at + 8 * nverts * sets + 8 * tris
    assert struct.unpack_from("<I", g, morph + 16)[0] == 1
    pos = [struct.unpack_from("<3f", g, morph + 24 + 12 * i) for i in range(nverts)]
    strip_flags, meshes, total = struct.unpack_from("<III", g, mesh + 12)
    count, _ = struct.unpack_from("<II", g, mesh + 24)
    assert (strip_flags, meshes, total, count) == (1, 1, 32, 32)
    s32 = struct.unpack_from("<32I", g, mesh + 32)
    indices = []
    for k in range(0, 32, 4):
        a, b, c, e = s32[k:k + 4]
        indices += [a, b, c, c, b, e]
    return [p + u for p, u in zip(pos, uvs)], indices


sys.path.insert(0, here)
import grassvar_ps2 as grassvar
surfaces = [r.split()[0].upper() for r in open(surfinfo, encoding="latin1") if r.split() and not r.split()[0].startswith("#")]
assert len(surfaces) == 179
ids = grassvar.variants(plants)
none = (0, (0, 0, 0), 0, 0, 0) + (0.0,) * 6
table = {}
for name, pcd, key, rgb, intensity, var, alpha, sizes in grassvar.entries(plants):
    e = table.setdefault(surfaces.index(name), [none] * 3)
    e[pcd] = (ids[key], rgb, intensity, var, alpha) + tuple(sizes)
with open(os.path.join(work, "table.rs"), "w") as f:
    print("pub struct Plant { model: u16, rgb: [u8; 3], intensity: u8, intensity_var: u8, alpha: u8, scale_xy: f32, scale_z: f32,"
          " var_xy: f32, var_z: f32, bend: f32, bend_var: f32 }", file=f)
    print("pub struct Surface { id: u8, plants: [Plant; 3] }", file=f)
    print("static SURFACES: [Surface; %d] = [" % len(table), file=f)
    for sid, ps in sorted(table.items()):
        inner = ", ".join("Plant { model: %d, rgb: [%d, %d, %d], intensity: %d, intensity_var: %d, alpha: %d, scale_xy: %r, scale_z: %r,"
                          " var_xy: %r, var_z: %r, bend: %r, bend_var: %r }" % ((p[0],) + p[1] + p[2:]) for p in ps)
        print("    Surface { id: %d, plants: [%s] }," % (sid, inner), file=f)
    print("];", file=f)
    # the models' triangles for the batched drawing: what tools/grassbuild_ps2.py puts in gta3.img, read from the same
    # PS2 files (grass2_x / grass3_x for slots 0 / 1): 32 vertices (x, y, z, u, v), the 8 cards of the strip as 16
    # triangles (4k, 4k+1, 4k+2), (4k+2, 4k+1, 4k+3)
    print("pub const NO_SUBMIT: bool = %s;" % ("true" if NO_SUBMIT else "false"), file=f)
    print("pub const DEGENERATE: bool = %s;" % ("true" if DEGENERATE else "false"), file=f)
    gains = json.load(open(os.path.join(here, "grass_texgain_ps2.json")))
    print("pub struct Model { id: u16, gain: f32, slot: f32, band: f32, verts: [[f32; 5]; 32], indices: [u16; 48] }", file=f)
    # atlas (txgrass0_0 = 128x256, tools/grasstex_gain.py --atlas): the texture of the (slot 0, shape 0, band 0) model
    print("pub const ATLAS_MODEL: u16 = %d;" % ids[(0, 0, 0)], file=f)
    pattern = grass_model(0, 0)[1]
    assert all(grass_model(k[0], k[1])[1] == pattern for k in ids), "grass models with different triangles"
    print("static INDICES: [u16; %d] = [%s];" % (113 * 48, ", ".join(str(32 * p + i) for p in range(113) for i in pattern)), file=f)
    print("static MODELS: [Model; %d] = [" % len(ids), file=f)
    for key, ident in sorted(ids.items(), key=lambda kv: kv[1]):
        verts, indices = grass_model(key[0], key[1])
        gain = 255.0 / 128.0 / gains["txgrass%d_%d" % (key[0], key[2])]
        print("    Model { id: %d, gain: %r, slot: %r, band: %r, verts: [%s], indices: [%s] }," % (
            ident, gain, float(key[0]), float(key[2]), ", ".join("[%r, %r, %r, %r, %r]" % v for v in verts), ", ".join(map(str, indices))), file=f)
    print("];", file=f)

# ---- the stub: print routine, then the entry that swaps in our TOC
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
lis = lambda r, v: D(15, r, 0, v)
ori = lambda r, s, v: D(24, s, r, v)
li = lambda r, v: D(14, r, 0, v)
ld = lambda r, off, a: D(58, r, a, off)
std = lambda r, off, a: D(62, r, a, off)
stdu = lambda r, off, a: D(62, r, a, off) | 1
addi = lambda r, a, v: D(14, r, a, v)
mflr, mtlr, blr, nop, sc = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000, 0x44000002
STUB_SIZE = 0x80
CODE = CAVE + STUB_SIZE

def stub(code, toc):
    # print(text=r3, length=r4): sys_tty_write(0, text, length, &written)
    s = [mflr, std(0, 16, 1), stdu(1, -0x90, 1), ori(5, 4, 0), ori(4, 3, 0), li(3, 0), addi(6, 1, 0x70), li(11, 403), sc,
         addi(1, 1, 0x90), ld(0, 16, 1), mtlr, blr]
    entry = CAVE + 4 * len(s)
    e = [mflr, std(0, 16, 1), stdu(1, -0x90, 1), std(2, 0x28, 1),
         lis(2, toc >> 16), ori(2, 2, toc & 0xFFFF), lis(3, CAVE >> 16), ori(3, 3, CAVE & 0xFFFF)]
    at = entry + 4 * len(e)
    e += [bl(at, code), nop, ld(2, 0x28, 1), addi(1, 1, 0x90), ld(0, 16, 1), mtlr, blr]
    out = struct.pack(">%dI" % len(s + e), *(s + e))
    assert len(out) <= STUB_SIZE
    return out.ljust(STUB_SIZE, b"\0"), entry

# ---- compile and link at the address
env = dict(os.environ, GRASS_GEN=os.path.abspath(work).replace("\\", "/"))
sysroot = subprocess.run(["rustc", "--print", "sysroot"], capture_output=True, text=True, check=True).stdout.strip()
lld = os.path.join(sysroot, "lib", "rustlib", "x86_64-pc-windows-msvc", "bin", "rust-lld.exe")
lib, elf, script = (os.path.join(work, n) for n in ("libgrass.a", "grass.elf", "link.ld"))
subprocess.run(["rustc", "--target", "powerpc64-unknown-linux-gnu", "--edition", "2021", "--crate-type=staticlib",
                "--crate-name", "grass", "-C", "opt-level=2", "-C", "panic=abort", "-C", "relocation-model=static",
                "-C", "target-cpu=ppc64", "-C", "target-feature=-altivec,-vsx", "-o", lib,
                os.path.join(here, "..", "grassdraw", "grass_ps2.rs")], env=env, check=True)
open(script, "w").write("SECTIONS { . = %#x; .text : { *(.text*) } .rodata : { *(.rodata*) *(.data.rel.ro*) } "
                        ".opd : { *(.opd*) } .got : { *(.got*) *(.toc*) } .data : { *(.data*) } .bss : { *(.bss*) *(COMMON) } "
                        "/DISCARD/ : { *(.eh_frame*) *(.note*) *(.comment) *(.debug*) } }\n" % CODE)
subprocess.run([lld, "-flavor", "gnu", "-T", script, "--gc-sections", "-u", "grass_render", "-e", "grass_render",
                "-o", elf, lib], check=True)

e = open(elf, "rb").read()
shoff, = struct.unpack_from(">Q", e, 40)
shentsize, shnum, shstrndx = struct.unpack_from(">HHH", e, 58)
sections = [struct.unpack_from(">IIQQQQIIQQ", e, shoff + i * shentsize) for i in range(shnum)]
names = e[sections[shstrndx][4]:]
image = bytearray()
for name, kind, flags, addr, off, size, *_ in sections:
    label = names[name:names.index(b"\0", name)].decode()
    if flags & 2 and size:
        assert label not in (".data", ".bss"), "writable data cannot be used"
        at = addr - CODE
        assert at >= 0
        image.extend(bytes(max(0, at + size - len(image))))
        if kind != 8:
            image[at:at + size] = e[off:off + size]
entry_descriptor, = struct.unpack_from(">Q", e, 24)
code, toc = struct.unpack_from(">QQ", image, entry_descriptor - CODE)

# lld does not handle this ABI's direct calls (they end up in a descriptor: grass8 crashed so), so no call may leave .text
text = next((x[3], x[5]) for x in sections if names[x[0]:names.index(b"\0", x[0])] == b".text")
for at in range(text[0], text[0] + text[1], 4):
    w, = struct.unpack_from(">I", image, at - CODE)
    if w >> 26 == 18:
        off = (w & 0x03FFFFFC) - ((w & 0x02000000) << 1)
        to = off if w & 2 else at + off
        assert text[0] <= to < text[0] + text[1], "branch from %x to %x: a function was not inlined" % (at, to)
head_bytes, entry = stub(code, toc)
blob = head_bytes + bytes(image)
cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, sites[0] - BASE, bl(sites[0], entry))
# the PS2 keeps grass triangles up to 80 m (0x48acc0), this build up to 100 m: squared, for adding and removing
for at in (0x12DBB0, 0x12E008):
    assert struct.unpack_from(">f", d, at - BASE)[0] == 10000.0
    struct.pack_into(">f", d, at - BASE, 6400.0)
open(dst, "wb").write(d)
print("site %x -> %x, code %x toc %x, end %x" % (sites[0], entry, code, toc, CAVE + len(blob)))
