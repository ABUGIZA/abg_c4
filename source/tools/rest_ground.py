"""The ground a structure leaves after it falls: abg_st_<sid>_rest, a collision object spawned while it is down.

The standing collision object (abg_st_<sid>, the proxy) took over collision cut out of the map: the structure's own,
but with it map surfaces that stay in sight when it falls (the river bed under ls_bridge_river, the concrete beside
the track of ls_bridge_rail, the paths at the ends of ls_bridge_canal - seen 13 Dec 2026). With the proxy gone after a
collapse those surfaces had no collision at all: a player walked through them and fell out of the world.

Kept from the proxy: only where the game found no collision at all after a collapse (a scan in game, /c4holes <id> 1:
the "hole" lines of the client log), only the parts of it that no piece of the structure draws (more than 0.5 m from
every chunk: what a chunk draws goes with it or is carried by it), and of those only the lowest layer (the ground,
not a deck that hangs over it). Cut to the cells the scan found empty, widened by a quarter of a metre against seams.

And only what is not the structure's own: more than half a metre from every model of it (its parts in
shared/structures.lua, read from the extracted map files: the models it hides without breaking them too). Without
that the first dry run kept 4000 m2 of the FIB tower's own floors, up to 110 m over the plaza: an invisible roof in
the air.

Blender -- <stream/frac with the current chunks> <folder of scans: <sid>.txt> <output directory> <map cache> [write]
"""
import re
import sys
from pathlib import Path

import json
import numpy as np
from mathutils import Quaternion, Vector as MV
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from structbuild import RES, try_load_asset, save_asset
from structlib import child_world
from fracbuild import TARGET, box_tris, make_bounds
from finish_chunks import surface
import structlib as S

NEAR = 0.5        # a proxy surface this close to a chunk's surface belongs to that chunk
LAYER = 2.0       # kept: up to this much over the lowest walkable surface of a cell
PAD = 0.25        # each scanned cell widened by this much on every side
MAP_PAD = 30.0    # map models this far around the structure's box are read (floor_patch.py)
# kept at most this high over the structure's foot: the FIB tower's collision object holds the floors of its interior,
# up to 110 m over the plaza (an invisible roof in the air when they are kept); its plaza is within 3 m of its foot
TOP = {'ls_fib_tower': 3.0}


def proxy_triangles(sid):
    d = try_load_asset(str(RES / 'stream/struct' / ('abg_st_%s.ydr' % sid)))
    tris, mats = [], []
    for c in d.bounds.children or []:
        if not getattr(c, 'geometry_vertices', None):
            continue
        V = child_world(c)
        for pr in c.geometry_primitives:
            idx = list(pr.vertices)
            if len(idx) == 3:
                tris.append(V[idx]); mats.append(pr.material)
            elif len(idx) == 4:
                for t in box_tris(V[idx]):
                    tris.append(np.array(t)); mats.append(pr.material)
    return d, np.array(tris, dtype=float).reshape(-1, 3, 3), mats


