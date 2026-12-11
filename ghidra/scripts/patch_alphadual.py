"""PS2 alpha test: blend always, the test only decides the Z write (dual pass). Input is never changed. Args: IN.ELF OUT.ELF
Replaces patch_alphamode3.py (do not apply both). Earlier producer-side version (builds Z2..Z6): patch_alphadual.py.z6.

PS2 (measured: work\\gsdump GS dump + SLUS code, SKYGFX-DISSECTION.md): every alpha-tested primitive has ABE=1 and AFAIL = FB_ONLY/RGB_ONLY, so no
texel is discarded; texels with alpha < AREF are blended but do not write Z.
PS3 mobile: alphamode != 0 turns on the alpha test (bit 0 of DAT_007d9938); 0x3c690 queues rqSetAlphaTest (command 0x28, func 4 = GREATER,
ref) and the render thread sets the RSX alpha function (handler 0x53fc8, cache: func 0x77ee3c, ref float 0x77ee40).

The PS3 is a producer/consumer: GL emulation calls only append commands to a render queue (ctx *0x77ef5c); the render thread runs them
through a handler table (descriptors at 0x7527xx..). Handlers keep cached state (depth read 0x7e452a, depth write 0x7e452b, blend enable
0x7e450c, blend func 0x7e44fc / 0x7e4504, dirty bytes 0x77ee30 / 0x77ee1c) that the flush 0x540c4 sends to the RSX inside each draw.

Builds Z2..Z6 called the game's draw 0x37538 twice on the producer side; every variant with a second call was dark or red, even with the
same alpha function (bisect: ENTER/LEAVE alone normal). The producer setup (0x37344 vertex upload, 0x37238 -> 0x3c690 shader/uniforms) is
not repeatable. This version (2026-12-10) repeats only the final RSX draw, on the render thread, where all GPU state is already set:
  1. Bind 0x240e8: alpha test = mode != 0, blend = mode 2 or 3 (as alphamode3; mode 1 keeps alpha as a cut-out mask in pass 1).
  2. The handlers rqDrawIndexed 0x4e184 and rqDrawNonIndexed 0x4e35c (descriptors 0x7527f0 / 0x7527f8) go to a wrapper:
       pass 1  the handler as the game runs it (GREATER ref: texels above the reference, Z written)
       if the cached alpha function is GREATER (0x204) and the depth test is on:
         ENTER   cached depth write off, blend on SRC_ALPHA / ONE_MINUS_SRC_ALPHA, dirty bytes set (old values saved at 0xc27e00)
         AlphaFunc(ctx = *0xc255a8, LEQUAL 0x203, ref) through 0x636abc (as rqSetAlphaTest does)
         pass 2  the same handler with its argument pointer rewound: same vertices, shader, constants and textures; its flush 0x540c4
                 sends ENTER's values -> exactly the texels pass 1 rejected, blended, no Z write = the PS2 rule
         LEAVE   cached values restored and marked dirty (the next draw's flush sends them), AlphaFunc(GREATER, ref) back
Nothing is queued or run twice on the producer side.
--mode3-single (2026-12-10, grass lag): alphamode 3 (only txgrass) blends WITHOUT the alpha test, so it never gets the second
pass. The PS2 grass has ZMSK=1 and AFAIL=RGB_ONLY: every texel is blended and none writes Z, which is exactly one plain blended
pass, at half the GPU work of the dual pass. Other modes unchanged."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
MODE3_SINGLE = "--mode3-single" in sys.argv
d = bytearray(open(src, "rb").read())
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]
D = lambda op, rt, ra, imm: op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)
b = lambda at, to: 0x48000000 | ((to - at) & 0x03FFFFFC)
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)
lis = lambda r, v: D(15, r, 0, v)
li = lambda r, v: D(14, r, 0, v)
ori = lambda a, s, v: D(24, s, a, v)
addi = lambda t, a, v: D(14, t, a, v)
lwz = lambda r, off, a: D(32, r, a, off)
lbz = lambda r, off, a: D(34, r, a, off)
stw = lambda r, off, a: D(36, r, a, off)
stb = lambda r, off, a: D(38, r, a, off)
lfs = lambda r, off, a: D(48, r, a, off)
stfd = lambda r, off, a: D(54, r, a, off)
ld = lambda r, off, a: D(58, r, a, off)
std = lambda r, off, a: D(62, r, a, off)
mr = lambda a, s: ori(a, s, 0)
cmpwi = lambda r, v: D(11, 0, r, v)
MFLR0, MTLR0, BLR, NOP = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000
MTCTR_R29, BCTRL, FCTIWZ_1_1 = 0x7FA903A6, 0x4E800421, 0xFC20081E
bc = lambda at, to, bo, bi: 0x40000000 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
beq = lambda at, to: bc(at, to, 12, 2)
bne = lambda at, to: bc(at, to, 4, 2)

# ---- 1. bind (as alphamode3, but mode 3 also tests): checks
AT, BACK = 0x240E8, 0x24120
assert word(AT - 4) == 0x5463C73E, "not rlwinm r3,r3,24,28,31 (the alphamode)"
assert word(AT) == 0x3083FFFE and word(AT + 24) == b(AT + 24, BACK), "not the alphamode tests (do not apply after patch_alphamode3)"

# ---- 2. checks of the game code used
OPD_IDX, OPD_NONIDX = 0x7527F0, 0x7527F8          # descriptors of the handlers rqDrawIndexed / rqDrawNonIndexed
H_IDX, H_NONIDX = 0x4E184, 0x4E35C
assert word(OPD_IDX) == H_IDX and word(OPD_NONIDX) == H_NONIDX, "draw handler descriptors moved"
assert word(H_IDX) >> 16 == 0xF821 and word(H_NONIDX) >> 16 == 0xF821, "draw handlers changed"
ALPHAFUNC_GCM, GCM_CTX = 0x636ABC, 0xC255A8         # (ctx, func, ref) as called by rqSetAlphaTest 0x53fc8
assert word(0x5408C) == bl(0x5408C, ALPHAFUNC_GCM) and word(0x54080) == lwz(3, 0x55A8, 30), "rqSetAlphaTest changed"
assert word(0x54014) == lwz(3, -0x11C4, 4) and word(0x5402C) == lfs(1, -0x11C0, 3), "alpha func / ref cache moved"
# consumer-side cached state (written by handlers 0x53c2c/53c70/53be8/53d24/53dc0)
assert word(0x53C94) == lbz(5, 0x452B, 3) and word(0x53C50) == lbz(5, 0x452A, 3), "depth read/write cache moved"
assert word(0x53C00) == lbz(5, 0x450C, 3) and word(0x53DF0) == stw(3, -0x11D4, 4), "blend enable / depth func cache moved"
assert word(0x53D78) == lwz(5, 0x44FC, 5) and word(0x53DA0) == stw(3, 8, 4), "blend func cache moved"
assert word(0x53CAC) == stb(6, -0x11D0, 5) and word(0x53C20) == stb(6, -0x11E4, 5), "dirty bytes moved"

SAVE = 0xC27E00
STATE_HI = 0x7E                 # 0x7e0000 + 0x452a/b, 0x450c, 0x44fc, 0x4504
FLAGS_HI = 0x78                 # 0x780000 - 0x11d0 dirty depth, -0x11e4 dirty blend, -0x11c4 alpha func, -0x11c0 alpha ref

CAVE = cavelib.cave(d)
code = []
labels = {}
def mark(name):
    labels[name] = len(code)
def emit(*w):
    code.extend(w)

# --- ENTER (render thread, only r3..r11)
mark("enter")
emit(lis(9, STATE_HI), lis(10, FLAGS_HI), lis(11, SAVE >> 16), ori(11, 11, SAVE & 0xFFFF),
     lbz(4, 0x452B, 9), stb(4, 1, 11),                          # depth write
     lbz(5, 0x450C, 9), stb(5, 2, 11),                          # blend enable
     lwz(7, 0x44FC, 9), stw(7, 8, 11),                          # blend src
     lwz(8, 0x4504, 9), stw(8, 12, 11),                         # blend dst
     li(3, 0), stb(3, 0x452B, 9),                               # depth write off
     li(3, 1), stb(3, 0x450C, 9),                               # blend on
     li(3, 0x302), stw(3, 0x44FC, 9),                           # SRC_ALPHA
     li(3, 0x303), stw(3, 0x4504, 9),                           # ONE_MINUS_SRC_ALPHA
     li(3, 1), stb(3, -0x11D0, 10), stb(3, -0x11E4, 10),        # dirty: depth, blend
     BLR)

# --- LEAVE
mark("leave")
emit(lis(9, STATE_HI), lis(10, FLAGS_HI), lis(11, SAVE >> 16), ori(11, 11, SAVE & 0xFFFF),
     lbz(3, 1, 11), stb(3, 0x452B, 9),
     lbz(3, 2, 11), stb(3, 0x450C, 9),
     lwz(3, 8, 11), stw(3, 0x44FC, 9),
     lwz(3, 12, 11), stw(3, 0x4504, 9),
     li(3, 1), stb(3, -0x11D0, 10), stb(3, -0x11E4, 10),
     BLR)

# --- draw wrapper (render thread). The two entries load the real handler into r12.
mark("w_idx")
emit(lis(12, H_IDX >> 16), ori(12, 12, H_IDX & 0xFFFF), ("b", "wbody"))
mark("w_nonidx")
emit(lis(12, H_NONIDX >> 16), ori(12, 12, H_NONIDX & 0xFFFF), ("b", "wbody"))


def alphafunc(func):
    """AlphaFunc(ctx, func, (int) cached ref), as rqSetAlphaTest calls it."""
    return [lis(3, GCM_CTX >> 16), lwz(3, GCM_CTX & 0xFFFF, 3), li(4, func),
            lis(9, FLAGS_HI), lfs(1, -0x11C0, 9), FCTIWZ_1_1, stfd(1, 112, 1), lwz(5, 116, 1),
            ("bl", ALPHAFUNC_GCM), NOP]


mark("wbody")
emit(0xF821FF71, MFLR0, std(0, 160, 1), std(29, 120, 1), std(30, 128, 1), std(31, 136, 1),   # stdu r1,-144(r1)
     mr(29, 12), mr(31, 3), lwz(30, 0, 31),                     # r30 = argument pointer before pass 1
     MTCTR_R29, BCTRL,                                          # pass 1, as the game draws it
     lis(9, FLAGS_HI), lwz(0, -0x11C4, 9), cmpwi(0, 0x204), ("bne", "wout"),   # alpha test on with GREATER
     lis(9, STATE_HI), lbz(0, 0x452A, 9), cmpwi(0, 0), ("beq", "wout"),        # depth test on (not 2D / UI)
     ("bl", "enter"))
emit(*alphafunc(0x203))                                         # LEQUAL: only what pass 1 rejected
emit(stw(30, 0, 31), mr(3, 31), MTCTR_R29, BCTRL,               # pass 2: arguments rewound, same draw
     ("bl", "leave"))
emit(*alphafunc(0x204))                                         # back to GREATER
mark("wout")
emit(ld(0, 160, 1), MTLR0, ld(29, 120, 1), ld(30, 128, 1), ld(31, 136, 1), addi(1, 1, 144), BLR)

# --- bind code
mark("bind")
orr = lambda a, s, r: 31 << 26 | s << 21 | a << 16 | r << 11 | 444 << 1
cntlzw = lambda a, s: 31 << 26 | s << 21 | a << 16 | 26 << 1
is_set = lambda a, s: 21 << 26 | s << 21 | a << 16 | 27 << 11 | 31 << 6 | 31 << 1       # rlwinm a,s,27,31,31
xori = lambda a, s, v: D(26, s, a, v)
emit(addi(4, 3, -3), cntlzw(4, 4), is_set(4, 4),                # r4 = mode == 3
     addi(0, 3, -2), cntlzw(0, 0), is_set(0, 0),                # r0 = mode == 2
     orr(0, 0, 4),                                              # blend = mode 2 or 3 (mode 1 = cut-out mask only: blending it made the
                                                                # whole world translucent, build Z4)
     cntlzw(31, 3), is_set(31, 31), xori(31, 31, 1),            # alpha test = mode != 0
     *([31 << 26 | 31 << 21 | 31 << 16 | 4 << 11 | 60 << 1] if MODE3_SINGLE else []),   # andc r31,r31,r4: not for mode 3
     ori(4, 0, 0),                                              # r4 = blend
     ("b", BACK))

out = []
for i, w in enumerate(code):
    if isinstance(w, int):
        out.append(w)
        continue
    kind, tgt = w
    to = CAVE + 4 * labels[tgt] if isinstance(tgt, str) else tgt
    at = CAVE + 4 * i
    out.append({"b": b, "bl": bl, "beq": beq, "bne": bne}[kind](at, to))
blob = struct.pack(">%dI" % len(out), *out)
cavelib.commit(d, CAVE, blob)
A = lambda k: CAVE + 4 * labels[k]
struct.pack_into(">I", d, cavelib.fileoff(d, AT), b(AT, A("bind")))
struct.pack_into(">I", d, cavelib.fileoff(d, OPD_IDX), A("w_idx"))
struct.pack_into(">I", d, cavelib.fileoff(d, OPD_NONIDX), A("w_nonidx"))
open(dst, "wb").write(d)
print("draw wrappers %x / %x, enter %x, leave %x, bind %x, end %x" %
      (A("w_idx"), A("w_nonidx"), A("enter"), A("leave"), A("bind"), CAVE + len(blob)))
