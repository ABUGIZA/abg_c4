"""Separate coincident cut faces across pieces, preserving both faces when
the pieces separate. Run after finish_chunks.py, with a fresh output folder."""
import re
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from structbuild import RES, TARGET, try_load_asset, save_asset


def process(folder, dest, lines):
    seen = {}
    changed = 0
    for line in lines:
        pos = np.fromstring(line.split('vec3(')[1].split(')')[0],sep=',')
        for name in re.findall(r'`(.*?)`',line):
            d = try_load_asset(str(folder/(name+'.ydr')))
            dirty = False
            for models in d.models.values():
                for model in models:
                    for g in model.geometries:
                        vb = g.vertex_buffer
                        idx = g.index_buffer.reshape(-1,3).copy()
                        triangles = vb['Position'][idx]+pos
                        a,b,c = triangles.transpose(1,0,2)
                        normals = np.cross(b-a,c-a)
                        lengths = np.linalg.norm(normals,axis=1)
                        keys = np.rint(triangles*1000).astype('i4').view('V12').reshape(-1,3)
                        patches = []
                        for i,(a,b,c) in enumerate(keys.tolist()):
                            if lengths[i] < .002: continue
                            key = min(a+b+c,b+c+a,c+a+b)
                            if seen.setdefault(key,name)==name: continue
                            changed += 1
                            if dest is None: continue
                            # Use the direction toward this piece's pivot for
                            # both windings. Do not displace adjacent faces.
                            n = normals[i]/lengths[i]
                            if n@(triangles[i].mean(0)-pos)>0: n=-n
                            face = vb[idx[i]].copy()
                            face['Position'] += .004*n
                            start = len(vb)+3*len(patches)
                            assert start+2 <= np.iinfo(idx.dtype).max
                            idx[i] = [start,start+1,start+2]
                            patches.append(face)
                        if patches:
                            g.vertex_buffer = np.concatenate([vb,*patches])
                            g.index_buffer = idx.ravel()
                            dirty = True
            if dirty:
                save_asset(d,TARGET,dest,name)
                check = try_load_asset(str(dest/(name+'.ydr')))
                for models in check.models.values():
                    for model in models:
                        for g in model.geometries:
                            assert g.index_buffer.max()<len(g.vertex_buffer)
                            assert np.isfinite(g.vertex_buffer['Position']).all()
    return changed


if __name__=='__main__':
    out = Path(sys.argv[-1])
    out.mkdir(exist_ok=True,parents=True)
    for file in sorted((RES/'shared/frac').glob('*.lua')):
        if file.stem.endswith('_bake'): continue
        lines = file.read_text().split('chunks = {')[1].split('\n    },')[0].strip().splitlines()
        n = process(RES/'stream/frac',out,lines)
        print(file.stem,n,flush=True)