def chunk_tree(sid, frac):
    block = (RES / 'shared/frac' / (sid + '.lua')).read_text(encoding='utf-8').split('chunks = {')[1].split('\n    },')[0]
    parts = []
    for line in block.strip().splitlines():
        m = re.search(r"vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)", line)
        pivot = np.array([float(m.group(i)) for i in (1, 2, 3)])
        for name in re.findall(r'`(.*?)`', line):
            try:
                a = try_load_asset(str(frac / (name + '.ydr')))
            except Exception as e:     # one unreadable piece must not hide the rest: reported, then skipped
                print('  cannot read %s: %s' % (name, e), flush=True)
                continue
            parts.append(surface([a]) + pivot)
    mesh = np.concatenate(parts)
    return BVHTree.FromPolygons(mesh.reshape(-1, 3).tolist(), np.arange(mesh.size // 3).reshape(-1, 3).tolist(), all_triangles=True)


def structure_frame(sid):
    """Origin, rotation (w x y z), box (lo, hi) and hidden models [(name, world pos)] of a structure (shared/structures.lua)."""
    txt = (RES / 'shared/structures.lua').read_text(encoding='utf-8')
    block = re.search(r'\n    %s = \{(.*?)\n    \},' % re.escape(sid), txt, re.S).group(1)
    o = [float(v) for v in re.search(r'origin = vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)', block).groups()]
    q = [float(v) for v in re.search(r'q = \{ ([-\d.]+), ([-\d.]+), ([-\d.]+), ([-\d.]+) \}', block).groups()]
    b = re.search(r'box = \{ vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\), vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\) \}', block).groups()
    parts = block.split('parts = {')[1].split('\n        },')[0] if 'parts = {' in block else ''
    hidden = [(n.lower(), np.array([float(x), float(y), float(z)])) for n, x, y, z in
              re.findall(r'model = `([^`]+)`, (?:emissive = true, )?pos = vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)', parts)]
    return np.array(o), (q[3], q[0], q[1], q[2]), np.array([float(v) for v in b[:3]]), np.array([float(v) for v in b[3:]]), hidden


def own_tree(sid, cache, ents):
    """The structure's own models (its parts: the ones it breaks and the ones it only hides), in its local space."""
    o, q, lo, hi, hidden = structure_frame(sid)
    R = np.array(Quaternion(q).to_matrix())
    parts, missing = [], []
    for name, p in hidden:
        e = S.find_entity(ents, name, tuple(p))
        y = cache.drawable(e['name']) if e else None
        if not y or np.linalg.norm(np.array(e['pos']) - p) > 1.0:
            missing.append(name)
            continue
        parts.append((S.render_tris(y, S.entity_matrix(e)) - o) @ R)
    print('  own models of %s: %d read, missing %s' % (sid, len(parts), missing), flush=True)
    mesh = np.concatenate(parts) if parts else np.zeros((1, 3, 3))
    return BVHTree.FromPolygons(mesh.reshape(-1, 3).tolist(), np.arange(mesh.size // 3).reshape(-1, 3).tolist(), all_triangles=True)


def clip(poly, axis, value, keep_below):
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ina = a[axis] <= value if keep_below else a[axis] >= value
        inb = b[axis] <= value if keep_below else b[axis] >= value
        if ina:
            out.append(a)
        if ina != inb:
            u = (value - a[axis]) / (b[axis] - a[axis])
            out.append(a + (b - a) * u)
    return out


def main(frac, scans, out, cache_root, write):
    out.mkdir(parents=True, exist_ok=True)
    spec = json.loads((Path(__file__).resolve().parent / 'structures.json').read_text(encoding='utf-8'))
    cache = S.Cache(str(cache_root), spec.get('sources'), spec.get('game_dlc'))
    ents = S.load_entities(cache)
    built = {}
    for scan in sorted(scans.glob('*.txt')):
        sid = scan.stem
        cells = sorted({(float(l.split()[2]), float(l.split()[3])) for l in scan.read_text().splitlines() if l.startswith('hole ')})
        if not cells:
            continue
        proxy, P, M = proxy_triangles(sid)
        tree = chunk_tree(sid, frac)
        own = own_tree(sid, cache, ents)
        lo, hi = P[:, :, :2].min(1), P[:, :, :2].max(1)
        kept, kmats, kcells = [], [], 0
        for cx, cy in cells:
            x0, x1, y0, y1 = cx - 0.5 - PAD, cx + 0.5 + PAD, cy - 0.5 - PAD, cy + 0.5 + PAD
            hit = np.nonzero((hi[:, 0] >= x0) & (lo[:, 0] <= x1) & (hi[:, 1] >= y0) & (lo[:, 1] <= y1))[0]
            pieces = []
            for i in hit:
                poly = list(P[i])
                for axis, v, below in ((0, x0, False), (0, x1, True), (1, y0, False), (1, y1, True)):
                    poly = clip(poly, axis, v, below)
                    if len(poly) < 3:
                        break
                if len(poly) < 3:
                    continue
                tris = [np.array([poly[0], poly[j], poly[j + 1]]) for j in range(1, len(poly) - 1)]
                for t in tris:
                    n = np.cross(t[1] - t[0], t[2] - t[0])
                    a = np.linalg.norm(n)
                    if a < 1e-6:
                        continue
                    probes = [*t, *((t + np.roll(t, -1, axis=0)) * .5), t.mean(axis=0)]
                    free = sum(tree.find_nearest(tuple(p), NEAR)[0] is None for p in probes)
                    mine = sum(own.find_nearest(tuple(p), NEAR)[0] is not None for p in probes)
                    if free >= 5 and mine <= 2:
                        pieces.append((t, M[i], n[2] / a))
            if sid in TOP:
                cap = float(re.search(r'base = ([-\d.]+)', (RES / 'shared/structures.lua').read_text(encoding='utf-8')
                                      .split('\n    %s = {' % sid)[1]).group(1)) - structure_frame(sid)[0][2] + TOP[sid]
                pieces = [x for x in pieces if x[0][:, 2].max() <= cap]
            walk = [t[:, 2].min() for t, _, nz in pieces if nz > 0.3]
            if not walk:
                continue
            floor = min(walk)
            got = [(t, m) for t, m, _ in pieces if t[:, 2].min() <= floor + LAYER]
            if got:
                kcells += 1
                for t, m in got:
                    kept.append(t); kmats.append(m)
        if not kept:
            print('%s: %d empty cells, nothing of the proxy to keep there' % (sid, len(cells)), flush=True)
            continue
        K = np.array(kept)
        area = float(0.5 * np.linalg.norm(np.cross(K[:, 1] - K[:, 0], K[:, 2] - K[:, 0]), axis=1).sum())
        print('%s: %d empty cells, ground kept in %d: %d triangles, %.0f m2, z %.1f..%.1f' % (
            sid, len(cells), kcells, len(K), area, K[:, :, 2].min(), K[:, :, 2].max()), flush=True)
        np.save(out / ('%s_rest.npy' % sid), K)
        if write:
            assert len(K) < 32768, sid
            name = 'abg_st_%s_rest' % sid
            proxy.name = name
            proxy.bounds = make_bounds(K, kmats, np.zeros(3), kmats[0])
            save_asset(proxy, TARGET, out, name)
            built[sid] = (name, K)
    if write and built:
        y = try_load_asset(str(RES / 'stream' / 'abg_c4_structs.ytyp'))
        by = {str(a.name): a for a in y.archetypes}
        archs = []
        for sid, (name, K) in built.items():
            a = by['abg_st_%s' % sid]
            lo3, hi3 = K.reshape(-1, 3).min(0), K.reshape(-1, 3).max(0)
            b = type(a)(name, a.type, a.flags, a.lod_dist, a.special_attribute, a.hd_texture_dist, a.texture_dictionary,
                        a.clip_dictionary, a.drawable_dictionary, name, type(a.bb_min)(tuple(lo3)), type(a.bb_max)(tuple(hi3)),
                        type(a.bs_center)(tuple((lo3 + hi3) / 2)), float(np.linalg.norm(hi3 - lo3) / 2), name, a.asset_type, [])
            archs.append(b)
        y.name = 'abg_c4_rest'
        y.archetypes = archs
        save_asset(y, TARGET, out, 'abg_c4_rest')
        print('ytyp abg_c4_rest: %d archetypes' % len(archs))
    print('REST GROUND DONE', len(built))


if __name__ == '__main__':
    a = sys.argv[sys.argv.index('--') + 1:]
    main(Path(a[0]), Path(a[1]), Path(a[2]), Path(a[3]), len(a) > 4 and a[4] == 'write')
