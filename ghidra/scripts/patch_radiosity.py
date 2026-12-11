"""PS2 radiosity (the bloom/glow) on the PS3. Input is never changed. Args: IN.ELF OUT.ELF
(after patch_postfx_render.py --gpu-copy and patch_grain.py; needs C:\\msys64\\ucrt64\\bin for llvm-mc / llvm-objcopy).

PS2 / PC (SkyGfx postfx.cpp CPostEffects::Radiosity, fixed-function path; defaults from android PostEffects.cpp and
the PS2 STREAM.INI: pe_bRadiosity 1, filter passes 2, render passes 1, intensity 35, limit = timecyc
HighLightMinIntensity or 220, U/V correction 2):
  1. downsample the screen copy twice (linear filter): pass n draws a (dw/2+1) x (dh/2+1) quad at 0,0 with
     UV (corr+0.5)/W .. (dw+0.5)/W (dw = W, then W/2);
  2. in place: c = 2 * max(0, c - X), X = limit*128/255 (D3D stage SUBTRACT with a constant, then ADD to itself);
     (the colour filter has already run on the PS2, so c is the filtered picture);
  3. back on the screen: the small picture stretched over the whole screen, UV 0.5/W .. (W/4+0.5)/W, colour
     255,255,255,intensity, blend SRCALPHA / ONE, render passes times; then the front buffer is updated.
Mobile / PS3: Radiosity 0x5e33a8 is a broken port (no copies between passes, the glow is never added), and
m_bRadiosity (0xbd4815) comes from the save file, not only stream.ini.
This patch (no render-target switching: the work is done in the top-left corner of the scene and the scene is put
back from the front buffer, the same copy routine (0x74f360) the other effects use):
  - a second screen-sized camera-texture raster S (bss 0xc271a4, in the 16 bytes patch_grain.py added), made once;
  - copy scene -> F; pass 1 (F, opaque) in the corner, copy -> S; pass 2 (S) in the corner;
  - corner *= m/2 first (m = the colour filter multiplier the final blit will apply), X = limit/4 and two
    doublings, glow tinted by 1/m so the final blit does not multiply it again;
  - X step with plain blends on the W/4 x H/4 corner (X = limit/4, doubled twice): invert (white, INVDESTCOLOR/ZERO), add X (ONE/ONE, saturates),
    invert again = max(0, c - X), double (white, DESTCOLOR/ONE); copy -> S;
  - scene back (F full screen, ONE/ZERO); glow (S corner stretched, SRCALPHA/ONE, alpha = intensity) render-passes
    times; copy -> F (as UpdateFrontBuffer);
  - written over the old Radiosity body (no room after the text segment), so Render's two calls for m_bRadiosity
    (0x5e6634, 0x5e666c) run it; the m_bRadiosity test (0x5e65e4) is removed so it is always on as on the PS2; the
    darkness-filter call (0x5e62e0, Radiosity(45, 0, 2, 255), never drew anything on the PS3) is removed."""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
NOFILTER = "--no-filter" in sys.argv    # test build: the shared quad subroutine with build M's bloom maths
RT = "--rt" in sys.argv                 # fast: the small passes draw straight into S / F (target switch)
ULTRA = "--ultra" in sys.argv           # ultra fast (2026-12-10): --rt, one downsample W -> W/4 straight into S (no W/2 pass),
                                        # all small steps in S, glow from S, and no front-buffer update afterwards
RT = RT or ULTRA
d = bytearray(open(src, "rb").read())
BASE = 0x10000
BIN = r"C:\msys64\ucrt64\bin"
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)

RADIOSITY, CALLS, GATE, DARKNESS = 0x5E33A8, (0x5E6634, 0x5E666C), 0x5E65E4, 0x5E62E0
COPY = cavelib.lookup("copy", 0x74F360)                      # patch_postfx_render.py --gpu-copy: scene (alt RT) -> *(0x7c9d1c)'s target
FRONT = 0x7C9D1C                     # pRasterFrontBuffer
RASTER_CREATE, RS_SET = 0x64F70, 0x73D2C
DRAW_QUAD = 0x5E11DC
RASTER_EXT = 0x7CDAE0                # u32: offset of the RQ texture pointer in a raster (plugin data)
QUAD = 0xBD466C + 136
RSGLOBAL, SCENE = 0xB8927C, 0xB892B8 # width +4 / height +8; camera at +4, its raster at +96 (width +12, depth +20)

