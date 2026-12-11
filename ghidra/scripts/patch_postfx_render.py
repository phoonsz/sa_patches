"""Bring back the PC/PS2 post effects chain (CPostEffects::Render). Input is never changed. Args: IN.ELF OUT.ELF
(after patch_ps2brightness.py; needs C:\\msys64\\ucrt64\\bin for llvm-mc / llvm-objcopy).

What the PS3 did (2026-12-08, ghidra\\README.md 'Post effects on the PS3'):
  RenderEffects 0x344f08 ends with bl MobileRender 0x5e6d18 (only a colour matrix for the final blit).
  CPostEffects::Render 0x5e5a80 (colour filter, radiosity, night/infrared vision, speed FX, heat haze, underwater
  ripple, grain, CCTV) is never called, and SetupBackBufferVertex 0x5e0d38 shrinks the front buffer to 64x64 and the
  filter quad (0xbd3d88, 4 x 28 bytes) to 64x64 px.
What this patch does:
  1. SetupBackBufferVertex as on PC: front buffer = 2^(floor(log2 W)+1) x 2^(floor(log2 H)+1) (the same size
     ImmediateModeFilterStuffInitialize 0x5e0998 already assumes for its UVs), quad = screen W x H,
     UV u = 0.5/W2 .. U = (W+0.5)/W2, v = 0.5/H2 .. V = (H+0.5)/H2 (mobile: the same with 64).
  2. RenderEffects calls Render, then MobileRender (brightness, our PS2 colour matrix, pause tint stay).
  3. Render's own colour filter (gate m_bColorEnable 0x7c9d20 at 0x5e6248) is skipped: MobileRender already applies
     the PS2 colour filter (patch_ps2colour.py), so the picture is not filtered twice.
  4. MobileRender's CCTV call (0x5e78c8) is removed; Render draws CCTV.
Night vision / infrared are still applied by both (Render draws them, MobileRender tints the matrix).

--gpu-copy (2026-12-08, after the bisect: RwRasterRenderFast camera->front buffer is a CPU lock/unlock on the PS3
and aborts): the front buffer is exactly W x H with UVs 0..1 (--flip-v: v 1..0), U2/V2 (0xbd4688/0xbd468c) = 1.0
before every Render, Render only runs when the scene is in the alt render target (emu_IsAltRenderTarget 0x34238),
and the three bl RwRasterRenderFast (0x5e5b00 Render, 0x5e1514 CCTV, 0x5e25b4 heat haze) call a copy routine:
save the current target / flush flags / contrast uniforms, mult 1 add 0, select the front buffer's render target
(raster + *(0x7cdae0) + 0x18) and its viewport, run emu_FlushAltRenderTarget 0x35318 (draws the alt RT texture
full screen) with r11 = 'PFX!' / r12 = target so its Select(0,1) at 0x35364 picks our target, then restore all."""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
# test switches (2026-12-08, the full patch ran out of memory on RPCS3): --only-setup = PC-sized buffer, Render not
# called; --only-render = Render called, mobile 64x64 buffer kept
ONLY_SETUP, ONLY_RENDER = "--only-setup" in sys.argv, "--only-render" in sys.argv
GPU, FLIP_V, FLIP_COPY = "--gpu-copy" in sys.argv, "--flip-v" in sys.argv, "--flip-copy" in sys.argv
assert not (FLIP_V or FLIP_COPY) or GPU, "--flip-v / --flip-copy need --gpu-copy"
assert not (FLIP_V and FLIP_COPY), "flip one or the other"
# --no-heat-stencil (2026-12-08, owner: jetpack/Hydra heat haze turns the screen white in C and E): HeatHazeFX
# 0x5e2158 uses the stencil mask only when the camera raster depth is not 16 (cmpwi r3,16 / bne +8 / li r30,0 at
# 0x5e21f0); the PS2 has no stencil. nop the bne so r30 = 0 (no stencil) always, as with 16-bit depth.
NO_HEAT_STENCIL = "--no-heat-stencil" in sys.argv
HEAT_STENCIL_BNE = 0x5E21F4
# --heat-no-mask (2026-12-08, owner: jetpack still white with F): Render calls HeatHazeFX(1.0, true) (alpha-mask mode:
# camera clear Z, black quad, FX heat particles) when g_fxMan.m_foundHeatHazeInfo (jetpack, Hydra, fire); li r4,1 at
# 0x5e67e8 -> li r4,0 so it takes the plain path that the weather heat haze uses (works on RPCS3): whole-screen shimmer.
HEAT_NO_MASK = "--heat-no-mask" in sys.argv
HEAT_MASK_ARG = 0x5E67E8
# --thermal-single (2026-12-08, owner: thermal too saturated): MobileRender also grades for infrared (green x0.125
# from 56(r3), red/blue x6 from 76(r3), r3 = 0x5e6c90, at 0x5e7798 / 0x5e77a0) on top of Render's InfraredVision.
# Both loads read 1.0 (0x5e0d30 = r3 - 24416) instead; the switch-on flash term stays.
THERMAL_SINGLE = "--thermal-single" in sys.argv
THERMAL_LOADS = ((0x5E7798, 0xC0C30038, 0xC0C3A0A0), (0x5E77A0, 0xC0E3004C, 0xC0E3A0A0))
d = bytearray(open(src, "rb").read())
BASE = 0x10000
BIN = r"C:\msys64\ucrt64\bin"
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]

