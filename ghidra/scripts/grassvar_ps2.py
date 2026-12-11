"""PS2 grass variants of plants.dat: one model per (slot, shape, texture); colour is applied while drawing. Used by
tools/grassbuild_ps2.py (makes the models, writes grass_ids_ps2.json) and patch_grassdraw_ps2.py."""
import json, os


def entries(path):
    """(surface, cover index, key, rgb, intensity, intensity variation, alpha, [scale xy, scale z, var xy, var z, bend, bend var])"""
    for line in open(path, encoding="latin1"):
        f = line.split()
        if len(f) >= 18 and not f[0].startswith(";"):
            yield (f[0].upper(), int(f[1]), (int(f[2]), int(f[3]), int(f[4])), tuple(int(c) for c in f[5:8]), int(f[8]),
                   int(f[9]), int(f[10]), [float(v) for v in f[11:17]])


def keys(path):
    return sorted({e[2] for e in entries(path)})


def variants(path):
    ids = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "grass_ids_ps2.json")))
    assert len(ids) == len(keys(path)), "plants.dat changed: run tools/grassbuild_ps2.py again"
    return dict(zip(keys(path), ids))