for at in CALLS:
    assert word(at) == bl(at, RADIOSITY), "not bl Radiosity at %x" % at
assert word(GATE) == 0x4182008C and word(GATE - 8) == 0x88634815, "not lbz m_bRadiosity / beq +140"
assert word(0x5E5B00) == bl(0x5E5B00, COPY), "copy routine not at 0x74f360 (needs --gpu-copy)"
assert word(COPY + 0x14) == 0x3C60007D and word(COPY + 0x18) == 0x80639D1C, "copy does not read pRasterFrontBuffer"
assert word(DRAW_QUAD) == 0xF821FF51

phoff, = struct.unpack_from(">Q", d, 32)
text = list(struct.unpack_from(">IIQQQQQQ", d, phoff))
data = list(struct.unpack_from(">IIQQQQQQ", d, phoff + 56))
assert data[3] + data[6] == 0xC271B0, "needs patch_grain.py (bss 0xc271a0..0xc271b0)"
SRASTER = 0xC271A4

hi = lambda v: (v + 0x8000) >> 16
lo = lambda v: v - (hi(v) << 16)
TMP, SAVE, UVSAVE, GPRS, KQ, FRAME = 128, 136, 176, 208, 288, 336
OLDRT = 320                          # --rt: the target that was selected (scene)
SELECT, VIEWPORT, CURRENT_RT = 0x5685C, 0x5A42C, 0x7E4670   # as patch_postfx_render.py's copy routine
VP_W, VP_H = 0x7D694C, 0x7D6950        # viewport size the copy routine restores after a target switch
FILTER_MULT = 0x7D68E8               # final blit per-channel multiplier R, G, B (floats; set by 0x35c00, mode 0)
STATES = ((10, 5), (11, 6), (14, 0), (20, 1), (6, 0), (8, 0), (7, 2), (12, 1), (2, 3), (9, 2))
UV_OFFS = (20, 24, 48, 52, 76, 80, 104, 108)
# r22 = S, r23 = F, r24 = render passes, r25 = X colour, r26 = intensity, r27 = W, r28 = H, r29 = quad


def tofloat(r, f):
    return " std %d, %d(1)\n lfd %d, %d(1)\n fcfid %d, %d\n frsp %d, %d\n" % (r, TMP, f, TMP, f, f, f, f)


def rs(state, value):
    return " li 3, %d\n li 4, %d\n bl {RS_SET}\n nop\n" % (state, value)


def ratio(f, num, den):
    """f = num / den; num, den = lines that leave an int in r11 / r12."""
    return num + den + tofloat(11, f) + tofloat(12, 13) + " fdivs %d, %d, 13\n" % (f, f)


def uvs(u0, v0, u1, v1):
    """float regs -> quad (0: u0 v0, 1: u1 v0, 2: u0 v1, 3: u1 v1)"""
    return "".join(" stfs %d, %d(29)\n" % (f, o) for f, o in zip((u0, v0, u1, v0, u0, v1, u1, v1), UV_OFFS))


def quad(w, h, raster, rgba):
    """DrawQuad(0, 0, w, h, rgba, raster) through QSUB; w, h = lines leaving ints in r11 / r12; raster = register or
    None; rgba items: int, "rN" (register) or "@N" (word at N(1))"""
    s = w + h + ((" mr 6, %d\n" % raster) if raster else " li 6, 0\n")
    for i, v in enumerate(rgba):
        if isinstance(v, int):
            s += " li %d, %d\n" % (7 + i, v)
        elif v[0] == "@":
            s += " lwz %d, %s(1)\n" % (7 + i, v[1:])
        else:
            s += " mr %d, %s\n" % (7 + i, v[1:])
    return s + " bl QSUB\n"


def clamp255():
    """f1 -> r3 = clamp(int(f1), 0, 255)"""
    return (" fctiwz 1, 1\n stfd 1, %d(1)\n lwz 3, %d(1)\n cmpwi 3, 255\n ble .+8\n li 3, 255\n"
            " cmpwi 3, 0\n bge .+8\n li 3, 0\n" % (TMP, TMP + 4))


def copy_to(reg):
    return " lis 3, %d\n stw %d, %d(3)\n bl {COPY}\n nop\n lis 3, %d\n stw 23, %d(3)\n" % (
        hi(FRONT), reg, lo(FRONT), hi(FRONT), lo(FRONT))


W, H = " mr 11, 27\n", " mr 12, 28\n"


