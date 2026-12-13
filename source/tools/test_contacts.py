"""Blender test of exported YDR contacts, independent of the bake.
Use a 65 mm tolerance after export and reverse-face separation. Sample corners, edge midpoints and centroids against all visible submodels.
"""
import sys
import re
from pathlib import Path
import numpy as np
from mathutils.bvhtree import BVHTree
sys.path.insert(0,str(Path(__file__).resolve().parent))
from finish_chunks import RES, surface, try_load_asset


def audit(line):
    models = re.findall(r'`(.*?)`',line)
    assets = [try_load_asset(str(RES/'stream/frac'/(model+'.ydr'))) for model in models]
    if not assets[0].bounds:
        return 0,0,0
    mesh = surface(assets)
    tree = BVHTree.FromPolygons(mesh.reshape(-1,3).tolist(),
                                np.arange(mesh.size//3).reshape(-1,3).tolist(),all_triangles=True)
    child, = assets[0].bounds.children
    v = np.array([tuple(x.co) for x in child.geometry_vertices])
    assert np.allclose(child.composite_transform,np.eye(4))
    t = v[[list(p.vertices) for p in child.geometry_primitives]]
    assert t.shape[1:]==(3,3)
    pts = np.concatenate((v,t.mean(1),((t+np.roll(t,1,axis=1))*.5).reshape(-1,3)))
    bad = sum(tree.find_nearest(point,.065)[0] is None for point in pts.tolist())
    if bad: print('unsupported',models[0],bad,flush=True)
    return 1,len(pts),bad


if __name__=='__main__':
    total = np.zeros(3,dtype=int)
    for file in sorted((RES/'shared/frac').glob('*.lua')):
        if file.stem.endswith('_bake'): continue
        lines = file.read_text().split('chunks = {')[1].split('\n    },')[0].strip().splitlines()
        counts = np.sum([audit(line) for line in lines],axis=0)
        print(file.stem,*counts,flush=True)
        total += counts
    print('bodies samples unsupported',*total,flush=True)
    assert total[0]>0 and total[2]==0

