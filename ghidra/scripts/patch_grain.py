"""Bring back CPostEffects::Grain (the noise over night vision and thermal goggles). Input is never changed.
Args: IN.ELF OUT.ELF (after patch_postfx_render.py --gpu-copy; needs C:\\msys64\\ucrt64\\bin for llvm-mc / llvm-objcopy).

PC / PS2 (gta-reversed PostEffects.cpp, PC 0x7037C0): Initialise makes a 256x256 32-bit texture raster; Grain(strength)
fills it with random grey bytes (R = G = B = A = random), then draws one full-screen quad with colour 255,255,255,
alpha = strength, blend SRCALPHA / INVSRCALPHA, texture address WRAP, filter LINEAR, UVs 0..ux x 0..uy with
ux = 1.5 * W / 640, uy = 1.5 * H / 640. Render calls Grain(m_NightVisionGrainStrength = 48) after NightVision and
Grain(m_InfraredVisionGrainStrength = 64) after InfraredVision (also rain and m_bGrainEnable; not done here).
Mobile / PS3: Grain is an empty function (android 1.08 0x54f458 returns at once) and the PS3 calls are gone.
This patch:
  - 16 bytes added to the end of .bss (data segment memsz + 0x10): 0xc271a0 = the grain raster.
  - Grain cave: on the first call RwRasterCreate(256, 256, 32, texture | 8888) and fill it once through
    RwRasterLock / RwRasterUnlock (the path CustomCarPlateMgr uses; unlock uploads it to an RQTexture with repeat
    wrap). Each call: save the render states it changes, set them as PC, draw the quad with PC's UV scale plus a
    random offset (time base hash) so the noise moves every frame (PC refills the texture instead: 256 KB upload
    per frame), restore states and the quad UVs.
  - bl NightVision (0x5e653c) and bl InfraredVision (0x5e65d4) in Render go to small caves that call the effect,
    then Grain with the game's strength variable (0x7c9cac = 48, 0x7c9cb4 = 64).

--ps2 (2026-12-08, owner: "match the ps2"; SkyGfx postfx.cpp CPostEffects::Grain_PS2): 64x64 texture refilled at
every call from the VU random generator (vrinit: R = 0x3F800000 | (seed & 0x7FFFFF); advance: x = bit 4, y = bit 22,
R <<= 1, R ^= x ^ y, R = (R & 0x7FFFFF) | 0x3F800000), texel rgb = low byte of R, alpha = R & strength; quad
255,255,255,255 over the screen, UVs 0..5W/640 x 0..7H/448 (5 x 7 tiles), WRAP + LINEAR, SRCBLEND DESTCOLOR,
DESTBLEND SRCALPHA, colour op SELECTARG2 (vertex colour, white), alpha op MODULATE2X: result = dest * (1 + 2a).
The PS3 shader cannot select the vertex colour, so the texels are written as rgb 255 and alpha = min(255,
2 * (R & strength)); with the same blend this gives the same dest * (1 + 2a). Seed = time base."""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
PS2 = "--ps2" in sys.argv
d = bytearray(open(src, "rb").read())
BASE = 0x10000
BIN = r"C:\msys64\ucrt64\bin"
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)

NV_CALL, NIGHT_VISION = 0x5E653C, 0x5E44B0
IR_CALL, INFRARED_VISION = 0x5E65D4, 0x5E4058
NV_STRENGTH, IR_STRENGTH = 0x7C9CAC, 0x7C9CB4
RASTER_CREATE, RASTER_LOCK, RASTER_UNLOCK = 0x64F70, 0x650D4, 0x64878
RS_SET, RS_GET = 0x73D2C, 0x73DAC
DRAW_QUAD = 0x5E11DC                 # (f1 x, f2 y, f3 w, f4 h, r7 r, r8 g, r9 b, r10 a, raster at caller sp+116)
QUAD = 0xBD466C + 136                # ms_imf.quad[4], 28-byte RwIm2DVertex, u at +20, v at +24
RSGLOBAL = 0xB8927C                  # width at +4, height at +8

