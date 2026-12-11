"""Files in USRDIR/mods/ replace the game's files, named EXACTLY like the originals (upper/lower case, folders too).
Input is never changed. Args: IN.ELF OUT.ELF   (IN = the original EBOOT.ELF or any build of it)

The file open 0x13b14 (read modes) calls the cache/archive open 0x13924 at 0x13cd4 (r29 = name the game asked for, r31 = full
disk path, r3 = r31 + length of the game folder). That call now goes to new code which
  1. asks the game's own archive search 0x196f90(r29, &archive) -> entry number or -1. It ignores case and accepts
     either separator. Entries are 20 bytes at *(archive+0xc); +8 points to the name as spelled in the archive.
  2. builds <game folder>/mods/<that original name>; for a file that is in no archive, <game folder>/mods/<name asked>.
  3. cellFsOpen it read only: found -> return the handle; else run 0x13924 as before (cache, archives, disk).
Names that already start with "mods/" (mods/skin.txt) skip the lookup. Names over 300 characters skip it too.
No lower-casing, no index, no folder listing. Loose files directly in USRDIR no longer replace archive files.

patch_modsmem = patch_modsorig plus mods/ files kept in memory like the originals. The game reads every entry of
PS3DataText.zip and PS3DataText2.zip into memory at start (0x196bc0, called at 0x33cf28 and 0x33cf60; entry +0xc =
buffer, +4 = size, +0x10 = free on close). After that, for every entry with a file in mods/, the buffer and size are
replaced by that file's. The open hook skips mods/ for an entry that has a buffer, so it is served from memory."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cavelib

src, dst = sys.argv[1:3]
d = bytearray(open(src, "rb").read())
BASE = 0x10000
HOOK, CACHE_OPEN, FS_OPEN, SEARCH = 0x13CD4, 0x13924, 0x6FCD6C, 0x196F90
word = lambda va: struct.unpack_from(">I", d, cavelib.fileoff(d, va))[0]
bl = lambda at, to: 0x48000001 | ((to - at) & 0x03FFFFFC)
assert word(HOOK) == bl(HOOK, CACHE_OPEN), "0x13cd4 is not the original call to 0x13924"
assert word(HOOK - 4) == 0x78630020 and word(HOOK + 8) == 0x2C03FFFF, "not the expected code around the hook"
assert word(SEARCH) == 0xF821FF51, "archive search not where expected"
PRELOAD, CALLS, ROOT = 0x196BC0, (0x33CF28, 0x33CF60), 0x7CAB40
ALLOC, FREE, READ, SEEK, CLOSE = 0x653B68, 0x653B3C, 0x6FCD4C, 0x6FCDCC, 0x6FCD2C
for c in CALLS:
    assert word(c) == bl(c, PRELOAD), "preload call not where expected"

D = lambda op, t, a, imm: op << 26 | t << 21 | a << 16 | (imm & 0xFFFF)
X = lambda t, a, b, xo: 31 << 26 | t << 21 | a << 16 | b << 11 | xo << 1
FRAME, BUF, SAVE_R3, FD, ARC, LIMIT = 480, 112, 448, 456, 464, 300
SLASH, BSLASH, DOT = 0x2F, 0x5C, 0x2E
prog, labels = [], {}
def L(n): labels[n] = len(prog)
def e(w): prog.append(w)
def br(kind, n): prog.append((kind, n))
li = lambda t, v: e(D(14, t, 0, v))
addi = lambda t, a, v: e(D(14, t, a, v))
lbz = lambda t, a, v: e(D(34, t, a, v))
lwz = lambda t, a, v: e(D(32, t, a, v))
stb = lambda t, a, v: e(D(38, t, a, v))
cmpwi = lambda a, v: e(D(11, 0, a, v))
mr = lambda a, s: e(D(24, s, a, 0))

e(D(62, 1, 1, -FRAME | 1))              # stdu r1,-480(r1)
e(0x7C0802A6)                           # mflr r0
e(D(62, 0, 1, FRAME + 16))              # std r0,496(r1)
e(D(62, 3, 1, SAVE_R3))                 # std r3,448(r1)
# skip the whole thing for names that start with "mods/"
mr(5, 29)
for k, c in enumerate("mods"):
    lbz(6, 5, k); cmpwi(6, ord(c)); br("bne", "search")
lbz(6, 5, 4); cmpwi(6, SLASH); br("beq", "miss")
cmpwi(6, BSLASH); br("beq", "miss")
L("search")
mr(3, 29)                               # r3 = name asked
addi(4, 1, ARC)                         # r4 = &archive
br("bl", "SEARCH")
cmpwi(3, -1)
br("beq", "asked")
lwz(5, 1, ARC)
lwz(5, 5, 0xC)                          # entry table
e(D(7, 3, 3, 20))                       # mulli r3,r3,20
e(X(5, 5, 3, 266))                      # add r5,r5,r3
lwz(6, 5, 0xC)                          # already in memory (mods content included)?
cmpwi(6, 0); br("bne", "miss")
lwz(5, 5, 8)                            # original name
br("b", "build")
L("asked")
e(D(58, 5, 1, SAVE_R3))                 # ld r5,448(r1)  name asked, after the game folder
L("build")                              # r5 = name to put after mods/
addi(4, 1, BUF)                         # r4 = write position
mr(7, 31)                               # r7 = full path
e(D(58, 8, 1, SAVE_R3))                 # r8 = end of the game folder part
L("prefix")
e(X(0, 7, 8, 32))                       # cmplw r7,r8
br("bge", "slash")
lbz(6, 7, 0); stb(6, 4, 0); addi(7, 7, 1); addi(4, 4, 1)
addi(9, 1, BUF); e(X(9, 9, 4, 40)); cmpwi(9, LIMIT); br("bge", "miss")
br("b", "prefix")
L("slash")
lbz(6, 4, -1); cmpwi(6, SLASH); br("beq", "mods")
li(6, SLASH); stb(6, 4, 0); addi(4, 4, 1)
L("mods")
for k, c in enumerate("mods/"):
    li(6, ord(c)); stb(6, 4, k)
addi(4, 4, 5)
L("skip")                               # drop leading separators and "./"
lbz(6, 5, 0)
cmpwi(6, SLASH); br("beq", "skip1")
cmpwi(6, BSLASH); br("beq", "skip1")
cmpwi(6, DOT); br("bne", "copy")
lbz(6, 5, 1)
cmpwi(6, SLASH); br("beq", "skip1")
cmpwi(6, BSLASH); br("bne", "copy")
L("skip1")
addi(5, 5, 1)
br("b", "skip")
L("copy")                               # case kept; only the separator is changed
lbz(6, 5, 0)
cmpwi(6, BSLASH); br("bne", "store")
li(6, SLASH)
L("store")
stb(6, 4, 0)
cmpwi(6, 0); br("beq", "open")
addi(4, 4, 1); addi(5, 5, 1)
addi(9, 1, BUF); e(X(9, 9, 4, 40)); cmpwi(9, LIMIT); br("bge", "miss")
br("b", "copy")
L("open")
addi(3, 1, BUF); li(4, 0); addi(5, 1, FD); li(6, 0); li(7, 0)
br("bl", "FS_OPEN")
e(D(58, 2, 1, 40))                      # ld r2,40(r1)
cmpwi(3, 0); br("bne", "miss")
lwz(3, 1, FD)
br("b", "out")
L("miss")
e(D(58, 3, 1, SAVE_R3))
br("bl", "CACHE_OPEN")
L("out")
e(D(58, 0, 1, FRAME + 16))
e(0x7C0803A6)                           # mtlr r0
addi(1, 1, FRAME)
e(0x4E800020)                           # blr

# ---- preload(archive r3, flag r4): the game's preload, then mods/ files take over the buffers
PF, PSAVE, PFD, POS = 560, 432, 488, 496
std = lambda t, v: e(D(62, t, 1, v))
ld = lambda t, v: e(D(58, t, 1, v))
stw = lambda t, a, v: e(D(36, t, a, v))
def call_import(n):
    br("bl", n); ld(2, 40)
L("preload")
e(D(62, 1, 1, -PF | 1))                 # stdu r1,-560(r1)
e(0x7C0802A6)                           # mflr r0
std(0, PF + 16)
for k, r in enumerate(range(26, 32)):
    std(r, PSAVE + 8 * k)
mr(29, 3); mr(30, 4)
br("bl", "PRELOAD")                     # the original, same arguments
li(28, 0)
L("p_loop")
lwz(3, 29, 8)
e(X(0, 28, 3, 32))                      # cmplw r28,count
br("bge", "p_done")
e(D(7, 3, 28, 20))                      # mulli r3,r28,20
lwz(4, 29, 0xC)
e(X(27, 4, 3, 266))                     # r27 = entry
addi(4, 1, BUF)
e(D(15, 7, 0, (ROOT + 0x8000) >> 16)); addi(7, 7, ((ROOT & 0xFFFF) ^ 0x8000) - 0x8000)   # r7 = game folder
def limit():
    addi(9, 1, BUF); e(X(9, 9, 4, 40)); cmpwi(9, LIMIT); br("bge", "p_next")
L("p_root")
lbz(6, 7, 0); cmpwi(6, 0); br("beq", "p_slash")
stb(6, 4, 0); addi(7, 7, 1); addi(4, 4, 1)
limit()
br("b", "p_root")
L("p_slash")
lbz(6, 4, -1); cmpwi(6, SLASH); br("beq", "p_mods")
li(6, SLASH); stb(6, 4, 0); addi(4, 4, 1)
L("p_mods")
for k, c in enumerate("mods/"):
    li(6, ord(c)); stb(6, 4, k)
addi(4, 4, 5)
lwz(5, 27, 8)                           # the entry's own name
L("p_copy")
lbz(6, 5, 0)
cmpwi(6, BSLASH); br("bne", "p_store")
li(6, SLASH)
L("p_store")
stb(6, 4, 0)
cmpwi(6, 0); br("beq", "p_open")
addi(4, 4, 1); addi(5, 5, 1)
limit()
br("b", "p_copy")
L("p_open")
addi(3, 1, BUF); li(4, 0); addi(5, 1, PFD); li(6, 0); li(7, 0)
call_import("FS_OPEN")
cmpwi(3, 0); br("bne", "p_next")        # no mod file for this entry
lwz(3, 1, PFD); li(4, 0); li(5, 2); addi(6, 1, POS)
call_import("SEEK")                     # to the end: the size
cmpwi(3, 0); br("bne", "p_close")
lwz(3, 1, POS); cmpwi(3, 0); br("bne", "p_close")
lwz(31, 1, POS + 4)                     # r31 = size
lwz(3, 1, PFD); li(4, 0); li(5, 0); addi(6, 1, POS)
call_import("SEEK")                     # back to the start
cmpwi(3, 0); br("bne", "p_close")
addi(3, 31, 1)
br("bl", "ALLOC")
mr(26, 3); cmpwi(26, 0); br("beq", "p_close")
lwz(3, 1, PFD); mr(4, 26); mr(5, 31); addi(6, 1, POS)
call_import("READ")
cmpwi(3, 0); br("bne", "p_drop")
lwz(3, 1, POS + 4)
e(X(0, 3, 31, 32))                      # cmplw read,size
br("bne", "p_drop")
lwz(3, 27, 0xC)                         # the original buffer
stw(26, 27, 0xC); stw(31, 27, 4); stb(30, 27, 0x10)
cmpwi(3, 0); br("beq", "p_close")
br("bl", "FREE")
br("b", "p_close")
L("p_drop")                             # read failed: keep the original
mr(3, 26)
br("bl", "FREE")
L("p_close")
lwz(3, 1, PFD)
call_import("CLOSE")
L("p_next")
addi(28, 28, 1)
br("b", "p_loop")
L("p_done")
li(3, 1)
for k, r in enumerate(range(26, 32)):
    ld(r, PSAVE + 8 * k)
ld(0, PF + 16)
e(0x7C0803A6)                           # mtlr r0
addi(1, 1, PF)
e(0x4E800020)                           # blr

CAVE = cavelib.cave(d)
far = {"FS_OPEN": FS_OPEN, "CACHE_OPEN": CACHE_OPEN, "SEARCH": SEARCH, "PRELOAD": PRELOAD, "ALLOC": ALLOC,
       "FREE": FREE, "READ": READ, "SEEK": SEEK, "CLOSE": CLOSE}
COND = {"beq": (12, 2), "bne": (4, 2), "blt": (12, 0), "bgt": (12, 1), "bge": (4, 0)}
words = []
for i, w in enumerate(prog):
    at = CAVE + 4 * i
    if isinstance(w, tuple):
        kind, n = w
        to = far[n] if n in far else CAVE + 4 * labels[n]
        if kind == "b": w = 0x48000000 | ((to - at) & 0x03FFFFFC)
        elif kind == "bl": w = bl(at, to)
        else:
            bo, bi = COND[kind]
            assert -0x8000 <= to - at < 0x8000
            w = 16 << 26 | bo << 21 | bi << 16 | ((to - at) & 0xFFFC)
    words.append(w)
blob = struct.pack(">%dI" % len(words), *words)
cavelib.commit(d, CAVE, blob)
struct.pack_into(">I", d, HOOK - BASE, bl(HOOK, CAVE))
PRE = CAVE + 4 * labels["preload"]
for c in CALLS:
    struct.pack_into(">I", d, c - BASE, bl(c, PRE))
open(dst, "wb").write(d)
print("preload calls %x, %x -> %x" % (CALLS + (PRE,)))
print("hook %x -> %x, %d instructions, segment end %x" % (HOOK, CAVE, len(words), CAVE + len(blob)))
