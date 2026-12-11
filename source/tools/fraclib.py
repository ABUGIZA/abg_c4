"""Pre-fractured map structures for abg_c4: cut a structure's own models (with their textures) and its collision into
chunks that fit together exactly. Runs inside Blender 5.2 (szio, mathutils).

How a structure is cut: seed points are spread through its volume (finer where it can break, coarser in parts that
never fall such as abutments). Every chunk is the part of the structure nearest to one seed (a Voronoi cell, a
convex shape bounded by the planes halfway between neighbouring seeds), so the faces between chunks are jagged
rather than one straight cut. Triangles are clipped against those planes with all vertex data interpolated (normals,
vertex colours, texture coordinates), and the open cut faces are closed with caps where the cut outline is a closed
loop. Single-sided surfaces (thin walls) also get a back face, so a tumbling chunk shows a wall from both sides."""
import copy
import math

import numpy as np
from mathutils import Vector as MV
from mathutils.kdtree import KDTree

EPS = 1e-5


# ----------------------------------------------------------------------------- vertex data as float rows
class Layout:
    """A vertex format (numpy dtype of a geometry's vertex buffer) as columns of one float matrix."""

    def __init__(self, dtype):
        self.dtype = dtype
        self.fields = []
        col = 0
        for name in dtype.names:
            sub = dtype.fields[name][0]
            shape = sub.shape
            n = int(np.prod(shape)) if shape else 1
            kind = ("pos" if name == "Position" else "nrm" if name == "Normal" else "tan" if name.startswith("Tangent")
                    else "col" if name.startswith("Colour") else "uv" if name.startswith("TexCoord") else "other")
            self.fields.append((name, col, n, kind, sub.base, shape))
            col += n
        self.width = col

    def cols(self, kind):
        return [(c, n) for (_, c, n, k, _, _) in self.fields if k == kind]

    def to_float(self, vb):
        F = np.zeros((len(vb), self.width))
        for name, c, n, _, _, _ in self.fields:
            F[:, c:c + n] = np.asarray(vb[name], dtype=np.float64).reshape(len(vb), n)
        return F

    def from_float(self, F):
        vb = np.zeros(len(F), self.dtype)
        for name, c, n, kind, bt, shape in self.fields:
            v = F[:, c:c + n].copy()
            if kind == "nrm":
                v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
            elif kind == "tan" and n == 4:
                v[:, :3] /= np.maximum(np.linalg.norm(v[:, :3], axis=1, keepdims=True), 1e-9)
                v[:, 3] = np.where(v[:, 3] < 0, -1.0, 1.0)
            if np.issubdtype(bt, np.integer):
                info = np.iinfo(bt)
                v = np.clip(np.rint(v), info.min, info.max)
            vb[name] = v.reshape((len(F),) + tuple(shape)).astype(bt) if shape else v[:, 0].astype(bt)
        return vb

    def transform(self, F, A, t):
        """Rows moved by x -> A x + t (A: 3x3, may hold a uniform scale)."""
        F = F.copy()
        R = A / np.cbrt(abs(np.linalg.det(A)))
        for c, n in self.cols("pos"):
            F[:, c:c + 3] = F[:, c:c + 3] @ A.T + t
        for c, n in self.cols("nrm"):
            F[:, c:c + 3] = F[:, c:c + 3] @ R.T
        for c, n in self.cols("tan"):
            F[:, c:c + 3] = F[:, c:c + 3] @ R.T
        return F


POS_ONLY = None   # collision rows: just x, y, z (3 columns)


# ----------------------------------------------------------------------------- seeds
def frame_of(axis):
    a = np.array([axis[0], axis[1], 0.0])
    a /= np.linalg.norm(a)
    w = np.array([-a[1], a[0], 0.0])
    return np.array([a, w, [0.0, 0.0, 1.0]])          # rows: s, w, z directions (local -> frame: P @ B.T)


def in_region(p_frame, region):
    for k, i in (("s", 0), ("w", 1), ("z", 2)):
        if k in region and not (region[k][0] <= p_frame[i] <= region[k][1]):
            return False
    return True


