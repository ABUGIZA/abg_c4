"""Give the pieces of a structure that never move the collision they show: its remainder pieces (abg_fr_<short>_rNN:
the rest of a clipped map model, e.g. the track on the bank beyond a bridge) and its fixed chunks (flag 1, e.g. the
approach road of ls_bridge_river). fracbuild left remainders without any collision and fixed chunks with only what the
map still had there, expecting the map to keep the rest; but where deck_collision.py moved that collision into the
standing proxy it vanished with the proxy when the structure fell (seen 13 Dec 2026: ls_bridge_rail, the track on the
west bank; ls_bridge_river, 540 points of its west approach drawn but with nothing under them after a fall of zone 1 -
abg_fr_rv_126 draws 15 x 13 m of road and had one collision triangle).

The proxy's triangles are kept only where the piece itself has a visible surface (finish_chunks.fit, 0.24 m), so no
invisible wall is added; collision a piece already has is kept, and what it already covers is not added twice. What the
piece still draws with no collision within 0.3 m of it then gets its drawn surface as collision (the map's collision
can lie 0.3-0.5 m off the drawn road): whatever a piece that never moves shows can be stood on. Their
archetypes get the piece's own name as physics dictionary (without it the game never loads the collision inside the
.ydr).
Blender -- <stream/frac with the current pieces> <output directory> [write] [structure ...]
"""
import re
import sys
from pathlib import Path

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from structbuild import RES, try_load_asset, save_asset
from structlib import child_world
from fracbuild import TARGET, box_tris, make_bounds
from finish_chunks import surface

TOL = 0.24
# what a piece draws with no collision within this distance gets its drawn surface as collision: the map's collision
# can lie 0.3-0.5 m off the drawn road (abg_fr_rv_126: 314 m2 drawn, 59 m2 of it within TOL of the proxy)
COVER = 0.3


def proxy_triangles(sid):
    d = try_load_asset(str(RES / 'stream/struct' / ('abg_st_%s.ydr' % sid)))
    tris, mats, other = [], [], 0
    for c in d.bounds.children or []:
        if not getattr(c, 'geometry_vertices', None):
            other += 1
            continue
        V = child_world(c)
        for pr in c.geometry_primitives:
            idx = list(pr.vertices)
            if len(idx) == 3:
                tris.append(V[idx]); mats.append(pr.material)
            elif len(idx) == 4:
                for t in box_tris(V[idx]):
                    tris.append(np.array(t)); mats.append(pr.material)
            else:
                other += 1
    return np.array(tris, dtype=float).reshape(-1, 3, 3), mats, other


def own_triangles(d):
    """The collision a piece already has, as triangles in its own space (boxes split), and how many other primitives."""
    tris, mats, other = [], [], 0
    for c in (getattr(d.bounds, 'children', None) or []) if d.bounds is not None else []:
        if not getattr(c, 'geometry_vertices', None):
            other += 1
            continue
        V = child_world(c)
        for pr in c.geometry_primitives:
            idx = list(pr.vertices)
            if len(idx) == 3:
                tris.append(V[idx]); mats.append(pr.material)
            elif len(idx) == 4:
                for t in box_tris(V[idx]):
                    tris.append(np.array(t)); mats.append(pr.material)
            else:
                other += 1
    return np.array(tris, dtype=float).reshape(-1, 3, 3), mats, other