SETUP_HOOK, SETUP_BACK = 0x5E0DE8, 0x5E0F5C          # raster + vertex part of SetupBackBufferVertex
CALL_MOBILE = 0x345048                               # bl MobileRender in RenderEffects
COLOUR_GATE = 0x5E6248                               # bt eq,+64 around bl ColourFilter in Render
MOBILE_CCTV = 0x5E78C8                               # bl CCTV in MobileRender
RENDER, MOBILE = 0x5E5A80, 0x5E6D18
RASTER_DESTROY, RASTER_CREATE, NEAR_Z = 0x64AF4, 0x64F70, 0x73D0C

assert word(SETUP_HOOK) == 0x3C60007D and word(SETUP_HOOK + 4) == 0x3BC00040, "not lis r3,0x7d / li r30,64"
assert word(SETUP_BACK) == 0x3C60007D and word(SETUP_BACK + 4) == 0xD3BC0068, "not lis r3,0x7d / stfs f29,104(r28)"
assert word(CALL_MOBILE) == 0x48000001 | ((MOBILE - CALL_MOBILE) & 0x03FFFFFC), "not bl MobileRender"
assert word(COLOUR_GATE) == 0x41820040, "not beq +64 (colour filter gate)"
assert word(MOBILE_CCTV) == 0x48000001 | ((0x5E1498 - MOBILE_CCTV) & 0x03FFFFFC), "not bl CCTV"
assert struct.unpack_from(">ff", d, 0x5E0D2C - BASE) == (0.5, 1.0), "constants 0.5 / 1.0 moved"
RENDER_FAST = 0x64988
FAST_CALLS = (0x5E5B00, 0x5E1514, 0x5E25B4)          # Render, CCTV, heat haze: RenderFast(camera raster, 0, 0)
FLUSH, FLUSH_SELECT = 0x35318, 0x35364               # emu_FlushAltRenderTarget; its li r3,0 before Select(0,1)
SELECT, VIEWPORT, IS_ALT = 0x5685C, 0x5A42C, 0x34238
assert word(HEAT_STENCIL_BNE - 4) == 0x2C030010 and word(HEAT_STENCIL_BNE) == 0x40820008 and     word(HEAT_STENCIL_BNE + 4) == 0x3BC00000, "not cmpwi r3,16 / bne +8 / li r30,0"
assert word(HEAT_MASK_ARG) == 0x38800001 and word(HEAT_MASK_ARG + 4) == 0x48000001 | ((0x5E2158 - HEAT_MASK_ARG - 4) & 0x03FFFFFC),     "not li r4,1 / bl HeatHazeFX"
assert word(0x5E778C) == 0x3C60005E and word(0x5E7790) == 0x38636C90, "not r3 = 0x5e6c90"
assert struct.unpack_from(">f", d, 0x5E6CC8 - BASE)[0] == 0.125 and struct.unpack_from(">f", d, 0x5E6CDC - BASE)[0] == 6.0
assert struct.unpack_from(">f", d, 0x5E0D30 - BASE)[0] == 1.0 and 0x5E6C90 - 24416 == 0x5E0D30
for at, old, new in THERMAL_LOADS:
    assert word(at) == old, "thermal grading load moved at %x" % at
for at in FAST_CALLS:
    assert word(at) == 0x48000001 | ((RENDER_FAST - at) & 0x03FFFFFC), "not bl RwRasterRenderFast at %x" % at