def make_seeds(points_local, bvh, spec, rng):
    """Jittered grid seeds near the structure's surfaces. spec: axis, cell [s, w, z], fixed (list of regions in the
    s/w/z frame), fixed_cell, near (max distance of a seed from a surface, part of the smallest cell side)."""
    B = frame_of(spec.get("axis", [1.0, 0.0]))
    P = points_local @ B.T
    lo, hi = P.min(0), P.max(0)
    seeds, fixed, reg = [], [], []
    regions = spec.get("fixed", [])
    # passes: the moving part on its grid; then each fixed region on its own grid - a region may set "cell" (a narrow
    # pier needs small cells to get any, a long abutment or road end large ones, or it makes thousands)
    # break bands (spec "bands", made by fracbuild.py around the edges of a bridge's falling zones): fine cells, so the
    # edge that stays and the pieces that break off it are irregular; they win over the fixed regions and the main grid
    bands = spec.get("bands", [])
    passes = [(spec["cell"], False, spec.get("zl"), None)]
    fcell = spec.get("fixed_cell", spec["cell"])
    for ri, r in enumerate(regions):
        passes.append((r.get("cell", fcell), True, r.get("zl", spec.get("fixed_zl")), ri))
    for bi, b in enumerate(bands):
        passes.append((b["cell"], False, None, ("band", bi)))
    for cell, want_fixed, zl, ri in passes:
        cell = np.array(cell, float)
        rlo, rhi = lo.copy(), hi.copy()
        box = regions[ri] if isinstance(ri, int) else bands[ri[1]] if ri is not None else None
        if box is not None:                                  # only the region's own box (within the structure)
            for ax, key in enumerate(("s", "w", "z")):
                if key in box:
                    rlo[ax] = max(rlo[ax], box[key][0])
                    rhi[ax] = min(rhi[ax], box[key][1])
            if np.any(rhi <= rlo):
                continue
        n = np.maximum(1, np.ceil((rhi - rlo) / cell).astype(int))
        start = rlo + ((rhi - rlo) - (n - 1) * cell) / 2     # centred grid
        near = spec.get("near", 0.6) * cell.min()
        if zl:                                               # given heights (a deck, the piers below it)
            n[2] = len(zl)
        for i in range(n[0]):
            for j in range(n[1]):
                for k in range(n[2]):
                    q = start + cell * np.array([i, j, k]) + (rng.random(3) - 0.5) * cell * spec.get("jitter", 0.6)
                    if zl:
                        q[2] = zl[k] + (rng.random() - 0.5) * spec.get("zl_jitter", 0.6)
                    in_band = any(in_region(q, b) for b in bands)
                    if ri is None:
                        if in_band or any(in_region(q, r) for r in regions):
                            continue
                    elif isinstance(ri, tuple):
                        if not in_region(q, bands[ri[1]]) or any(in_region(q, b) for b in bands[:ri[1]]):
                            continue
                    elif in_band or not in_region(q, regions[ri]) or any(in_region(q, r) for r in regions[:ri]):
                        continue
                    isfix = want_fixed
                    pl = q @ B                                   # frame -> local
                    hit = bvh.find_nearest(MV(pl))
                    lim = box["near_m"] if box is not None and "near_m" in box else (spec.get("near_m") or near)
                    if hit[0] is None or hit[3] > lim:
                        continue
                    seeds.append(pl)
                    fixed.append(isfix)
                    reg.append(-1 if ri is None else (-2 - ri[1]) if isinstance(ri, tuple) else ri)
    return np.array(seeds), np.array(fixed, bool), np.array(reg, int)


# ----------------------------------------------------------------------------- clipping
def clip_polygon(rows, tags, n, d, key):
    """Keep the part of a convex polygon with n.x <= d. rows: list of float rows (position in columns 0:3),
    tags: list of frozensets (planes each vertex lies on). Returns (rows, tags)."""
    out_r, out_t = [], []
    m = len(rows)
    ds = [float(np.dot(n, r[:3]) - d) for r in rows]
    for i in range(m):
        a, b = rows[i], rows[(i + 1) % m]
        da, db = ds[i], ds[(i + 1) % m]
        ta, tb = tags[i], tags[(i + 1) % m]
        if da <= EPS:
            out_r.append(a)
            out_t.append(ta | {key} if abs(da) <= EPS else ta)
        if (da < -EPS and db > EPS) or (da > EPS and db < -EPS):
            t = da / (da - db)
            out_r.append(a + (b - a) * t)
            out_t.append((ta & tb) | {key})
    return out_r, out_t


def nearest_seeds(kd, pts):
    return np.array([kd.find(MV(p))[1] for p in pts], dtype=np.int64)


