"""Where the patch scripts put their new code. Shared by every patch_*.py that adds code.

Two modes, chosen by the environment variable PATCH_NEWSEG:
  unset  legacy: code goes into the gap after .text (0x749000..0x750000), as every earlier build did.
  "1"    new section: program header 2 (an empty PT_LOAD) becomes an R+X code segment at 0xC30000, above the data
         segment. It starts with RESERVE bytes of file space; the builder calls finish() to trim it and move the
         section header table behind it.
PATCH_SYMS = path of a JSON file with addresses one patch hands to a later one (name -> address).
PATCH_SLOTS (with PATCH_NEWSEG, 2026-12-10, standalone patcher) = path of a JSON {script file name: [address, size]}:
  each script gets the same code address whatever else is applied, so its generated code never depends on the
  selection (the patcher replays recorded compiler output). Unset: addresses as before."""
import json, os, struct, sys

BASE = 0x10000
GAP_END = 0x750000
NEW = os.environ.get("PATCH_NEWSEG") == "1"
SYMS = os.environ.get("PATCH_SYMS")
NEWBASE = 0xC30000
SLOTS = os.environ.get("PATCH_SLOTS") if NEW else None
RESERVE = 0x40000 if SLOTS else 0x10000
_slot = None


def _myslot():
    """[start, end so far, limit] of this script's slot."""
    global _slot
    if _slot is None:
        name = os.path.basename(sys.argv[0])
        table = json.load(open(SLOTS))
        assert name in table, "no slot for %s in %s" % (name, SLOTS)
        base, size = table[name]
        _slot = [base, base, base + size]
    return _slot
PH = lambda d: struct.unpack_from(">Q", d, 32)[0]


def _hdr(d, i):
    return list(struct.unpack_from(">IIQQQQQQ", d, PH(d) + 56 * i))


def _put_hdr(d, i, h):
    struct.pack_into(">IIQQQQQQ", d, PH(d) + 56 * i, *h)


def _ensure(d):
    """Make program header 2 the new segment (once). h = [type, flags, offset, vaddr, paddr, filesz, memsz, align]."""
    h = _hdr(d, 2)
    if h[3] == NEWBASE:
        return h
    assert h[0] == 1 and h[5] == 0 and h[6] == 0 and h[3] == 0, "program header 2 is not empty"
    data = _hdr(d, 1)
    assert data[3] + data[6] <= NEWBASE, "the data segment reaches the new section"
    shoff, = struct.unpack_from(">Q", d, 40)
    shentsize, shnum = struct.unpack_from(">HH", d, 58)
    assert shoff + shentsize * shnum == len(d), "section header table is not at the end"
    table = bytes(d[shoff:])
    del d[shoff:]
    offset = (len(d) + 0xFFFF) & ~0xFFFF
    d += bytes(offset - len(d) + RESERVE)
    struct.pack_into(">Q", d, 40, len(d))
    d += table
    h = [1, _hdr(d, 0)[1], offset, NEWBASE, NEWBASE, 0, 0, 0x10000]
    _put_hdr(d, 2, h)
    return h


def cave(d, fixed=None, align=16):
    """Address for a patch's code. fixed = the address the legacy build used (None: right after the text)."""
    if NEW and SLOTS:
        _ensure(d)
        s = _myslot()
        return (s[1] + align - 1) & ~(align - 1)
    if NEW:
        h = _ensure(d)
        return NEWBASE + ((h[5] + align - 1) & ~(align - 1))
    if fixed is not None:
        return fixed
    return (BASE + _hdr(d, 0)[5] + 15) & ~15


def commit(d, va, blob):
    """Write blob at va (an address cave() gave out, or later in the same region) and grow the segment."""
    if NEW and SLOTS:
        s = _myslot()
        assert s[0] <= va and va + len(blob) <= s[2], "%s: %#x+%#x outside its slot %#x..%#x" % (
            os.path.basename(sys.argv[0]), va, len(blob), s[0], s[2])
        s[1] = max(s[1], va + len(blob))
    if NEW:
        h = _ensure(d)
        at = va - NEWBASE
        assert at >= h[5] or not any(d[h[2] + at:h[2] + at + len(blob)]), "the space is not free"
        assert at + len(blob) <= RESERVE, "new section is full (%d bytes)" % (at + len(blob))
        d[h[2] + at:h[2] + at + len(blob)] = blob
        h[5] = h[6] = max(h[5], at + len(blob))
        _put_hdr(d, 2, h)
        return
    h = _hdr(d, 0)
    start = va - BASE
    assert h[0] == 1 and h[3] == BASE
    assert not any(d[start:start + len(blob)]), "the space is not free"
    assert va + len(blob) <= GAP_END, "no room before the data segment (%d bytes)" % len(blob)
    d[start:start + len(blob)] = blob
    h[5] = h[6] = max(h[5], start + len(blob))
    _put_hdr(d, 0, h)


def fileoff(d, va):
    """File offset of an address in the text segment or the new section."""
    if NEW and va >= NEWBASE:
        return _hdr(d, 2)[2] + va - NEWBASE
    return va - BASE


def define(name, va):
    """Tell later patches where a routine is."""
    if not (NEW and SYMS):
        return
    syms = json.load(open(SYMS)) if os.path.exists(SYMS) else {}
    syms[name] = va
    json.dump(syms, open(SYMS, "w"))


def lookup(name, legacy):
    """Address of a routine an earlier patch defined (legacy: the fixed address it always had)."""
    if not NEW:
        return legacy
    return json.load(open(SYMS))[name]


def finish(d):
    """Trim the reserve and put the section header table right behind the new section."""
    h = _hdr(d, 2)
    if h[3] != NEWBASE:
        return
    shoff, = struct.unpack_from(">Q", d, 40)
    shentsize, shnum = struct.unpack_from(">HH", d, 58)
    table = bytes(d[shoff:])
    assert len(table) == shentsize * shnum
    del d[h[2] + h[5]:]
    d += bytes(-len(d) % 8)
    struct.pack_into(">Q", d, 40, len(d))
    d += table