assert word(FLUSH_SELECT) == 0x38600000 and word(FLUSH_SELECT + 4) == 0x38800001, "not li r3,0 / li r4,1"
# flush quad: per vertex bl 0x2f214(u, v) (f1, f2); f30 = 1.0 there (constant table 0x3530c)
FLUSH_UV, UV_CALLS = 0x2F214, (0x357DC, 0x35800, 0x35824, 0x35848)
for at in UV_CALLS:
    assert word(at) == 0x48000001 | ((FLUSH_UV - at) & 0x03FFFFFC), "not bl uv at %x" % at
assert word(0x357B8) == 0xC3DC0008 and struct.unpack_from(">f", d, 0x35314 - BASE)[0] == 1.0, "f30 is not 1.0"
assert word(FLUSH_SELECT + 8) == 0x48000001 | ((SELECT - FLUSH_SELECT - 8) & 0x03FFFFFC), "not bl Select"

# In SetupBackBufferVertex: r31 = 0xb892b8 (camera = 4(r31)), frame 192 bytes, r28-r31 and f28-f31 saved.
setup = """
 lwz 3, 4(31)
 lwz 3, 96(3)
 lwz 4, 12(3)
 lwz 5, 16(3)
 cntlzw 4, 4
 cntlzw 5, 5
 subfic 4, 4, 32
 subfic 5, 5, 32
 li 6, 1
 slw 28, 6, 4
 slw 29, 6, 5
 lis 3, 125
 lwz 3, -25316(3)
 cmpwi 3, 0
 beq CREATE
 lwz 4, 12(3)
 cmpw 4, 28
 bne DESTROY
 lwz 4, 16(3)
 cmpw 4, 29
 beq HAVE
DESTROY:
 bl {RASTER_DESTROY}
 nop
 lis 3, 125
 li 4, 0
 stw 4, -25316(3)
CREATE:
 lwz 5, 4(31)
 lwz 5, 96(5)
 lwz 5, 20(5)
 extsw 5, 5
 mr 3, 28
 mr 4, 29
 li 6, 5
 bl {RASTER_CREATE}
 nop
 lis 4, 125
 stw 3, -25316(4)
HAVE:
 bl {NEAR_Z}
 nop
 fmr 28, 1
 lwz 3, 4(31)
 lfs 0, 128(3)
 lwz 4, 96(3)
 lwz 5, 12(4)
 lwz 6, 16(4)
 lis 7, 94
 lfs 5, 3372(7)
 lfs 6, 3376(7)
 fdivs 7, 6, 0
 extsw 5, 5
 std 5, 24(1)
 lfd 1, 24(1)
 fcfid 1, 1
 frsp 1, 1
 extsw 6, 6
 std 6, 24(1)
 lfd 2, 24(1)
 fcfid 2, 2
 frsp 2, 2
 extsw 3, 28
 std 3, 24(1)
 lfd 3, 24(1)
 fcfid 3, 3
 frsp 3, 3
 extsw 3, 29
 std 3, 24(1)
 lfd 4, 24(1)
 fcfid 4, 4
 frsp 4, 4
 fdivs 8, 5, 3
 fdivs 9, 5, 4
 fadds 10, 1, 5
 fdivs 10, 10, 3
 fadds 11, 2, 5
 fdivs 11, 11, 4
 lis 28, 189
 addi 28, 28, 15752
 li 0, 0
 stw 0, 0(28)
 stw 0, 4(28)
 stfs 28, 8(28)
 stfs 7, 12(28)
 stfs 8, 20(28)
 stfs 9, 24(28)
 stw 0, 28(28)
 stfs 2, 32(28)
 stfs 28, 36(28)
 stfs 7, 40(28)
 stfs 8, 48(28)
 stfs 11, 52(28)
 stfs 1, 56(28)
 stfs 2, 60(28)
 stfs 28, 64(28)
 stfs 7, 68(28)
 stfs 10, 76(28)
 stfs 11, 80(28)
 stfs 1, 84(28)
 stw 0, 88(28)
 stfs 28, 92(28)
 stfs 7, 96(28)
 stfs 10, 104(28)
 stfs 9, 108(28)
 fmr 29, 10
 fmr 30, 9
 fmr 1, 7
 b {SETUP_BACK}
"""
POW2 = """
 cntlzw 4, 4
 cntlzw 5, 5
 subfic 4, 4, 32
 subfic 5, 5, 32
 li 6, 1
 slw 28, 6, 4
 slw 29, 6, 5
"""
UVS = """
 fdivs 8, 5, 3
 fdivs 9, 5, 4
 fadds 10, 1, 5
 fdivs 10, 10, 3
 fadds 11, 2, 5
 fdivs 11, 11, 4
"""
if GPU:   # exact screen size (the RSX target has no power-of-two rule), u 0..1, v 0..1 or 1..0
    assert setup.count(POW2) == 1 and setup.count(UVS) == 1
    setup = setup.replace(POW2, "\n mr 28, 4\n mr 29, 5\n")
    setup = setup.replace(UVS, "\n fsubs 8, 6, 6\n fmr 10, 6\n" +
                          (" fmr 9, 6\n fmr 11, 8\n" if FLIP_V else " fmr 9, 8\n fmr 11, 6\n"))
    # Render only while the scene is in the alt render target (the copy reads it); U2/V2 = 1.0 every frame
    both_gpu = """
 stdu 1, -128(1)
 mflr 0
 std 0, 144(1)
 bl {IS_ALT}
 nop
 cmpwi 3, 0
 beq SKIP
 lis 3, 189
 lis 4, 16256
 stw 4, 18056(3)
 stw 4, 18060(3)
 bl {RENDER}
 nop
SKIP:
 bl {MOBILE}
 nop
 ld 0, 144(1)
 mtlr 0
 addi 1, 1, 128
 blr
"""
# replaces bl RwRasterRenderFast(camera raster, 0, 0): GPU copy of the scene (alt RT) into the front buffer's target
copy = """
 stdu 1, -192(1)
 mflr 0
 std 0, 208(1)
 std 31, 176(1)
 std 30, 168(1)
 lis 3, 125
 lwz 3, -25316(3)
 cmpwi 3, 0
 beq DONE
 lis 4, 125
 lwz 4, -9504(4)
 add 3, 3, 4
 lwz 31, 24(3)
 cmpwi 31, 0
 beq DONE
 lis 30, 126
 lwz 30, 18032(30)
 lis 4, 125
 lbz 5, 26964(4)
 stw 5, 112(1)
 lbz 5, 26944(4)
 stw 5, 116(1)
 lwz 5, 26856(4)
 stw 5, 120(1)
 lwz 5, 26860(4)
 stw 5, 124(1)
 lwz 5, 26864(4)
 stw 5, 128(1)
 lwz 5, 26872(4)
 stw 5, 132(1)
 lwz 5, 26876(4)
 stw 5, 136(1)
 lwz 5, 26880(4)
 stw 5, 140(1)
 li 5, 0
 stb 5, 26964(4)
 stb 5, 26944(4)
 stw 5, 26872(4)
 stw 5, 26876(4)
 stw 5, 26880(4)
 lis 5, 16256
 stw 5, 26856(4)
 stw 5, 26860(4)
 stw 5, 26864(4)
 mr 3, 31
 li 4, 1
 bl {SELECT}
 nop
 lis 3, 125
 lwz 3, -25316(3)
 lwz 5, 12(3)
 lwz 6, 16(3)
 li 3, 0
 li 4, 0
 bl {VIEWPORT}
 nop
 lis 11, 20550
 ori 11, 11, 22561
 mr 12, 31
 bl {FLUSH}
 nop
 mr 3, 30
 li 4, 1
 bl {SELECT}
 nop
 cmpw 30, 31
 beq KEEPVP
 lis 3, 125
 lwz 5, 26956(3)
 lwz 6, 26960(3)
 li 3, 0
 li 4, 0
 bl {VIEWPORT}
 nop
KEEPVP:
 lis 4, 125
 lwz 5, 112(1)
 stb 5, 26964(4)
 lwz 5, 116(1)
 stb 5, 26944(4)
 lwz 5, 120(1)
 stw 5, 26856(4)
 lwz 5, 124(1)
 stw 5, 26860(4)
 lwz 5, 128(1)
 stw 5, 26864(4)
 lwz 5, 132(1)
 stw 5, 26872(4)
 lwz 5, 136(1)
 stw 5, 26876(4)
 lwz 5, 140(1)
 stw 5, 26880(4)
DONE:
 ld 30, 168(1)
 ld 31, 176(1)
 ld 0, 208(1)
 mtlr 0
 addi 1, 1, 192
 blr
"""
# --flip-copy (2026-12-08, owner test of C/D: the heat haze, which computes v = y / height itself, showed sky over
# the screen in both, so the copied picture is upside down for RW): the flush's uv calls go here; when the current
# target (0x7e4670) is not the back buffer (= our copy), v = 1 - v, so the front buffer is stored top row first
flipuv = """
 lis 12, 126
 lwz 12, 18032(12)
 cmpwi 12, 0
 beq GO
 fsubs 2, 30, 2
GO:
 b {FLUSH_UV}
"""
# called by the flush instead of li r3,0 (its LR is already on its stack): target 0, or r12 when r11 = 'PFX!'
select = """
 li 3, 0
 lis 0, 20550
 ori 0, 0, 22561
 cmpw 11, 0
 bnelr
 mr 3, 12
 li 11, 0
 blr
"""
# called instead of MobileRender from RenderEffects: Render, then MobileRender
both = """
 stdu 1, -128(1)
 mflr 0
 std 0, 144(1)
 bl {RENDER}
 nop
 bl {MOBILE}
 nop
 ld 0, 144(1)
 mtlr 0
 addi 1, 1, 128
 blr
"""
if GPU:
    both = both_gpu
