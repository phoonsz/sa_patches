"""PS2 corona depth test (SkyGfx coronaZtest = 0 "default (PS2)"). Input is never changed. Args: IN.ELF OUT.ELF

CCoronas::Render (PS3 0x5ca148) sets the depth test per corona: coronas with the line-of-sight check (the sun's big glow
SUNCORONA, headlights, lamps) draw with the depth test OFF, the others ON. Then, for every corona that has a texture, it
forces RwRenderStateSet(rwRENDERSTATEZTESTENABLE, TRUE) (0x5ca520, just before the texture raster is set at 0x5ca534).
That forced call is the PC/mobile behaviour: the sun glow is hidden by every car, tree and building in front of it, so it
shows only in open sky. The PS2 has no such call (SkyGfx nops it): the glow is drawn over the whole picture and the
scene gets the yellow haze of a sun in view. This patch nops the bl at 0x5ca520 (the li r3,6 / li r4,1 before it stay).
Occlusion is still done by the game's own line-of-sight fade for those coronas."""
import struct, sys

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
RS_SET, CALL, TEXTURE = 0x73D2C, 0x5CA520, 0x5CA534
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)
assert word(CALL) == bl(CALL, RS_SET), "not bl RwRenderStateSet at 0x5ca520"
assert {word(CALL - 4), word(CALL - 8)} == {0x38600006, 0x38800001}, "not li r3,6 / li r4,1 (z test TRUE)"
assert word(TEXTURE) == bl(TEXTURE, RS_SET) and word(TEXTURE - 4) != 0x38600006, "the texture raster call moved"
struct.pack_into(">I", d, CALL - BASE, 0x60000000)
open(dst, "wb").write(d)
print("nop at %x" % CALL)