assert word(NV_CALL) == bl(NV_CALL, NIGHT_VISION), "not bl NightVision"
assert word(IR_CALL) == bl(IR_CALL, INFRARED_VISION), "not bl InfraredVision"
assert word(NV_STRENGTH) == 48 and word(IR_STRENGTH) == 64, "grain strengths moved"
assert struct.unpack_from(">f", d, NV_STRENGTH + 4 - BASE)[0] == 50.0
assert word(DRAW_QUAD) == 0xF821FF51 and word(DRAW_QUAD + 0x50) == 0x8081_0124, "not DrawQuad"
assert word(RASTER_LOCK + 0x10) == 0x5484442E, "not RwRasterLock (level << 8)"
assert word(RASTER_UNLOCK + 0x2C) == 0x80C60088, "not RwRasterUnlock (stdFunc 136)"

phoff, = struct.unpack_from(">Q", d, 32)
text = list(struct.unpack_from(">IIQQQQQQ", d, phoff))
data = list(struct.unpack_from(">IIQQQQQQ", d, phoff + 56))
assert text[0] == 1 and text[3] == BASE and data[0] == 1 and data[3] == 0x750000
assert data[3] + data[6] == 0xC271A0, "bss end moved (another patch already uses it?)"
STATE = data[3] + data[6]            # 0xc271a0: grain raster
data[6] += 0x10

hi = lambda v: (v + 0x8000) >> 16
lo = lambda v: v - (hi(v) << 16)
# (render state, value) as PC's ImmediateModeRenderStatesSet + Grain: src/dst blend, fog, cull, z test/write, shade,
# vertex alpha, texture address WRAP, filter LINEAR
STATES = ((10, 5), (11, 6), (14, 0), (20, 1), (6, 0), (8, 0), (7, 2), (12, 1), (2, 1), (9, 2))
SAVE, UVSAVE, TMP = 136, 176, 128    # stack: saved states (40 bytes), saved quad uvs (32), int->float scratch
UV_OFFS = (20, 24, 48, 52, 76, 80, 104, 108)


def tofloat(r, f):
    return " std %d, %d(1)\n lfd %d, %d(1)\n fcfid %d, %d\n frsp %d, %d\n" % (r, TMP, f, TMP, f, f, f, f)


grain = """
 stdu 1, -256(1)
 mflr 0
 std 0, 272(1)
 std 29, 232(1)
 std 30, 240(1)
 std 31, 248(1)
 clrldi 31, 3, 56
 lis 30, %d
 addi 30, 30, %d
 lwz 3, 0(30)
 cmpwi 3, 0
 bne HAVE
 li 3, 256
 li 4, 256
 li 5, 32
 li 6, 0x504
 bl {RASTER_CREATE}
 nop
 cmpwi 3, 0
 beq OUT
 stw 3, 0(30)
 mr 29, 3
 li 4, 0
 li 5, 5
 bl {RASTER_LOCK}
 nop
 cmpwi 3, 0
 beq UNLOCK
 mftb 6
 lis 8, 1
 mtctr 8
 lis 9, 0x19
 ori 9, 9, 0x660D
 lis 10, 0x3C6E
 ori 10, 10, 0xF35F
 lis 11, 0x0101
 ori 11, 11, 0x0101
FILL:
 mullw 6, 6, 9
 add 6, 6, 10
 srwi 12, 6, 24
 mullw 12, 12, 11
 stw 12, 0(3)
 addi 3, 3, 4
 bdnz FILL
UNLOCK:
 mr 3, 29
 bl {RASTER_UNLOCK}
 nop
 lwz 3, 0(30)
HAVE:
 mr 30, 3
 lis 29, %d
 addi 29, 29, %d
""" % (hi(STATE), lo(STATE), hi(QUAD), lo(QUAD))
for i, o in enumerate(UV_OFFS):
    grain += " lwz 5, %d(29)\n stw 5, %d(1)\n" % (o, UVSAVE + 4 * i)
for i, (rs, val) in enumerate(STATES):
    grain += " li 3, %d\n addi 4, 1, %d\n bl {RS_GET}\n nop\n li 3, %d\n li 4, %d\n bl {RS_SET}\n nop\n" % (
        rs, SAVE + 4 * i, rs, val)