def voronoi_split(tris, seeds, kd, nearest_vert):
    """tris: (nt, 3, k) float rows; nearest_vert: (nt, 3) index of the nearest seed of each corner.
    Returns per chunk: list of (rows (m,k) polygon, tri index) and cap segments {key: [(rowA, rowB, tri index)]}."""
    ns = len(seeds)
    polys = [[] for _ in range(ns)]
    segs = [dict() for _ in range(ns)]
    same = (nearest_vert[:, 0] == nearest_vert[:, 1]) & (nearest_vert[:, 1] == nearest_vert[:, 2])
    for ti in np.nonzero(same)[0]:
        polys[nearest_vert[ti, 0]].append((tris[ti], ti))
    for ti in np.nonzero(~same)[0]:
        T = tris[ti]
        P = T[:, :3]
        c = P.mean(0)
        dmax = max(float(np.linalg.norm(P[v] - seeds[nearest_vert[ti, v]])) for v in range(3))
        edge = max(np.linalg.norm(P[0] - P[1]), np.linalg.norm(P[1] - P[2]), np.linalg.norm(P[2] - P[0]))
        rad = max(np.linalg.norm(P - c, axis=1))
        cand = [i for (_, i, _) in kd.find_range(MV(c), dmax + edge + rad + 1e-3)]
        for k in cand:
            rows = [T[0], T[1], T[2]]
            tags = [frozenset(), frozenset(), frozenset()]
            for j in cand:
                if j == k:
                    continue
                nvec = seeds[j] - seeds[k]
                ln = np.linalg.norm(nvec)
                if ln < 1e-9:
                    continue
                nvec = nvec / ln
                d = float(np.dot(nvec, (seeds[j] + seeds[k]) / 2))
                rows, tags = clip_polygon(rows, tags, nvec, d, j)
                if len(rows) < 3:
                    break
            if len(rows) < 3:
                continue
            R = np.array(rows)
            if polygon_area(R[:, :3]) < 1e-6:
                continue
            polys[k].append((R, ti))
            m = len(rows)
            for i in range(m):
                common = tags[i] & tags[(i + 1) % m]
                for j in common:
                    segs[k].setdefault(j, []).append((rows[i], rows[(i + 1) % m], ti))
    return polys, segs


def polygon_area(P):
    a = np.zeros(3)
    for i in range(1, len(P) - 1):
        a += np.cross(P[i] - P[0], P[i + 1] - P[0])
    return np.linalg.norm(a) / 2


# ----------------------------------------------------------------------------- caps
def chain_loops(segments, close_gap=0.6):
    """segments: list of (pA, pB) positions. Returns closed loops (lists of point indices into pts) and pts."""
    key = lambda p: (round(p[0], 3), round(p[1], 3), round(p[2], 3))
    ids, pts = {}, []
    edges = []
    for a, b in segments:
        ia = ids.setdefault(key(a), len(pts))
        if ia == len(pts):
            pts.append(np.array(a[:3]))
        ib = ids.setdefault(key(b), len(pts))
        if ib == len(pts):
            pts.append(np.array(b[:3]))
        if ia != ib:
            edges.append((ia, ib))
    edges = list({(min(a, b), max(a, b)) for a, b in edges})
    adj = {}
    for ei, (a, b) in enumerate(edges):
        adj.setdefault(a, []).append(ei)
        adj.setdefault(b, []).append(ei)
    used = [False] * len(edges)
    loops, opens = [], []
    for e0 in range(len(edges)):
        if used[e0]:
            continue
        used[e0] = True
        a, b = edges[e0]
        path = [a, b]
        while True:
            nxt = None
            for ei in adj.get(path[-1], []):
                if not used[ei]:
                    nxt = ei
                    break
            if nxt is None:
                break
            used[nxt] = True
            x, y = edges[nxt]
            v = y if x == path[-1] else x
            if v == path[0]:
                path.append(v)
                break
            path.append(v)
        if len(path) > 3 and path[-1] == path[0]:
            loops.append(path[:-1])
        else:
            opens.append(path)
    # open chains: join ends that are close (a cut through a model with small gaps)
    changed = True
    while changed and opens:
        changed = False
        for i in range(len(opens)):
            for j in range(len(opens)):
                if i == j or opens[i] is None or opens[j] is None:
                    continue
                if np.linalg.norm(pts[opens[i][-1]] - pts[opens[j][0]]) < close_gap:
                    opens[i] = opens[i] + opens[j]
                    opens[j] = None
                    changed = True
        opens = [o for o in opens if o]
    for o in opens:
        if len(o) >= 3 and np.linalg.norm(pts[o[-1]] - pts[o[0]]) < close_gap:
            loops.append(o if o[-1] != o[0] else o[:-1])
    return loops, pts


