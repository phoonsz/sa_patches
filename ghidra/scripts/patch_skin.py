"""Writes a patched copy of the decrypted EBOOT.ELF whose player model is chosen by USRDIR/mods/skin.txt. Input is never changed.

skin.txt holds one model name ("miku", with or without ".dff", at most 19 characters). It is read each time the player
is created (new game, loading a save). No file, an empty one or an unknown name: normal CJ with clothes.

1. CPlayerPed's constructor (0x46a8f8) calls SetModelIndex(player, 0). That call now goes to a new routine that reads the
   name and, when the archives hold such a model, loads it into slot 299 (special10) and gives it to the player.
2. CClothes::RebuildPlayer (0x3cfcb8) returns at once only while the player uses slot 299.
Args: IN.ELF OUT.ELF"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000                      # code: file offset = address - BASE
OPEN, SIZE, READ, CLOSE = 0x13B14, 0x13620, 0x134B0, 0x12704
FIND_ITEM, EXTRA_DIR = 0x331E60, 0x89F0AC
REQUEST_SPECIAL, LOAD_ALL, SET_MODEL = 0x1A0B10, 0x1A02F8, 0x431900
CTOR, CTOR_END, REBUILD = 0x46A8F8, 0x46A8F8 + 528, 0x3CFCB8
SLOT, LONGEST = 299, 19
CAVE = cavelib.cave(d, 0x749100)
PATH = b"mods/skin.txt"

word = lambda va: struct.unpack_from(">I", d, va - BASE)[0]
put = lambda va, w: struct.pack_into(">I", d, va - BASE, w)

# --- a very small PowerPC assembler -------------------------------------------------------------------------------
def D(op, rt, ra, imm):
    assert -0x8000 <= imm <= 0xFFFF
    return op << 26 | rt << 21 | ra << 16 | (imm & 0xFFFF)

li = lambda r, v: D(14, r, 0, v)
addi = lambda r, a, v: D(14, r, a, v)
lis = lambda r, v: D(15, r, 0, v)
ori = lambda r, s, v: D(24, s, r, v)
lbz = lambda r, off, a: D(34, r, a, off)
stb = lambda r, off, a: D(38, r, a, off)
lha = lambda r, off, a: D(42, r, a, off)
lwz = lambda r, off, a: D(32, r, a, off)
ld = lambda r, off, a: D(58, r, a, off)
std = lambda r, off, a: D(62, r, a, off)
stdu = lambda r, off, a: D(62, r, a, off) | 1
cmpwi = lambda r, v, cr=0: D(11, cr << 2, r, v)
mflr, mtlr, blr, nop = 0x7C0802A6, 0x7C0803A6, 0x4E800020, 0x60000000
BEQ, BNE, BLE, BGE = (12, 2), (4, 2), (4, 1), (4, 0)

def assemble(start, items):
    labels, at = {}, start
    for it in items:
        if isinstance(it, str):
            labels[it] = at
        else:
            at += 4
    out, at = [], start
    for it in items:
        if isinstance(it, str):
            continue
        if isinstance(it, tuple):
            kind, target = it[0], it[1]
            to = labels.get(target, target)
            off = to - at
            if kind == "bl":
                it = 0x48000001 | (off & 0x03FFFFFC)
            elif kind == "b":
                it = 0x48000000 | (off & 0x03FFFFFC)
            else:
                bo, bi = kind
                cr = it[2] if len(it) > 2 else 0
                it = 16 << 26 | bo << 21 | (cr * 4 + bi) << 16 | (off & 0xFFFC)
        out.append(it)
        at += 4
    return out, labels

def call(target):
    return [("bl", target), nop]

# frame: 0x70 file handle, 0x80..0x9f name, 0xa0/0xa4 FindItem results, 0xb0 player
HANDLE, NAME, FOUND, PLAYER, FRAME = 0x70, 0x80, 0xA0, 0xB0, 0xC0

def choose(text_at):
    return [
        mflr, std(0, 16, 1), stdu(1, -FRAME, 1), std(3, PLAYER, 1),
        li(0, 0), std(0, HANDLE, 1), std(0, NAME, 1), std(0, NAME + 8, 1), std(0, NAME + 16, 1), std(0, NAME + 24, 1),
        li(3, 0), addi(4, 1, HANDLE), lis(5, text_at >> 16), ori(5, 5, text_at & 0xFFFF), li(6, 0), *call(OPEN),
        cmpwi(3, 0), (BNE, "normal"),
        lwz(3, HANDLE, 1), *call(SIZE),
        cmpwi(3, 0), (BLE, "close"),
        cmpwi(3, LONGEST), (BLE, "read"),
        li(3, LONGEST),
        "read",
        ori(5, 3, 0), lwz(3, HANDLE, 1), addi(4, 1, NAME), *call(READ),
        "close",
        lwz(3, HANDLE, 1), *call(CLOSE),
        # the name ends at the first blank, line end or dot
        addi(9, 1, NAME),
        "scan",
        lbz(10, 0, 9), cmpwi(10, 0x20), (BLE, "end"), cmpwi(10, ord(".")), (BEQ, "end"), addi(9, 9, 1), ("b", "scan"),
        "end",
        li(0, 0), stb(0, 0, 9),
        lbz(10, NAME, 1), cmpwi(10, 0), (BEQ, "normal"),
        # is there such a model in the archives?
        lis(3, (EXTRA_DIR + 0x8000) >> 16), lwz(3, (EXTRA_DIR & 0xFFFF) - (0x10000 if EXTRA_DIR & 0x8000 else 0), 3),
        addi(4, 1, NAME), addi(5, 1, FOUND), addi(6, 1, FOUND + 4), *call(FIND_ITEM),
        cmpwi(3, 0), (BEQ, "normal"),
        li(3, SLOT), addi(4, 1, NAME), li(5, 0x1A), *call(REQUEST_SPECIAL),
        li(3, 1), *call(LOAD_ALL),
        ld(3, PLAYER, 1), li(4, SLOT), *call(SET_MODEL),
        ("b", "done"),
        "normal",
        ld(3, PLAYER, 1), li(4, 0), *call(SET_MODEL),
        "done",
        addi(1, 1, FRAME), ld(0, 16, 1), mtlr, blr,
    ]

first = word(REBUILD)
assert first >> 16 == 0xF821, "RebuildPlayer does not start with its stack frame"
calls = [va for va in range(CTOR, CTOR_END, 4) if word(va) == 0x48000001 | ((SET_MODEL - va) & 0x03FFFFFC)]
assert len(calls) == 1, calls

length = 4 * sum(not isinstance(i, str) for i in choose(0))
guard_at = CAVE + length
guard = [lha(12, 0x22, 3), cmpwi(12, SLOT, 7), (BNE, "clothes", 7), blr, "clothes", first, ("b", REBUILD + 4)]
guard_code, _ = assemble(guard_at, guard)
text_at = guard_at + 4 * len(guard_code)
code, labels = assemble(CAVE, choose(text_at))
code += guard_code
blob = struct.pack(">%dI" % len(code), *code) + PATH + b"\0" * (4 - len(PATH) % 4)

cavelib.commit(d, CAVE, blob)

put(calls[0], 0x48000001 | ((CAVE - calls[0]) & 0x03FFFFFC))
put(REBUILD, 0x48000000 | ((guard_at - REBUILD) & 0x03FFFFFC))
open(dst, "wb").write(d)
print("call %x -> %x, RebuildPlayer -> guard %x, text %x, end %x" % (calls[0], CAVE, guard_at, text_at, text_at + len(PATH) + 4 - len(PATH) % 4))
print("labels", {k: hex(v) for k, v in labels.items()})
