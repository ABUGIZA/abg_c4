"""Measure clearance below disconnected final poses against visible
triangles and the streamed map sectors. Run in Blender, before repacking.
Arguments: scratch directory, destination JSON and map cache.
"""
from pathlib import Path
import sys
import json
import struct
import zlib
import re
import numpy as np
from mathutils import Quaternion
from mathutils.bvhtree import BVHTree

sys.path.insert(0,str(Path(__file__).resolve().parent))
from structbuild import RES, try_load_asset, S
from fracbuild import box_tris
from finish_chunks import surface
from slodcut import read_structures


def extract(folder):
    folder.mkdir(exist_ok=True,parents=True)
    for sid,s in read_structures().items():
        text = (RES/'shared/frac'/(sid+'.lua')).read_text()
        lines = text.split('chunks = {')[1].split('\n    },')[0].strip().splitlines()
        data = {}
        for i,line in enumerate(lines,1):
            names = re.findall(r'`(.*?)`',line)
            data['p'+str(i)] = np.fromstring(line.split('vec3(')[1].split(')')[0],sep=',')
            data['v'+str(i)] = surface([try_load_asset(str(RES/'stream/frac'/(n+'.ydr'))) for n in names])
        np.savez(folder/(sid+'.npz'),origin=s['origin'],R=np.array(Quaternion(s['q']).to_matrix()),
                 base=s['base'],lo=s['lo'],hi=s['hi'],count=len(lines),**data)



def pose(file):
    data = file.read_bytes()
    _,_,imp,n = struct.unpack_from('<4sfHH',data)
    off = 12+imp*16
    poses = {}
    for _ in range(n):
        ci,k = struct.unpack_from('<HH',data,off)
        off += 4+k*32
        _,x,y,z,a,b,c,d = struct.unpack_from('<8f',data,off-32)
        poses[ci] = (np.array([x,y,z]),np.array(Quaternion((d,a,b,c)).to_matrix()))
    return poses


def bvh(t):
    return BVHTree.FromPolygons(t.reshape(-1,3).tolist(),np.arange(t.size//3).reshape(-1,3).tolist(),all_triangles=True)


def surrounding(cache,sites):
    mapped={f.name:f for f in (RES/'stream/struct').glob('*.ybn')}
    for file in cache.glob('*/*.ybn'):
        if file.name in mapped: continue
        # Read only the RSC7 GEN8 world AABB before decoding nearby sectors.
        with file.open('rb') as stream:
            header=zlib.decompressobj(-15).decompress(stream.read(8192)[16:],128)
        high=np.frombuffer(header,dtype='<f4',count=3,offset=32)
        low=np.frombuffer(header,dtype='<f4',count=3,offset=48)
        for o,R,lo,hi in sites.values():
            extent=np.abs(R)@np.maximum(abs(lo),abs(hi))+30
            if (low<o+extent).all() and (high>o-extent).all():
                mapped[file.name]=file
                break
    return sorted(mapped.values())


def terrain(sites,cache):
    out = {sid:[] for sid in sites}
    for file in surrounding(cache,sites):
        obj = try_load_asset(str(file))
        for sid,(origin,R,lo,hi) in sites.items():
            r = np.maximum(abs(lo),abs(hi))
            if np.any(abs((np.array(obj.bb_min)+np.array(obj.bb_max))*.5-origin) >
                      (np.array(obj.bb_max)-np.array(obj.bb_min))*.5+np.abs(R)@r+35): continue
            for c in getattr(obj,'children',None) or []:
                if not hasattr(c,'geometry_vertices') or not c.geometry_vertices: continue
                v = (S.child_world(c)-origin)@R
                if np.any(v.min(0)>hi+30) or np.any(v.max(0)<lo-30): continue
                for pr in c.geometry_primitives:
                    p = v[list(pr.vertices)]
                    if np.any(p.min(0)>hi+25) or np.any(p.max(0)<lo-30): continue
                    if len(p)==3: out[sid].append(p)
                    elif len(p)==4: out[sid].extend(box_tris(p))
    return out


def clearance(piece,other,limit):
    # Rays in both directions catch small ledges under large flat faces.
    tree = bvh(other)
    moving = bvh(piece)
    if moving.overlap(tree): return 0
    gap = limit
    for triangles,target,direction in [(piece,tree,-1),(other,moving,1)]:
        samples = np.concatenate([triangles.reshape(-1,3),triangles.mean(1),
                                   ((triangles+np.roll(triangles,1,axis=1))*.5).reshape(-1,3)])
        for pt in np.unique(samples,axis=0).tolist():
            _,_,_,d = target.ray_cast(pt,(0,0,direction),gap)
            if d is not None:
                gap = min(gap,d)
                if gap < .04: return 0
    if gap>=limit: return None
    # Catch earlier edge contact missed by the finite sampling above.
    lower,upper = 0,gap
    for _ in range(12):
        z=(lower+upper)*.5
        if bvh(piece-[0,0,z]).overlap(tree): upper=z
        else: lower=z
    return lower


def main(folder,dest,cache):
    extract(folder)
    sites={}
    for file in sorted(folder.glob('*.npz')):
        with np.load(file) as d: sites[file.stem]=tuple(d[k] for k in ['origin','R','lo','hi'])
    ground=terrain(sites,cache)
    results={}
    for sid,(origin,R,lo,hi) in sites.items():
        data=dict(np.load(folder/(sid+'.npz')))
        chunks={i:data['v'+str(i)].astype(float) for i in range(1,int(data['count'])+1)}
        base=data['base']-origin[2]
        world=np.asarray(ground[sid]).reshape(-1,3,3)
        low,high=world.min(1),world.max(1)
        for f in sorted((RES/'client/motion').glob(sid+'_*.bin')):
            poses=pose(f)
            parts={i:(t@poses[i][1].T+poses[i][0] if i in poses else t+data['p'+str(i)]) for i,t in chunks.items()}
            boxes={i:(t.min((0,1)),t.max((0,1))) for i,t in parts.items()}
            falls={}
            for i in sorted(poses,key=lambda j:boxes[j][0][2]):
                a,b=boxes[i]
                if a[2]<base+.05: continue
                top=b+.02
                bottom=a-[.02,.02,a[2]-base+20]
                neighbors=[j for j,(u,v) in boxes.items() if j!=i and (u<=top).all() and (v>=bottom).all()]
                piece=parts[i]
                # Reject already touching neighbors before building a larger tree.
                tree=bvh(piece)
                if any(tree.overlap(bvh(parts[j])) for j in neighbors if boxes[j][1][2]>=a[2]): continue
                terrain_mask=np.all((low<=top)&(high>=bottom),axis=1)
                other=np.concatenate([world[terrain_mask]]+[parts[j] for j in neighbors])
                if not len(other): continue
                gap=clearance(piece,other,a[2]-base+20)
                if gap is None:
                    print('NO HIT',sid,f.stem,i,flush=True)
                elif gap>.08:
                    falls[i]=round(gap,4)
                    piece[:,:,2]-=falls[i]
                    boxes[i]=(piece.min((0,1)),piece.max((0,1)))
            results[f.stem]=falls
            print(f.stem,len(falls),max(falls.values(),default=0),flush=True)
        dest.write_text(json.dumps(results,indent=2))


if __name__=='__main__':
    main(*map(Path,sys.argv[-3:]))