def select_raster(reg):
    """--rt: render into raster reg's target (raster + *(0x7cdae0) + 24), viewport = its size"""
    return (" lis 4, %d\n lwz 4, %d(4)\n add 3, %d, 4\n lwz 3, 24(3)\n li 4, 1\n bl {SELECT}\n nop\n"
            " lwz 5, 12(%d)\n lwz 6, 16(%d)\n li 3, 0\n li 4, 0\n bl {VIEWPORT}\n nop\n" % (hi(RASTER_EXT), lo(RASTER_EXT), reg, reg, reg))


def select_back():
    return (" lwz 3, %d(1)\n li 4, 1\n bl {SELECT}\n nop\n lis 3, %d\n lwz 5, %d(3)\n lis 3, %d\n lwz 6, %d(3)\n"
            " li 3, 0\n li 4, 0\n bl {VIEWPORT}\n nop\n" % (OLDRT, hi(VP_W), lo(VP_W), hi(VP_H), lo(VP_H)))
half = lambda r, dst: " srawi %d, %d, 1\n" % (dst, r)
code = """
 stdu 1, -%d(1)
 mflr 0
 std 0, %d(1)
""" % (FRAME, FRAME + 16)
code += "".join(" std %d, %d(1)\n" % (r, GPRS + 8 * (r - 22)) for r in range(22, 32))
code += """
 mr 24, 5
 mr 26, 6
 mulli 25, 3, %s
 li 0, 255
 divw 25, 25, 0
 lis 3, %d
 lwz 23, %d(3)
 cmpwi 23, 0
 beq OUT
 lis 3, %d
 addi 3, 3, %d
 lwz 27, 4(3)
 lwz 28, 8(3)
 lis 30, %d
 addi 30, 30, %d
 lwz 22, 0(30)
 cmpwi 22, 0
 bne HAVE
 lis 3, %d
 addi 3, 3, %d
 lwz 3, 4(3)
 lwz 3, 96(3)
 lwz 5, 20(3)
 lwz 4, 16(3)
 lwz 3, 12(3)
 extsw 5, 5
 li 6, 5
 bl {RASTER_CREATE}
 nop
 cmpwi 3, 0
 beq OUT
 stw 3, 0(30)
 mr 22, 3
HAVE:
 lis 29, %d
 addi 29, 29, %d
""" % (128 if NOFILTER else 64, hi(FRONT), lo(FRONT), hi(RSGLOBAL), lo(RSGLOBAL), hi(SRASTER), lo(SRASTER), hi(SCENE), lo(SCENE),
       hi(QUAD), lo(QUAD))
# Linear sampling for S and F. PS3 texture bind (0x54a78): the RQ texture's mip mode (+0x60) 0 = filter NEAREST /
# NEAREST, 2 = LINEAR_LINEAR / LINEAR; the filter render state (0x24ef0) only changes textures with mips (+0xc), so a
# camera-texture raster stays point-sampled and the stretched quarter picture looks blocky. RQ texture =
# *(raster + *(0x7cdae0)) (raster plugin offset).
code += " lis 3, %d\n lwz 3, %d(3)\n li 5, 2\n" % (hi(RASTER_EXT), lo(RASTER_EXT))
for r, name in ((22, "S"), (23, "F")):
    code += " lwzx 4, %d, 3\n cmpwi 4, 0\n beq NOTEX%s\n stw 5, 96(4)\nNOTEX%s:\n" % (r, name, name)
for i, o in enumerate(UV_OFFS):
    code += " lwz 5, %d(29)\n stw 5, %d(1)\n" % (o, UVSAVE + 4 * i)
for i, (state, value) in enumerate(STATES):
    code += " li 3, %d\n addi 4, 1, %d\n bl {RS_GET}\n nop\n" % (state, SAVE + 4 * i) + rs(state, value)
# 1. scene -> F
code += " bl {COPY}\n nop\n"
if RT:
    code += " lis 3, %d\n lwz 3, %d(3)\n stw 3, %d(1)\n" % (hi(CURRENT_RT), lo(CURRENT_RT), OLDRT) + select_raster(22)