def triangulate_loop(P2):
    """Ear clipping of a simple polygon (n, 2), any orientation. Returns index triples (counter-clockwise)."""
    n = len(P2)
    idx = list(range(n))
    area = sum(P2[idx[i]][0] * P2[idx[(i + 1) % n]][1] - P2[idx[(i + 1) % n]][0] * P2[idx[i]][1] for i in range(n))
    if abs(area) < 1e-6:
        return []
    if area < 0:
        idx.reverse()
    out = []
    guard = 0
    while len(idx) > 3 and guard < 4 * n * n:
        guard += 1
        m = len(idx)
        found = False
        for i in range(m):
            a, b, c = idx[(i - 1) % m], idx[i], idx[(i + 1) % m]
            A, B, C = P2[a], P2[b], P2[c]
            cr = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0])
            if cr <= 1e-9:
                continue
            inside = False
            for o in idx:
                if o in (a, b, c):
                    continue
                Pp = P2[o]
                d1 = (B[0] - A[0]) * (Pp[1] - A[1]) - (B[1] - A[1]) * (Pp[0] - A[0])
                d2 = (C[0] - B[0]) * (Pp[1] - B[1]) - (C[1] - B[1]) * (Pp[0] - B[0])
                d3 = (A[0] - C[0]) * (Pp[1] - C[1]) - (A[1] - C[1]) * (Pp[0] - C[0])
                if d1 >= -1e-9 and d2 >= -1e-9 and d3 >= -1e-9:
                    inside = True
                    break
            if inside:
                continue
            out.append((a, b, c))
            idx.pop(i)
            found = True
            break
        if not found:
            # drop a collinear or reflex vertex that blocks progress (bad outline): stop here
            break
    if len(idx) == 3:
        out.append(tuple(idx))
    return out


def plane_basis(n):
    n = n / np.linalg.norm(n)
    u = np.cross(n, [0.0, 0.0, 1.0])
    if np.linalg.norm(u) < 0.2:
        u = np.cross(n, [1.0, 0.0, 0.0])
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def caps_for(segs_by_key, k, seeds):
    """Cap triangles of chunk k: {key: (normal, [(p0, p1, p2), ...], segments)}. Normal points out of chunk k."""
    out = {}
    for j, segs in segs_by_key.items():
        if len(segs) < 3:
            continue
        nvec = seeds[j] - seeds[k]
        nvec /= np.linalg.norm(nvec)
        loops, pts = chain_loops([(a, b) for a, b, _ in segs])
        if not loops:
            continue
        u, v = plane_basis(nvec)
        tris = []
        for L in loops:
            P = np.array([pts[i] for i in L])
            P2 = np.c_[P @ u, P @ v]
            for a, b, c in triangulate_loop(P2):
                tris.append((P[a], P[b], P[c]))       # CCW in (u, v) with u x v = n: faces +n (out of chunk k)
        if tris:
            out[j] = (nvec, tris, segs)
    return out


# ----------------------------------------------------------------------------- convex hull (mass, centre)
def hull_props(points):
    """Volume, centroid and the hull's triangles of a point set (bmesh convex hull)."""
    import bmesh
    bm = bmesh.new()
    for p in points:
        bm.verts.new(MV(p))
    try:
        bmesh.ops.convex_hull(bm, input=list(bm.verts), use_existing_faces=False)
    except Exception:
        bm.free()
        return 0.0, np.mean(points, 0)
    for v in [v for v in bm.verts if not v.link_faces]:
        bm.verts.remove(v)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.normal_update()
    vol, cen = 0.0, np.zeros(3)
    o = np.mean(points, 0)
    for f in bm.faces:
        a, b, c = (np.array(v.co) - o for v in f.verts)
        dv = np.dot(a, np.cross(b, c)) / 6.0
        vol += dv
        cen += dv * (a + b + c) / 4.0
    bm.free()
    if abs(vol) < 1e-9:
        return 0.0, o
    return abs(vol), o + cen / vol
