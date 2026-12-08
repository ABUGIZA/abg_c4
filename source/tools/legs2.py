"""Feet (support points), centre of mass and height of the target models, from their HIGH LOD vertices."""
import os, json
import numpy as np
from szio.gta5 import try_load_asset

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "idx", "legs")
out = {}


def geoms_of(model):
    for name in ("geometries", "geoms"):
        g = getattr(model, name, None)
        if g is not None:
            return g
    return []


def positions(d):
    pts = []
    models = d.models
    lods = list(models.keys())
    hi = [k for k in lods if "HIGH" in str(k)] or lods[:1]
    for m in models[hi[0]]:
        for g in geoms_of(m):
            vb = getattr(g, "vertex_buffer", None)
            if vb is None:
                for a in dir(g):
                    v = getattr(g, a)
                    if isinstance(v, np.ndarray) and v.dtype.names and "Position" in v.dtype.names:
                        vb = v
                        break
            if vb is not None:
                pts.append(np.asarray(vb["Position"], dtype=np.float64))
    return np.concatenate(pts) if pts else np.zeros((0, 3))


def cluster(xy, r=1.0):
    cl = []
    for p in xy:
        for c in cl:
            if np.linalg.norm(c["s"] / c["n"] - p) < r:
                c["s"] += p
                c["n"] += 1
                break
        else:
            cl.append({"s": p.copy(), "n": 1})
    return [(c["s"] / c["n"]).round(2).tolist() + [c["n"]] for c in cl]


for f in sorted(os.listdir(D)):
    a = try_load_asset(os.path.join(D, f))
    d = a.drawable if hasattr(a, "drawable") and a.drawable is not None else a
    P = positions(d)
    if len(P) == 0:
        print("NOVERTS", f, [x for x in dir(d) if not x.startswith("_")])
        continue
    zmin, zmax = P[:, 2].min(), P[:, 2].max()
    low = P[P[:, 2] < zmin + 0.35]
    feet = cluster(low[:, :2], 1.2 if "pylon" in f else 0.6)
    feet = [c for c in feet if c[2] >= 3]
    out[f] = dict(n=len(P), zmin=round(float(zmin), 2), zmax=round(float(zmax), 2), com=P.mean(0).round(2).tolist(),
                  bbmin=P.min(0).round(2).tolist(), bbmax=P.max(0).round(2).tolist(), feet=feet)
    print(f, json.dumps(out[f]), flush=True)
json.dump(out, open(os.path.join(HERE, "idx", "legs2.json"), "w"), indent=1)
print("LEGS2_DONE")