# uvs: ux = 3W/1280, uy = 3H/1280, random offset (time base hash) / 65536
grain += """
 lis 3, %d
 addi 3, 3, %d
 lwz 4, 4(3)
 lwz 5, 8(3)
 clrldi 4, 4, 32
 clrldi 5, 5, 32
""" % (hi(RSGLOBAL), lo(RSGLOBAL))
grain += tofloat(4, 3) + tofloat(5, 4)
grain += " mulli 4, 4, 3\n mulli 5, 5, 3\n li 6, 1280\n"
grain += tofloat(4, 5) + tofloat(5, 6) + tofloat(6, 7)
grain += " fdivs 5, 5, 7\n fdivs 6, 6, 7\n"
grain += """
 mftb 6
 lis 7, 0x9E37
 ori 7, 7, 0x79B1
 mullw 6, 6, 7
 srwi 8, 6, 16
 lis 7, 0x85EB
 ori 7, 7, 0xCA6B
 mullw 6, 6, 7
 srwi 9, 6, 16
 lis 10, 1
"""
grain += tofloat(8, 8) + tofloat(9, 9) + tofloat(10, 10)
grain += " fdivs 8, 8, 10\n fdivs 9, 9, 10\n fadds 10, 8, 5\n fadds 11, 9, 6\n"
grain += """
 stfs 8, 20(29)
 stfs 9, 24(29)
 stfs 10, 48(29)
 stfs 9, 52(29)
 stfs 8, 76(29)
 stfs 11, 80(29)
 stfs 10, 104(29)
 stfs 11, 108(29)
 li 6, 0
"""
grain += tofloat(6, 1) + " fmr 2, 1\n"
grain += """
 std 30, 112(1)
 li 7, 255
 li 8, 255
 li 9, 255
 mr 10, 31
 bl {DRAW_QUAD}
 nop
"""
for i, (rs, val) in enumerate(STATES):
    grain += " li 3, %d\n lwz 4, %d(1)\n bl {RS_SET}\n nop\n" % (rs, SAVE + 4 * i)
for i, o in enumerate(UV_OFFS):
    grain += " lwz 5, %d(1)\n stw 5, %d(29)\n" % (UVSAVE + 4 * i, o)
grain += """
OUT:
 ld 29, 232(1)
 ld 30, 240(1)
 ld 31, 248(1)
 ld 0, 272(1)
 mtlr 0
 addi 1, 1, 256
 blr
"""