code += rs(10, 2) + rs(11, 1)
# pass 1: F, UV 2.5/W .. (W+0.5)/W, quad W/2+1
uv_first = (ratio(1, " li 11, 5\n", " slwi 12, 27, 1\n") + ratio(2, " li 11, 5\n", " slwi 12, 28, 1\n"))
corner_w = " srawi 11, 27, 2\n addi 11, 11, 1\n"
corner_h = " srawi 12, 28, 2\n addi 12, 12, 1\n"
code += uv_first
code += ratio(5, " slwi 11, 27, 1\n addi 11, 11, 1\n", " slwi 12, 27, 1\n")
code += ratio(6, " slwi 11, 28, 1\n addi 11, 11, 1\n", " slwi 12, 28, 1\n")
code += uvs(1, 2, 5, 6)
if ULTRA:
    # the whole screen (F) straight into S's W/4 corner; S stays the target for every small step
    code += quad(corner_w, corner_h, 23, (255, 255, 255, 255))
else:
    code += quad(half(27, 11) + " addi 11, 11, 1\n", half(28, 12) + " addi 12, 12, 1\n", 23, (255, 255, 255, 255))
    code += select_raster(23) if RT else copy_to(22)
    # pass 2: S, UV 2.5/W .. (W/2+0.5)/W, quad W/4+1
    code += uv_first
    code += ratio(5, half(27, 11) + " slwi 11, 11, 1\n addi 11, 11, 1\n", " slwi 12, 27, 1\n")
    code += ratio(6, half(28, 11) + " slwi 11, 11, 1\n addi 11, 11, 1\n", " slwi 12, 28, 1\n")
    code += uvs(1, 2, 5, 6)
    code += quad(corner_w, corner_h, 22, (255, 255, 255, 255))
if not NOFILTER:
    # PS2 order: ColourFilter runs before Radiosity, so the limit applies to the filtered picture. The PS3 filters only in
    # the final blit (multiplier m per channel at 0x7d68e8, last frame's). k = m*128 (corner *= m/2), q = 255/m (glow
    # colour, undoes the final blit's m on the glow); both clamped to 0..255; m <= 0 gives k 0, q 255.
    code += " lis 30, %d\n addi 30, 30, %d\n li 11, 255\n" % (hi(FILTER_MULT), lo(FILTER_MULT)) + tofloat(11, 13)
    code += " li 11, 128\n" + tofloat(11, 10)
    for c in range(3):
        code += " lfs 12, %d(30)\n fmuls 1, 12, 10\n" % (4 * c) + clamp255() + " stw 3, %d(1)\n" % (KQ + 4 * c)
        code += " fdivs 1, 13, 12\n" + clamp255()
        code += " lwz 4, %d(30)\n cmpwi 4, 0\n bgt .+8\n li 3, 255\n stw 3, %d(1)\n" % (4 * c, KQ + 12 + 4 * c)
    code += rs(10, 9) + rs(11, 1) + quad(corner_w, corner_h, None, ("@%d" % KQ, "@%d" % (KQ + 4), "@%d" % (KQ + 8), 255))
# limit step: invert, + X (= limit/4), invert, then x4 (two doublings) = saturate(2*m*c - limit)
code += rs(10, 10) + rs(11, 1) + quad(corner_w, corner_h, None, (255, 255, 255, 255))
code += rs(10, 2) + rs(11, 2) + quad(corner_w, corner_h, None, ("r25", "r25", "r25", 255))
code += rs(10, 10) + rs(11, 1) + quad(corner_w, corner_h, None, (255, 255, 255, 255))
code += rs(10, 9) + rs(11, 2) + quad(corner_w, corner_h, None, (255, 255, 255, 255))
if not NOFILTER:
    code += quad(corner_w, corner_h, None, (255, 255, 255, 255))
if RT:
    code += select_back()
else:
    code += copy_to(22)
    # scene back: F full screen, UV 0..1, opaque
    code += rs(10, 2) + rs(11, 1)
    code += " li 11, 0\n" + tofloat(11, 1) + " li 11, 1\n" + tofloat(11, 5)
    code += uvs(1, 1, 5, 5)
    code += quad(W, H, 23, (255, 255, 255, 255))
# glow: S corner stretched, UV 0.5/W .. (W/4+0.5)/W, SRCALPHA/ONE, render passes times
code += rs(10, 5) + rs(11, 2)
code += """
 cmpwi 24, 0
 ble DONE
LOOP:
"""
code += ratio(1, " li 11, 1\n", " slwi 12, 27, 1\n") + ratio(2, " li 11, 1\n", " slwi 12, 28, 1\n")
code += ratio(5, " srawi 11, 27, 2\n slwi 11, 11, 1\n addi 11, 11, 1\n", " slwi 12, 27, 1\n")
code += ratio(6, " srawi 11, 28, 2\n slwi 11, 11, 1\n addi 11, 11, 1\n", " slwi 12, 28, 1\n")
code += uvs(1, 2, 5, 6)
code += quad(W, H, 23 if RT and not ULTRA else 22, (255, 255, 255, "r26") if NOFILTER else
             ("@%d" % (KQ + 12), "@%d" % (KQ + 16), "@%d" % (KQ + 20), "r26"))
