"""The ground a fallen structure leaves where the map draws none: abg_st_<sid>_floor, a drawn floor with collision.

Some map models stand over a hole in the ground: the map draws no ground under them, they cover it. When one falls
the hole shows as grey sky through the ground: under the church of Strawberry (ls_church), at the culvert of the
Alamo wash (bridge_cnc), under the FIB tower (seen in game 13 Dec 2026). The map's other models around are mostly
not in the extracted files (online packs), so the hole itself cannot be found offline: the floor covers the whole
footprint (where the structure's own models stood), SINK under the height the player walks on there after the fall,
as the game measured it (/c4holes <id> <step> 0 1: the "ground" lines of the client log - the map's collision files
read here miss what the online packs add: no collision at all inside the church, while the game has its floor),
else the map's collision read here, else the structure's own collision, else its foot. Where the map draws
its ground the floor stays under it, unseen; where it draws none, the floor shows. It is drawn with the structure's
own floor (its largest upward face near its foot: shader and texture set), its collision takes the material of the
structure's collision.

Blender -- <map cache> <folder of height scans: <sid>.txt> <output directory> <sid> [<sid> ...] [write]
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
from mathutils import Quaternion, Vector as MV
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import structlib as S  # noqa: E402
import fracbake as FK  # noqa: E402
import fracbuild as FB  # noqa: E402
from fracbuild import (RES, TARGET, Archetype, ArchetypeAssetType, ArchetypeType, AssetDrawable, Geometry, LodLevel, Model,  # noqa: E402
                       ShaderGroup, Vector, build_geometry, cap_rows, make_bounds, render_slots, save_asset, try_load_asset,
                       txd_index, used_embedded)
from rest_ground import proxy_triangles, structure_frame  # noqa: E402

CELL = 0.5        # grid of the footprint (m)
CELLS = {'ls_fib_tower': 1.0}   # wider where the footprint is large: one collision part holds at most 32767 triangles
DITCH = {'bridge_cnc'}          # where the game hit nothing under it the ground is its foot (the wash under the culvert),
                                # not the height of the ground beside it (that buried the pieces that fell in)
HOLLOW = {'bridge_cnc': 0}      # the map's road runs on over the culvert as a thin shell with nothing under it: with the
                                # pipe and its headwalls gone the sky showed under the road from the ditch (seen in game
                                # 13 Dec 2026). There the floor is also drawn from below, walled down to the foot at its
                                # edge and given a bottom (drawn only: the floor's own collision stays the lid). The value:
                                # the local axis the road runs along (0 = x): at its two ends the wall rises to the road
                                # around it even where the floor itself lies at the foot (a slit of sky stayed there)
FOOT = 3.0        # heights are looked for within this much of the structure's foot
SINK = 0.05       # the floor lies this much under the height found, so it never shows through the map's own ground


def base_z(sid):
    txt = (RES / 'shared/structures.lua').read_text(encoding='utf-8')
    block = re.search(r'\n    %s = \{(.*?)\n    \},' % re.escape(sid), txt, re.S).group(1)
    return float(re.search(r'base = ([-\d.]+)', block).group(1))


def bvh(T):
    T = np.asarray(T, dtype=float).reshape(-1, 3, 3)
    if not len(T):
        T = np.zeros((1, 3, 3))
    return BVHTree.FromPolygons(T.reshape(-1, 3).tolist(), np.arange(len(T) * 3).reshape(-1, 3).tolist(), all_triangles=True)


def down(tree, x, y, top, depth):
    hit = tree.ray_cast(MV((x, y, top)), MV((0.0, 0.0, -1.0)), depth)
    return None if hit[0] is None else hit[0].z


def floor_look(slots, lb):
    """The structure's own floor: the texture slot with the most upward area near its foot -> (slot, rows, m per uv)."""
    best = None
    for reach in (1.5, 6.0, 1e9):
        for slot in slots:
            lay = slot['lay']
            pc = lay.cols('pos')[0][0]
            P = slot['tris'][:, :, pc:pc + 3]
            N = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
            A = np.linalg.norm(N, axis=1) / 2
            up = (N[:, 2] / np.maximum(2 * A, 1e-9) > 0.7) & (P[:, :, 2].mean(1) < lb + reach)
            if not up.any() or (best and A[up].sum() <= best[0]):
                continue
            rows = slot['tris'][up]
            scale = 1.0
            if lay.cols('uv'):
                uc = lay.cols('uv')[0][0]
                dp = np.linalg.norm(rows[:, 1, pc:pc + 3] - rows[:, 0, pc:pc + 3], axis=1)
                du = np.linalg.norm(rows[:, 1, uc:uc + 2] - rows[:, 0, uc:uc + 2], axis=1)
                ok = du > 1e-6
                if ok.any():
                    scale = float(np.median(dp[ok] / du[ok]))
            best = (A[up].sum(), slot, rows, scale)
        if best:
            return best
    return None