if PS2:
    STATES = ((10, 9), (11, 5), (14, 0), (20, 1), (6, 0), (8, 0), (7, 2), (12, 1), (2, 1), (9, 2))
    grain = """
 stdu 1, -256(1)
 mflr 0
 std 0, 272(1)
 std 29, 232(1)
 std 30, 240(1)
 std 31, 248(1)
 clrldi 31, 3, 56
 lis 30, %d
 addi 30, 30, %d
 lwz 3, 0(30)
 cmpwi 3, 0
 bne HAVE
 li 3, 64
 li 4, 64
 li 5, 32
 li 6, 0x504
 bl {RASTER_CREATE}
 nop
 cmpwi 3, 0
 beq OUT
 stw 3, 0(30)
HAVE:
 mr 30, 3
 li 4, 0
 li 5, 5
 bl {RASTER_LOCK}
 nop
 cmpwi 3, 0
 beq UNLOCK
 mftb 6
 clrlwi 6, 6, 9
 oris 6, 6, 0x3F80
 li 8, 4096
 mtctr 8
FILL:
 and 12, 6, 31
 slwi 12, 12, 1
 cmplwi 12, 255
 ble ALPHA
 li 12, 255
ALPHA:
 oris 12, 12, 0xFFFF
 ori 12, 12, 0xFF00
 stw 12, 0(3)
 addi 3, 3, 4
 rlwinm 9, 6, 28, 31, 31
 rlwinm 10, 6, 10, 31, 31
 slwi 6, 6, 1
 xor 6, 6, 9
 xor 6, 6, 10
 clrlwi 6, 6, 9
 oris 6, 6, 0x3F80
 bdnz FILL
UNLOCK:
 mr 3, 30
 bl {RASTER_UNLOCK}
 nop
 lis 29, %d
 addi 29, 29, %d
""" % (hi(STATE), lo(STATE), hi(QUAD), lo(QUAD))
    for i, o in enumerate(UV_OFFS):
        grain += " lwz 5, %d(29)\n stw 5, %d(1)\n" % (o, UVSAVE + 4 * i)
    for i, (rs, val) in enumerate(STATES):
        grain += " li 3, %d\n addi 4, 1, %d\n bl {RS_GET}\n nop\n li 3, %d\n li 4, %d\n bl {RS_SET}\n nop\n" % (
            rs, SAVE + 4 * i, rs, val)
    # u = 0..5W/640 = W/128, v = 0..7H/448 = H/64
    grain += """
 lis 3, %d
 addi 3, 3, %d
 lwz 4, 4(3)
 lwz 5, 8(3)
 clrldi 4, 4, 32
 clrldi 5, 5, 32
 li 6, 128
 li 7, 64
 li 8, 0
""" % (hi(RSGLOBAL), lo(RSGLOBAL))
    grain += tofloat(4, 3) + tofloat(5, 4) + tofloat(6, 7) + tofloat(7, 8) + tofloat(8, 1)
    grain += " fdivs 5, 3, 7\n fdivs 6, 4, 8\n fmr 2, 1\n"
    grain += """
 stfs 1, 20(29)
 stfs 1, 24(29)
 stfs 5, 48(29)
 stfs 1, 52(29)
 stfs 1, 76(29)
 stfs 6, 80(29)
 stfs 5, 104(29)
 stfs 6, 108(29)
 std 30, 112(1)
 li 7, 255
 li 8, 255
 li 9, 255
 li 10, 255
 bl {DRAW_QUAD}
 nop
"""
    for i, (rs, val) in enumerate(STATES):
        grain += " li 3, %d\n lwz 4, %d(1)\n bl {RS_SET}\n nop\n" % (rs, SAVE + 4 * i)
    for i, o in enumerate(UV_OFFS):
        grain += " lwz 5, %d(1)\n stw 5, %d(29)\n" % (UVSAVE + 4 * i, o)
    grain += """
OUT:
 ld 29, 232(1)
 ld 30, 240(1)
 ld 31, 248(1)
 ld 0, 272(1)
 mtlr 0
 addi 1, 1, 256
 blr
"""


def after(effect, strength):
    return """
 stdu 1, -128(1)
 mflr 0
 std 0, 144(1)
 bl {%s}
 nop
 lis 3, %d
 lwz 3, %d(3)
 bl {GRAIN}
 nop
 ld 0, 144(1)
 mtlr 0
 addi 1, 1, 128
 blr
""" % (effect, hi(strength), lo(strength))


targets = dict(RASTER_CREATE=RASTER_CREATE, RASTER_LOCK=RASTER_LOCK, RASTER_UNLOCK=RASTER_UNLOCK, RS_SET=RS_SET,
               RS_GET=RS_GET, DRAW_QUAD=DRAW_QUAD, NIGHT_VISION=NIGHT_VISION, INFRARED_VISION=INFRARED_VISION)


def assemble(text_, at):
    """One instruction per line; {NAME} becomes a branch offset relative to that line's address."""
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


CAVE_G = cavelib.cave(d)
blob_g = assemble(grain, CAVE_G)
targets["GRAIN"] = CAVE_G
CAVE_N = (CAVE_G + len(blob_g) + 15) & ~15
blob_n = assemble(after("NIGHT_VISION", NV_STRENGTH), CAVE_N)
CAVE_I = (CAVE_N + len(blob_n) + 15) & ~15
blob_i = assemble(after("INFRARED_VISION", IR_STRENGTH), CAVE_I)
blobs = [(CAVE_G, blob_g), (CAVE_N, blob_n), (CAVE_I, blob_i)]
for at, blob in blobs:
    cavelib.commit(d, at, blob)
struct.pack_into(">IIQQQQQQ", d, phoff + 56, *data)
struct.pack_into(">I", d, NV_CALL - BASE, bl(NV_CALL, CAVE_N))
struct.pack_into(">I", d, IR_CALL - BASE, bl(IR_CALL, CAVE_I))
open(dst, "wb").write(d)
print(", ".join("cave %x..%x" % (at, at + len(blob)) for at, blob in blobs), "| grain raster at %x" % STATE)
