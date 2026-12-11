"""PS2 colour filter blur on the PS3. Input is never changed. Args: IN.ELF OUT.ELF
(after patch_postfx_render.py --gpu-copy and patch_ps2colour.py; needs C:\\msys64\\ucrt64\\bin).

PS2 (SkyGfx postfx.cpp ColourFilter_PS2): out = src*rgb1/128 + SHIFTED*rgb2/128 * a2/128, the second layer read with
its UVs moved by pe_leftx/topy/rightx/bottomy (PS2 STREAM.INI: 8) * (screen width / 640) / 16 pixels.
PS3: the final blit multiplies the whole picture by m = (rgb1*256 + rgb2*a2)/32768 (patch_ps2colour.py, PS3 alpha is
doubled), with no second layer. So Render only has to mix the shifted layer in beforehand, per channel:
    w2 = rgb2*a2 / (rgb1*256 + rgb2*a2),  w1 = 1 - w2,  scene = scene*w1 + shifted*w2
and the final blit then gives exactly the PS2 sum. Done as: copy scene -> front buffer; scene *= w1 (DESTCOLOR/ZERO);
add the shifted front buffer * w2 (ONE/ONE).
Hook: Render's call of ColourFilter(col1, col2) (0x5e6284; r3, r4 = RGBA words), skipped until now by
patch_postfx_render.py (gate 0x5e6248 'b +64' back to 'beq +64'). The routine goes after the text segment."""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
BIN = r"C:\msys64\ucrt64\bin"
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)

GATE, CALL, FILTER = 0x5E6248, 0x5E6284, 0x5E52AC
COPY, FRONT = cavelib.lookup("copy", 0x74F360), 0x7C9D1C
RS_SET, RS_GET, DRAW_QUAD = 0x73D2C, 0x73DAC, 0x5E11DC
RASTER_EXT = 0x7CDAE0                # offset of the RQ texture pointer in a raster
QUAD = 0xBD466C + 136
RSGLOBAL = 0xB8927C                  # width +4 / height +8
assert word(GATE) == 0x48000040, "Render's colour filter is not skipped as patch_postfx_render.py leaves it"
assert word(CALL) == bl(CALL, FILTER), "not bl ColourFilter"
assert word(0x5E5B00) == bl(0x5E5B00, COPY), "copy routine not at 0x74f360 (needs --gpu-copy)"
assert word(DRAW_QUAD) == 0xF821FF51

hi = lambda v: (v + 0x8000) >> 16
lo = lambda v: v - (hi(v) << 16)
TMP, SAVE, UVSAVE, GPRS, W2, W1, FRAME = 128, 136, 176, 208, 256, 268, 288
STATES = ((10, 5), (11, 6), (14, 0), (20, 1), (6, 0), (8, 0), (7, 2), (12, 1), (2, 3), (9, 2))
UV_OFFS = (20, 24, 48, 52, 76, 80, 104, 108)
# r26 = front buffer raster, r27 = W, r28 = H, r29 = quad, r30 = col2, r31 = col1 (RGBA words, R in the top byte)


def tofloat(r, f):
    return " std %d, %d(1)\n lfd %d, %d(1)\n fcfid %d, %d\n frsp %d, %d\n" % (r, TMP, f, TMP, f, f, f, f)


def rs(state, value):
    return " li 3, %d\n li 4, %d\n bl {RS_SET}\n nop\n" % (state, value)


def quad(raster, colour_at):
    """DrawQuad(0, 0, W, H, r, g, b, 255, raster), colour = three words at colour_at(1)"""
    s = " li 11, 0\n" + tofloat(11, 1) + " fmr 2, 1\n" + tofloat(27, 3) + tofloat(28, 4)
    s += (" clrldi 11, %d, 32\n" % raster) if raster else " li 11, 0\n"
    s += " std 11, 112(1)\n"
    s += "".join(" lwz %d, %d(1)\n" % (7 + i, colour_at + 4 * i) for i in range(3))
    return s + " li 10, 255\n bl {DRAW_QUAD}\n nop\n"