def fit_strict(T, M, mesh):
    """finish_chunks.fit without its fallback patch: only the parts of each triangle that lie on the piece's surface."""
    tree = BVHTree.FromPolygons(mesh.reshape(-1, 3).tolist(), np.arange(mesh.size // 3).reshape(-1, 3).tolist(), all_triangles=True)
    out, mats = [], []

    def supported(p):
        return tree.find_nearest(tuple(p), TOL)[0] is not None

    def near(t):
        # cheap test first: any point of the triangle within 1 m of the surface
        for p in (*t, *(t + (np.roll(t, -1, axis=0) - t) * .5), t.mean(axis=0)):
            if tree.find_nearest(tuple(p), 1.0 + float(np.max(np.linalg.norm(t - t.mean(axis=0), axis=1))))[0] is not None:
                return True
        return False

    def visit(t, mat, depth=0):
        edge = np.roll(t, -1, axis=0) - t
        lengths = np.sum(edge * edge, axis=1)
        probes = [supported(x) for x in (*t, *(t + edge * .5), t.mean(axis=0))]
        if all(probes):
            out.append(t); mats.append(mat)
            return
        i = int(lengths.argmax())
        if depth >= 12 or lengths[i] < 0.12 or (not any(probes) and lengths[i] < 2.25):
            return
        a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
        half = (a + b) * .5
        visit(np.array([a, half, c]), mat, depth + 1)
        visit(np.array([half, b, c]), mat, depth + 1)

    for t, m in zip(T, M):
        if near(t):
            visit(t, m)
    return out, mats


def top_surface(d):
    """The drawn triangles of a piece's most detailed model only (its lower details would add a second, coarser skin)."""
    keys = list(d.models.keys())
    k = next((x for x in keys if 'HIGH' in str(x).upper()), keys[0])
    return np.concatenate([g.vertex_buffer['Position'][g.index_buffer].reshape(-1, 3, 3) for m in d.models[k] for g in m.geometries])


def uncovered(mesh, coll, tol=COVER):
    """The parts of a piece's drawn surface that no collision lies on (none within `tol`), split down to 0.35 m."""
    if not len(coll):
        return [t for t in mesh]
    tree = BVHTree.FromPolygons(coll.reshape(-1, 3).tolist(), np.arange(coll.size // 3).reshape(-1, 3).tolist(),
                                all_triangles=True)
    out = []

    def bare(p):
        return tree.find_nearest(tuple(p), tol)[0] is None

    def visit(t, depth=0):
        edge = np.roll(t, -1, axis=0) - t
        lengths = np.sum(edge * edge, axis=1)
        probes = [bare(x) for x in (*t, *(t + edge * .5), t.mean(axis=0))]
        if not any(probes):
            return
        i = int(lengths.argmax())
        if all(probes) or depth >= 12 or lengths[i] < 0.12:
            if probes[-1] or all(probes):
                out.append(t)
            return
        a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
        half = (a + b) * .5
        visit(np.array([a, half, c]), depth + 1)
        visit(np.array([half, b, c]), depth + 1)

    for t in mesh:
        visit(np.array(t, dtype=float))
    return out


MAX_VERTS = 16000      # a non-BVH geometry bound takes at most 16383 vertices (Sollumz refuses the export beyond)


def split_bounds(T, M):
    """make_bounds, split along the longest side into several geometries while one would pass MAX_VERTS
    (abg_fr_rl_048: 16120 triangles on 17074 vertices)."""
    T = np.asarray(T, dtype=float).reshape(-1, 3, 3)
    todo, parts = [np.arange(len(T))], []
    while todo:
        g = todo.pop()
        if len(np.unique(np.round(T[g].reshape(-1, 3), 4), axis=0)) <= MAX_VERTS and len(g) < 32768:
            parts.append(g)
            continue
        c = T[g].mean(1)
        o = g[np.argsort(c[:, int(np.argmax(np.ptp(c, axis=0)))])]
        todo += [o[:len(o) // 2], o[len(o) // 2:]]
    comps = [b for b in (make_bounds(T[g], [M[i] for i in g], np.zeros(3), M[g[0]]) for g in parts) if b is not None]
    if len(comps) < 2:
        return comps[0] if comps else None
    root = comps[0]
    root.children = [k for b in comps for k in b.children]
    lo = np.min([tuple(k.bb_min) for k in root.children], axis=0)
    hi = np.max([tuple(k.bb_max) for k in root.children], axis=0)
    ext = hi - lo
    root.bb_min, root.bb_max = Vector(tuple(lo)), Vector(tuple(hi))
    root.centroid = Vector(tuple((lo + hi) / 2))
    root.radius_around_centroid = float(np.linalg.norm(ext) / 2)
    root.volume = float(np.prod(np.maximum(ext, 0.05)))
    root.inertia = Vector(((ext[1] ** 2 + ext[2] ** 2) / 12, (ext[0] ** 2 + ext[2] ** 2) / 12, (ext[0] ** 2 + ext[1] ** 2) / 12))
    print('    collision split into %d geometries (vertex limit)' % len(root.children), flush=True)
    return root


def area(T):
    T = np.array(T).reshape(-1, 3, 3)
    return float(0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum()) if len(T) else 0.0


def main(src, out, write, only=()):
    out.mkdir(parents=True, exist_ok=True)
    done = {}
    for lua in sorted((RES / 'shared/frac').glob('*.lua')):
        if lua.stem.endswith('_bake'):
            continue
        sid = lua.stem
        if only and sid not in only:
            continue
        block = lua.read_text(encoding='utf-8').split('chunks = {')[1].split('\n    },')[0]
        rows = []
        for line in block.strip().splitlines():
            m = re.search(r"\{ `(abg_fr_\w+)`, vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\), \d+, (\d+),", line)
            if m and (re.search(r'_r\d+$', m.group(1)) or int(m.group(5)) & 1):
                rows.append((m.group(1), np.array([float(m.group(i)) for i in (2, 3, 4)])))
        if not rows:
            continue
        P, M, other = proxy_triangles(sid)
        print('%s: proxy %d triangles (%.0f m2), %d other primitives; %d pieces that never move' % (
            sid, len(P), area(P), other, len(rows)), flush=True)
        for name, pivot in rows:
            d = try_load_asset(str(src / (name + '.ydr')))
            mesh = surface([d])
            # only the proxy triangles that reach the piece's box (1 m around it): the rest cannot lie on its surface
            lo3, hi3 = mesh.reshape(-1, 3).min(0) + pivot - 1.0, mesh.reshape(-1, 3).max(0) + pivot + 1.0
            near_box = np.nonzero(np.all(P.max(1) >= lo3, axis=1) & np.all(P.min(1) <= hi3, axis=1))[0]
            T, TM = fit_strict(P[near_box] - pivot, [M[i] for i in near_box], mesh)
            had, hmats, hother = own_triangles(d)
            if hother:
                print('  %s: its collision has %d primitives that are not triangles - left as it is' % (name, hother), flush=True)
                continue
            if T and len(had):
                # what the piece's own collision already holds is not added again
                tree = BVHTree.FromPolygons(had.reshape(-1, 3).tolist(), np.arange(had.size // 3).reshape(-1, 3).tolist(),
                                            all_triangles=True)
                keep = [i for i, t in enumerate(T) if not all(
                    tree.find_nearest(tuple(p), 0.05)[0] is not None for p in (*t, np.mean(t, axis=0)))]
                T, TM = [T[i] for i in keep], [TM[i] for i in keep]
            # what it still draws with no collision on it: its drawn surface, with the material of the nearest proxy
            # triangle (its own collision's first material when the proxy has nothing near)
            coll = np.array(list(had) + list(T), dtype=float).reshape(-1, 3, 3)
            R = uncovered(top_surface(d), coll)
            if R:
                if len(near_box):
                    sub = P[near_box] - pivot
                    pt = BVHTree.FromPolygons(sub.reshape(-1, 3).tolist(), np.arange(sub.size // 3).reshape(-1, 3).tolist(),
                                              all_triangles=True)
                    fall = M[near_box[0]]
                    RM = []
                    for t in R:
                        hit = pt.find_nearest(tuple(np.mean(t, axis=0)), 3.0)
                        RM.append(M[near_box[hit[2]]] if hit[2] is not None else fall)
                else:
                    RM = [(hmats or M)[0]] * len(R)
                print('  %s: drawn surface with no collision on it: +%d triangles, %.0f m2' % (name, len(R), area(R)), flush=True)
                T, TM = list(T) + list(R), list(TM) + RM
            if not T:
                print('  %s: nothing to add (render %.0f m2, own collision %.0f m2) - left as it is' % (
                    name, area(mesh), area(had)), flush=True)
                continue
            Tw = np.array(T) + pivot
            print('  %s: +%d collision triangles, %.0f m2 (had %d, %.0f m2; render %.0f m2), x %.1f..%.1f y %.1f..%.1f z %.1f..%.1f' % (
                name, len(T), area(T), len(had), area(had), area(mesh), Tw[:, :, 0].min(), Tw[:, :, 0].max(),
                Tw[:, :, 1].min(), Tw[:, :, 1].max(), Tw[:, :, 2].min(), Tw[:, :, 2].max()), flush=True)
            allT = list(had) + list(T)
            allM = list(hmats) + list(TM)
            np.save(out / (name + '_col.npy'), Tw)
            if write:
                d.bounds = split_bounds(allT, allM)
                save_asset(d, TARGET, out, name)
                done[name] = True
    if write and done:
        y = try_load_asset(str(src.parent / 'abg_c4_frac.ytyp'))
        n = 0
        for a in y.archetypes:
            if str(a.name) in done:
                a.physics_dictionary = str(a.name)
                n += 1
        assert n == len(done), (n, len(done))
        save_asset(y, TARGET, out, 'abg_c4_frac')
        print('ytyp: %d archetypes now carry their collision' % n)
    print('REST DONE', len(done))


if __name__ == '__main__':
    a = sys.argv[sys.argv.index('--') + 1:]
    main(Path(a[0]), Path(a[1]), len(a) > 2 and a[2] == 'write', set(a[3:]))