def hollow_rows(slot, seg, scale, H, lay, lb, road_axis, cell, shade=90.0, reach=1.5):
    """Drawn-only faces that close the space under a floor lying over a hollow (HOLLOW): where the floor is over its
    foot it is drawn again facing down, its outer edge is walled down to under the foot (both faces) and a bottom
    lies under it. At the two ends of the road (its edges across road_axis) the wall rises from a hole (floor at the
    foot) to the highest floor within reach of it: the road beside it. Darker (the sky light channel) than the open floor: it is under the road."""
    span = int(round(reach / cell))

    def road_top(k):
        near = ((k[0] + a, k[1] + b) for a in range(-span, span + 1) for b in range(-span, span + 1))
        return max(H[q][2] for q in near if q in H)
    lay_ = slot['lay']
    low = lb - SINK - 0.10
    up, dn = np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, -1.0])
    ex, ey = np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])
    rows = []
    nx, ny = lay.shape
    for i in range(nx):
        for j in range(ny):
            if not lay[i, j]:
                continue
            c = [H[(i, j)], H[(i + 1, j)], H[(i + 1, j + 1)], H[(i, j + 1)]]
            if min(p[2] for p in c) > lb + 0.5:
                for t in ([c[0], c[2], c[1]], [c[0], c[3], c[2]]):          # the floor seen from below
                    rows += cap_rows(slot, np.array(t), dn, ex, ey, seg, scale)
                b = [np.array([p[0], p[1], low]) for p in c]                    # and a bottom under it
                for t in ([b[0], b[1], b[2]], [b[0], b[2], b[3]]):
                    rows += cap_rows(slot, np.array(t), up, ex, ey, seg, scale)
            # the edge of the floor: walled down to the bottom where it is over the foot
            for (di, dj), (ka, kb) in (((0, -1), ((i, j), (i + 1, j))), ((1, 0), ((i + 1, j), (i + 1, j + 1))),
                                       ((0, 1), ((i + 1, j + 1), (i, j + 1))), ((-1, 0), ((i, j + 1), (i, j)))):
                ni, nj = i + di, j + dj
                if 0 <= ni < nx and 0 <= nj < ny and lay[ni, nj]:
                    continue
                a, b = H[ka], H[kb]
                if (di, dj)[road_axis] != 0:              # an end of the road: where the floor lies at the foot there
                    # (a hole: no ground found) up to the road beside it; elsewhere it is right under the map's ground
                    # already (higher, the wall stuck out of the slope of the bank as black lines: seen 13 Dec 2026)
                    a = np.array([a[0], a[1], road_top(ka) if a[2] <= lb + 0.5 else a[2]])
                    b = np.array([b[0], b[1], road_top(kb) if b[2] <= lb + 0.5 else b[2]])
                if max(a[2], b[2]) <= lb + 0.5:
                    continue
                a0, b0 = np.array([a[0], a[1], low]), np.array([b[0], b[1], low])
                u = (b - a)[:2]
                u = np.array([u[0], u[1], 0.0]) / max(np.linalg.norm(u), 1e-6)
                n_out = np.array([float(di), float(dj), 0.0])
                for t, n in (([a, a0, b0], n_out), ([a, b0, b], n_out), ([a, b0, a0], -n_out), ([a, b, b0], -n_out)):
                    rows += cap_rows(slot, np.array(t), n, u, up, seg, scale)
    for c, n in lay_.cols('col'):
        for r in rows:
            r[c] = shade
            if n >= 4:
                r[c + 3] = 255.0
    print('  hollow: %d drawn triangles under the floor' % (len(rows) // 3), flush=True)
    return rows


def measured(sid, folder, oz, lb):
    """Heights the game hit after the fall, near the foot: KD tree of (x, y) and the heights (local)."""
    f = folder / ('%s.txt' % sid)
    pts = []
    if f.exists():
        for line in f.read_text().splitlines():
            w = line.split()
            if len(w) >= 6 and w[0] == 'ground':
                z = float(w[5]) - oz
                if abs(z - lb) <= FOOT:
                    pts.append((float(w[2]), float(w[3]), z))
    kd = KDTree(max(1, len(pts)))
    for i, (x, y, _) in enumerate(pts):
        kd.insert((x, y, 0.0), i)
    kd.balance()
    return kd, np.array([p[2] for p in pts])


def build(sid, cache, ents, txds, spec, heights, out, write):
    o, q, lo, hi, hidden = structure_frame(sid)
    lb = base_z(sid) - o[2]
    kd, hz = measured(sid, heights, o[2], lb)
    CELL = CELLS.get(sid, globals()['CELL'])
    st = [s for s in spec['structures'] if s['id'] == sid][0]
    parts, main_e, M0inv, _, clip = FB.structure_parts(st, ents, cache)
    slots = render_slots(parts, M0inv, txds, st, clip)
    own = []
    for slot in slots:
        pc = slot['lay'].cols('pos')[0][0]
        own.append(slot['tris'][:, :, pc:pc + 3])
    own = bvh(np.concatenate(own))
    ground = bvh(FK.ground_tris(st, cache, M0inv, lo, hi, pad=2.0))
    P, M = proxy_triangles(sid)[1:]
    proxy = bvh(P)
    plo, phi = P.reshape(-1, 3).min(0), P.reshape(-1, 3).max(0)
    lo = np.minimum(lo, plo); hi = np.maximum(hi, phi)
    xs = np.arange(np.floor(lo[0] / CELL) * CELL, hi[0] + CELL, CELL)
    ys = np.arange(np.floor(lo[1] / CELL) * CELL, hi[1] + CELL, CELL)
    nx, ny = len(xs), len(ys)
    # the footprint: where its own models or its collision object stood (the FIB tower's collision reaches 15 m past
    # its models over its lobby: with the tower gone nothing was under that, 212 points of the plaza fell through)
    foot = np.zeros((nx, ny), bool)
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            foot[i, j] = any(down(t, x + CELL / 2, y + CELL / 2, top, top - lo[2] + 10.0) is not None
                             for t, top in ((own, hi[2] + 5.0), (proxy, float(P[:, :, 2].max()) + 5.0)))
    if not foot.any():
        print('%s: no footprint' % sid, flush=True)
        return None
    lay_c = foot.copy()                                   # and one cell around it, against seams at its edge
    lay_c[1:] |= foot[:-1]; lay_c[:-1] |= foot[1:]; lay_c[:, 1:] |= foot[:, :-1]; lay_c[:, :-1] |= foot[:, 1:]
    if sid in HOLLOW:                                     # over a hollow: the whole rectangle, its walls then close it
        ii, jj = np.where(lay_c.any(1))[0], np.where(lay_c.any(0))[0]     # (a notch in a jagged edge let the sky in)
        lay_c[ii.min():ii.max() + 1, jj.min():jj.max() + 1] = True
    src = {'game': 0, 'near': 0, 'map': 0, 'own': 0, 'foot': 0}

    def height(x, y):
        near = kd.find_range((x, y, 0.0), 0.8) if len(hz) else []
        if near:
            src['game'] += 1
            return float(min(hz[i] for _, i, _ in near))     # the lowest: never over the map's ground beside a step
        for tree, k in ((ground, 'map'), (proxy, 'own')):
            z = down(tree, x, y, lb + FOOT, 2 * FOOT)
            if z is not None:
                src[k] += 1
                return z
        if len(hz) and sid not in DITCH:                    # no ground known here: as the nearest the game hit around
            _, i, d = kd.find((x, y, 0.0))
            if d <= 8.0:
                src['near'] += 1
                return float(hz[i])
        src['foot'] += 1
        return lb
    H, tris = {}, []
    for i in range(nx):
        for j in range(ny):
            if not lay_c[i, j]:
                continue
            c = []
            for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                k = (i + a, j + b)
                if k not in H:
                    x, y = xs[0] + k[0] * CELL, ys[0] + k[1] * CELL
                    H[k] = np.array([x, y, height(x, y) - SINK])
                c.append(H[k])
            tris += [np.array([c[0], c[1], c[2]]), np.array([c[0], c[2], c[3]])]
    T = np.array(tris)
    best = floor_look(slots, lb)
    print('%s: footprint %.0f m2, floor %d triangles, z %.2f..%.2f over its foot (heights: %s); look: %s' % (
        sid, foot.sum() * CELL * CELL, len(T), T[:, :, 2].min() - lb, T[:, :, 2].max() - lb, src,
        ('%s %s (txd %s, %.2f m per texture, %.0f m2 of it)' % (best[1]['name'], best[1]['shader'].preset_filename,
                                                               best[1]['txd'], best[3], best[0])) if best else 'none'), flush=True)
    np.save(out / ('%s_floor.npy' % sid), T)
    if not write or not best:
        return None
    _, slot, rows, scale = best
    seg = rows.reshape(-1, rows.shape[2])
    out_rows = []
    for t in T:
        out_rows += cap_rows(slot, t, np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), seg,
                             max(scale, 0.05))
    # vertex colours: the first channel is the light of the sky the game baked into the model (ambient occlusion): the
    # floor of the culvert came out black with the dark one of the floor under it (seen in game 13 Dec 2026). Open sky
    # here: full; the others (light of lamps, ...) as the floor it copies.
    for c, n in slot['lay'].cols('col'):
        for r in out_rows:
            r[c] = 255.0
            if n >= 4:
                r[c + 3] = 255.0
    if sid in HOLLOW:
        out_rows += hollow_rows(slot, seg, max(scale, 0.05), H, lay_c, lb, HOLLOW[sid], CELL)
    name = 'abg_st_%s_floor' % sid
    shader = slot['shader']
    emb = used_embedded(shader, slot['emb']) if slot['emb'] else {}
    geoms = [Geometry(slot['vdt'], vb, ib, np.zeros(0, np.uint32), 0) for vb, ib in build_geometry(slot, out_rows, np.zeros(3))]
    d = AssetDrawable()
    d.name = name
    d.shader_group = ShaderGroup([shader], emb)
    d.models = {LodLevel.HIGH: [Model(0, geoms, slot['mask'] or 255, False, 0, 0)]}
    d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
    mats = []
    for t in T:                                       # collision: the structure's own material nearest to it
        hit = proxy.find_nearest(MV(tuple(t.mean(0))))
        mats.append(M[hit[2]] if hit[0] is not None and hit[2] < len(M) else M[0])
    d.bounds = make_bounds(T, mats, np.zeros(3), M[0])
    save_asset(d, TARGET, out, name)
    lo3, hi3 = T.reshape(-1, 3).min(0), T.reshape(-1, 3).max(0)
    return Archetype(name, ArchetypeType.BASE, 0, 300.0, 0, 60.0, slot['txd'], '', '', name,
                     Vector(tuple(lo3)), Vector(tuple(hi3)), Vector(tuple((lo3 + hi3) / 2)),
                     float(np.linalg.norm(hi3 - lo3) / 2), name, ArchetypeAssetType.DRAWABLE, [])


def main(cache_root, heights, out, sids, write):
    out.mkdir(parents=True, exist_ok=True)
    spec = json.loads((Path(__file__).resolve().parent / 'structures.json').read_text(encoding='utf-8'))
    cache = S.Cache(str(cache_root), spec.get('sources'), spec.get('game_dlc'))
    ents = S.load_entities(cache)
    txds = txd_index(cache)
    archs = [a for a in (build(sid, cache, ents, txds, spec, heights, out, write) for sid in sids) if a is not None]
    if write and archs:
        y = try_load_asset(str(RES / 'stream' / 'abg_c4_structs.ytyp'))
        y.name = 'abg_c4_floor'
        y.archetypes = archs
        save_asset(y, TARGET, out, 'abg_c4_floor')
        print('ytyp abg_c4_floor: %d archetypes' % len(archs))
    print('FLOOR DONE', len(archs))


if __name__ == '__main__':
    a = sys.argv[sys.argv.index('--') + 1:]
    w = a[-1] == 'write'
    main(Path(a[0]), Path(a[1]), Path(a[2]), a[3:-1] if w else a[3:], w)