targets = dict(RASTER_DESTROY=RASTER_DESTROY, RASTER_CREATE=RASTER_CREATE, NEAR_Z=NEAR_Z, SETUP_BACK=SETUP_BACK,
               RENDER=RENDER, MOBILE=MOBILE, IS_ALT=IS_ALT, SELECT=SELECT, VIEWPORT=VIEWPORT, FLUSH=FLUSH, FLUSH_UV=FLUSH_UV)


def assemble(text, at):
    """One instruction per line; {NAME} becomes a branch offset relative to that line's address."""
    out, pc = [], at
    for line in text.strip("\n").split("\n"):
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


CAVE_A = cavelib.cave(d)
blob_a = assemble(setup, CAVE_A)
CAVE_B = (CAVE_A + len(blob_a) + 15) & ~15
blob_b = assemble(both, CAVE_B)
blobs = [(CAVE_A, blob_a), (CAVE_B, blob_b)]
if GPU:
    CAVE_C = (CAVE_B + len(blob_b) + 15) & ~15
    cavelib.define("copy", CAVE_C)
    blobs.append((CAVE_C, assemble(copy, CAVE_C)))
    CAVE_S = (CAVE_C + len(blobs[-1][1]) + 15) & ~15
    blobs.append((CAVE_S, assemble(select, CAVE_S)))
    if FLIP_COPY:
        CAVE_U = (CAVE_S + len(blobs[-1][1]) + 15) & ~15
        blobs.append((CAVE_U, assemble(flipuv, CAVE_U)))
