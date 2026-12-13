"""Postprocess the current exported chunks into a separate output folder.
Give generated reverse faces a physical offset, leaving the original UVs,
exterior, indices and pivots intact. Refit only contacts outside tolerance.
"""
import sys
import re
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from finish_chunks import RES, TARGET, try_load_asset, save_asset, surface, fit


def inset(g, change):
    vb = g.vertex_buffer
    if 'Normal' not in vb.dtype.names: return 0
    ix = g.index_buffer.reshape(-1,3)
    points = vb['Position'][ix].copy()
    points[points==0]=0.
    seen = {}
    back = []
    for i,(a,b,c) in enumerate(points.view('V12').reshape(-1,3).tolist()):
        opposite = min(a+c+b,b+a+c,c+b+a)
        if opposite in seen:
            back.append(i)
        seen[min(a+b+c,b+c+a,c+a+b)] = i
    if not back or not change: return len(back)
    # First occurrence is the source face. fracbuild appends flipped
    # rows after it. Split vertices shared with a front-facing triangle.
    selected = np.zeros(len(ix),bool)
    selected[back] = True
    sources,inv = np.unique(ix[selected],return_inverse=True)
    rows = vb[sources].copy()
    normals = rows['Normal'][:,:3]
    if np.any(np.linalg.norm(normals,axis=1)<.8): return 0
    rows['Position'] += .006*normals
    front,remap = np.unique(ix[~selected],return_inverse=True)
    assert len(front)+len(rows)<65536
    out = ix.copy()
    out[selected] = inv.reshape(-1,3)+len(front)
    out[~selected] = remap.reshape(-1,3)
    g.vertex_buffer = np.concatenate((vb[front],rows))
    g.index_buffer = out.ravel()
    return len(back)


def process(dest):
    dest.mkdir(exist_ok=True,parents=True)
    for file in sorted((RES/'shared/frac').glob('*.lua')):
        if file.stem.endswith('_bake'): continue
        lines=file.read_text().split('chunks = {')[1].split('\n    },')[0].strip().splitlines()
        counters=np.zeros(5,dtype=int)
        for line in lines:
            names=re.findall(r'`(.*?)`',line)
            assets=[try_load_asset(str(RES/'stream/frac'/(name+'.ydr'))) for name in names]
            refit=assets[0].bounds is not None and fit(assets[0],surface(assets),.055)
            counters[1]+=int(refit)
            for j,(name,d) in enumerate(zip(names,assets)):
                n=sum(inset(g,True) for ms in d.models.values() for m in ms for g in m.geometries)
                counters[0]+=n
                counters[2]+=1
                if n or (j==0 and refit):
                    save_asset(d,TARGET,dest,name)
                    check=try_load_asset(str(dest/(name+'.ydr')))
                    assert check is not None and bool(check.bounds)==bool(d.bounds)
                    for ms in check.models.values():
                        for m in ms:
                            for g in m.geometries:
                                assert g.index_buffer.max()<len(g.vertex_buffer)
                                assert np.isfinite(g.vertex_buffer['Position']).all()
                                counters[4]+=inset(g,False)
                    counters[3]+=1
        print(file.stem,*counters,flush=True)


if __name__=='__main__':
    process(Path(sys.argv[-1]))