code += """
 addic. 24, 24, -1
 bgt LOOP
DONE:
"""
if not ULTRA:
    code += " bl {COPY}\n nop\n"
for i, (state, value) in enumerate(STATES):
    code += " li 3, %d\n lwz 4, %d(1)\n bl {RS_SET}\n nop\n" % (state, SAVE + 4 * i)
for i, o in enumerate(UV_OFFS):
    code += " lwz 5, %d(1)\n stw 5, %d(29)\n" % (UVSAVE + 4 * i, o)
code += "OUT:\n"
code += "".join(" ld %d, %d(1)\n" % (r, GPRS + 8 * (r - 22)) for r in range(22, 32))
code += """
 ld 0, %d(1)
 mtlr 0
 addi 1, 1, %d
 blr
QSUB:
 stdu 1, -128(1)
 mflr 0
 std 0, 144(1)
 clrldi 6, 6, 32
 std 6, 112(1)
 std 11, 120(1)
 lfd 3, 120(1)
 fcfid 3, 3
 frsp 3, 3
 std 12, 120(1)
 lfd 4, 120(1)
 fcfid 4, 4
 frsp 4, 4
 li 11, 0
 std 11, 120(1)
 lfd 1, 120(1)
 fcfid 1, 1
 frsp 1, 1
 fmr 2, 1
 bl {DRAW_QUAD}
 nop
 ld 0, 144(1)
 mtlr 0
 addi 1, 1, 128
 blr
""" % (FRAME + 16, FRAME)

targets = dict(RASTER_CREATE=RASTER_CREATE, RS_SET=RS_SET, RS_GET=0x73DAC, DRAW_QUAD=DRAW_QUAD, COPY=COPY,
               SELECT=SELECT, VIEWPORT=VIEWPORT)


def assemble(text_, at):
    out, pc = [], at
    for line in text_.strip("\n").split("\n"):
        if not line.strip():
            continue
        if line.endswith(":"):
            out.append(line)
            continue
        if "{" in line:
            name = line[line.index("{") + 1:line.index("}")]
            off = targets[name] - pc
            line = line.replace("{%s}" % name, (".+%d" % off) if off >= 0 else (".-%d" % -off))
        out.append(line)
        pc += 4
    with tempfile.TemporaryDirectory() as t:
        s, o, b = (os.path.join(t, n) for n in ("c.s", "c.o", "c.bin"))
        open(s, "w").write("\n".join(out) + "\n")
        subprocess.run([BIN + r"\llvm-mc", "--triple=powerpc64", "--mcpu=pwr7", "-filetype=obj", "-o", o, s],
                       check=True)
        subprocess.run([BIN + r"\llvm-objcopy", "-O", "binary", "--only-section=.text", o, b], check=True)
        blob = open(b, "rb").read()
    assert len(blob) == pc - at, "an instruction did not assemble to one word"
    return blob


# written over the old Radiosity body (0x5e33a8..0x5e3eb4, 2828 bytes; its only callers are Render's three bl)
END_OLD = 0x5E3EB4
assert word(END_OLD - 4) == 0x4E800020, "old Radiosity does not end at %x" % END_OLD
blob = assemble(code, RADIOSITY)
assert len(blob) <= END_OLD - RADIOSITY, "does not fit (%d bytes)" % len(blob)
blob += struct.pack(">I", 0x7FE00008) * ((END_OLD - RADIOSITY - len(blob)) // 4)       # trap in the rest
d[RADIOSITY - BASE:END_OLD - BASE] = blob
struct.pack_into(">I", d, GATE - BASE, 0x60000000)
assert word(DARKNESS) == bl(DARKNESS, RADIOSITY)
struct.pack_into(">I", d, DARKNESS - BASE, 0x60000000)
open(dst, "wb").write(d)
print("Radiosity rewritten in place %x..%x | S raster at %x%s | %d bytes" % (RADIOSITY, END_OLD, SRASTER, (" | --ultra" if ULTRA else " | --rt") if RT else "", len(blob)))