code = """
 stdu 1, -%d(1)
 mflr 0
 std 0, %d(1)
""" % (FRAME, FRAME + 16)
code += "".join(" std %d, %d(1)\n" % (r, GPRS + 8 * (r - 26)) for r in range(26, 32))
code += """
 mr 31, 3
 mr 30, 4
 lis 3, %d
 lwz 26, %d(3)
 cmpwi 26, 0
 beq OUT
 lis 3, %d
 addi 3, 3, %d
 lwz 27, 4(3)
 lwz 28, 8(3)
 lis 29, %d
 addi 29, 29, %d
""" % (hi(FRONT), lo(FRONT), hi(RSGLOBAL), lo(RSGLOBAL), hi(QUAD), lo(QUAD))
# weights per channel: w2 = (num*255 + den/2) / den, num = rgb2*a2, den = rgb1*256 + num; w1 = 255 - w2
code += " clrlwi 12, 30, 24\n"                                  # a2
for c, shift in enumerate((24, 16, 8)):
    code += """
 srwi 9, 31, %d
 clrlwi 9, 9, 24
 slwi 9, 9, 8
 srwi 10, 30, %d
 clrlwi 10, 10, 24
 mullw 10, 10, 12
 add 9, 9, 10
 li 11, 0
 cmpwi 9, 0
 beq ZERO%d
 mulli 10, 10, 255
 srawi 11, 9, 1
 add 10, 10, 11
 divw 11, 10, 9
ZERO%d:
 stw 11, %d(1)
 li 10, 255
 subf 10, 11, 10
 stw 10, %d(1)
""" % (shift, shift, c, c, W2 + 4 * c, W1 + 4 * c)
# linear sampling for the front buffer (see patch_radiosity.py)
code += """
 lis 3, %d
 lwz 3, %d(3)
 lwzx 4, 26, 3
 cmpwi 4, 0
 beq NOTEX
 li 5, 2
 stw 5, 96(4)
NOTEX:
""" % (hi(RASTER_EXT), lo(RASTER_EXT))
for i, o in enumerate(UV_OFFS):
    code += " lwz 5, %d(29)\n stw 5, %d(1)\n" % (o, UVSAVE + 4 * i)
for i, (state, value) in enumerate(STATES):
    code += " li 3, %d\n addi 4, 1, %d\n bl {RS_GET}\n nop\n" % (state, SAVE + 4 * i) + rs(state, value)
code += " bl {COPY}\n nop\n"
# scene *= w1
code += rs(10, 9) + rs(11, 1) + quad(None, W1)
# + shifted front buffer * w2: du = 1/1280 (8 * (W/640) / 16 px of W), dv = W / (1280 * H)
code += " li 11, 1\n" + tofloat(11, 1) + " li 11, 1280\n" + tofloat(11, 13) + " fdivs 1, 1, 13\n"
code += tofloat(27, 2) + " mulli 11, 28, 1280\n" + tofloat(11, 13) + " fdivs 2, 2, 13\n"
code += " li 11, 1\n" + tofloat(11, 13) + " fadds 5, 1, 13\n fadds 6, 2, 13\n"
code += "".join(" stfs %d, %d(29)\n" % (f, o) for f, o in zip((1, 2, 5, 2, 1, 6, 5, 6), UV_OFFS))
code += rs(10, 2) + rs(11, 2) + quad(26, W2)
for i, (state, value) in enumerate(STATES):
    code += " li 3, %d\n lwz 4, %d(1)\n bl {RS_SET}\n nop\n" % (state, SAVE + 4 * i)
code += rs(1, 0)                                                 # no texture raster, as ColourFilter leaves it
for i, o in enumerate(UV_OFFS):
    code += " lwz 5, %d(1)\n stw 5, %d(29)\n" % (UVSAVE + 4 * i, o)
code += "OUT:\n"
code += "".join(" ld %d, %d(1)\n" % (r, GPRS + 8 * (r - 26)) for r in range(26, 32))
code += """
 ld 0, %d(1)
 mtlr 0
 addi 1, 1, %d
 blr
""" % (FRAME + 16, FRAME)

targets = dict(RS_SET=RS_SET, RS_GET=RS_GET, DRAW_QUAD=DRAW_QUAD, COPY=COPY)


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


CAVE = cavelib.cave(d)
blob = assemble(code, CAVE)
end = CAVE + len(blob)
cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, GATE - BASE, 0x41820040)
struct.pack_into(">I", d, CALL - BASE, bl(CALL, CAVE))
open(dst, "wb").write(d)
print("blur routine %x..%x" % (CAVE, end))
