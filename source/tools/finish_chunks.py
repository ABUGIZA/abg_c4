"""Finish exported fracture meshes. Run in Blender after fracbuild and fracbake.
Pass an untouched stream/frac directory and a separate output directory.
Preserves names, local pivots, texture dictionaries and all baked indices.
"""
import re
import sys
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree
from szio.gta5 import save_asset, try_load_asset

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fracbuild import RES, TARGET, REBAR_TX, bar_rows, make_bounds


def clean(d):
    # A reverse winding is an intentional inside surface. Keep one per side.
    seen = set()
    removed = bars = 0
    for models in d.models.values():
        for m in models:
            for g in m.geometries:
                vb = g.vertex_buffer
                if REBAR_TX in (d.shader_group.embedded_textures or {}) and g.shader_index == len(d.shader_group.shaders) - 1:
                    # Four rings, five sides plus UV seam, one tip. Rebuild from
                    # the original paths using parallel transport and outward faces.
                    assert len(vb) % 25 == 0
                    rings = vb['Position'].reshape(-1, 25, 3)[:, :24].reshape(-1, 4, 6, 3)[:, :, :5].astype(float)
                    paths = rings.mean(axis=2)
                    radius = np.median(np.linalg.norm(rings - paths[:, :, None], axis=3))
                    g.vertex_buffer, g.index_buffer = bar_rows(paths, radius, np.zeros(3))
                    bars += len(paths)
                    continue
                ix = g.index_buffer.reshape(-1, 3)
                p = vb['Position'][ix].copy()
                p[p == 0] = 0   # canonicalise -0
                good = np.linalg.norm(np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0]), axis=1) > 1e-6
                keys = p.view('V12').reshape(-1, 3)
                for i, (a, b, c) in enumerate(keys):
                    a, b, c = a.tobytes(), b.tobytes(), c.tobytes()
                    key = (g.shader_index, min(a+b+c, b+c+a, c+a+b))
                    if key in seen:
                        good[i] = False
                    seen.add(key)
                if not good.all():
                    removed += int((~good).sum())
                    used, inv = np.unique(ix[good].ravel(), return_inverse=True)
                    g.vertex_buffer = vb[used].copy()
                    g.index_buffer = inv.ravel().astype(ix.dtype)
            m.geometries = [g for g in m.geometries if len(g.index_buffer)]
            assert m.geometries
    return removed, bars


def surface(drawables):
    return np.concatenate([g.vertex_buffer['Position'][g.index_buffer].reshape(-1, 3, 3)
                           for d in drawables for ms in d.models.values() for m in ms for g in m.geometries])


def fit(d, mesh):
    """Restrict mobile collision to actual surfaces. Split long triangles at
    mixed boundaries so their supported portion survives. Fixed approaches
    and shared terrain keep their original map coverage."""
    tree = BVHTree.FromPolygons(mesh.reshape(-1, 3).tolist(), np.arange(mesh.size//3).reshape(-1, 3).tolist(), all_triangles=True)
    tris, mats = [], []
    changed = False

    def supported(p):
        return tree.find_nearest(tuple(p), 0.24)[0] is not None

    def visit(t, mat, depth=0):
        nonlocal changed
        edge = np.roll(t, -1, axis=0) - t
        lengths = np.sum(edge*edge, axis=1)
        probes = [supported(x) for x in (*t, *(t+edge*.5), t.mean(axis=0))]
        if all(probes):
            tris.append(t)
            mats.append(mat)
            return
        changed = True
        i = int(lengths.argmax())
        if depth >= 12 or lengths[i] < 0.12 or (not any(probes) and lengths[i] < 2.25):
            return
        a, b, c = t[i], t[(i+1)%3], t[(i+2)%3]
        half = (a+b)*.5
        visit(np.array([a,half,c]), mat, depth+1)
        visit(np.array([half,b,c]), mat, depth+1)

    child, = d.bounds.children
    vertices = np.array([tuple(v.co) for v in child.geometry_vertices])
    assert np.allclose(child.composite_transform, np.eye(4))
    for pr in child.geometry_primitives:
        visit(vertices[list(pr.vertices)], pr.material)
    if changed:
        if not tris:
            # Use the largest visible face as the contact patch for thin fragments.
            a, b, c = mesh.transpose(1, 0, 2)
            areas = np.linalg.norm(np.cross(b-a, c-a), axis=1)
            tris.append(mesh[int(areas.argmax())])
            mats.append(child.geometry_primitives[0].material)
        d.bounds = make_bounds(tris, mats, np.zeros(3), child.material)
        assert d.bounds is not None and len(tris) < 32768
    return int(changed)


def main(src, dest):
    assert src.resolve() != dest.resolve()
    dest.mkdir(exist_ok=True, parents=True)
    for path in sorted((RES/'client/frac').glob('*.lua')):
        moved = {int(i) for i in re.findall(r'^        \[(\d+)\] =', path.read_text(), re.M)}
        block = (RES/'shared/frac'/path.name).read_text().split('chunks = {')[1].split('\n    },')[0]
        count = np.zeros(5, int)
        for i, line in enumerate(block.strip().splitlines(), 1):
            names = re.findall(r'`(.*?)`', line)
            assets = [try_load_asset(str(src/(n+'.ydr'))) for n in names]
            mesh = surface(assets)
            changed = i in moved and assets[0].bounds is not None and fit(assets[0], mesh)
            count[0] += changed
            for j,(d,n) in enumerate(zip(assets, names)):
                removed,bars = clean(d)
                count[1:3] += [removed,bars]
                count[3] += 1
                if removed or bars or (j == 0 and changed):
                    save_asset(d, TARGET, dest, n)
                    count[4] += 1
        print(path.stem, 'fitted,duplicates+degenerate,bars,checked,written', *count, flush=True)


if __name__ == '__main__':
    main(*map(Path, sys.argv[sys.argv.index('--')+1:]))