for at, blob in blobs:
    cavelib.commit(d, at, blob)

b = lambda at, to: 0x48000000 | ((to - at) & 0x03FFFFFC)
if not ONLY_RENDER:
    struct.pack_into(">I", d, SETUP_HOOK - BASE, b(SETUP_HOOK, CAVE_A))
if not ONLY_SETUP:
    struct.pack_into(">I", d, CALL_MOBILE - BASE, b(CALL_MOBILE, CAVE_B) | 1)
    struct.pack_into(">I", d, COLOUR_GATE - BASE, 0x48000040)      # always skip ColourFilter
    struct.pack_into(">I", d, MOBILE_CCTV - BASE, 0x60000000)      # nop
if GPU:
    for at in FAST_CALLS:
        struct.pack_into(">I", d, at - BASE, b(at, CAVE_C) | 1)
    struct.pack_into(">I", d, FLUSH_SELECT - BASE, b(FLUSH_SELECT, CAVE_S) | 1)
    if FLIP_COPY:
        for at in UV_CALLS:
            struct.pack_into(">I", d, at - BASE, b(at, CAVE_U) | 1)
if THERMAL_SINGLE:
    for at, old, new in THERMAL_LOADS:
        struct.pack_into(">I", d, at - BASE, new)
if HEAT_NO_MASK:
    struct.pack_into(">I", d, HEAT_MASK_ARG - BASE, 0x38800000)
if NO_HEAT_STENCIL:
    struct.pack_into(">I", d, HEAT_STENCIL_BNE - BASE, 0x60000000)
open(dst, "wb").write(d)
print(", ".join("cave %x..%x" % (at, at + len(blob)) for at, blob in blobs))
