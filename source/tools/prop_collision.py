"""Extract static contacts of map props into movable collision objects.
Blender -- <original struct dir> <map cache> <port cache> <output dir>.
"""
import sys
import re
from pathlib import Path
import numpy as np
from mathutils import Matrix
sys.path.insert(0,str(Path(__file__).resolve().parent))
from deck_collision import restore_boxes
from structbuild import (S, RES, TARGET, TXD, Vector, Archetype, ArchetypeType,
                         ArchetypeAssetType, AssetMapTypes, AssetBoundComposite,
                         tiny_drawable, local_child, trimmed_child, save_asset, try_load_asset)

FILES = {
    'tower_sandy': ['cs4_05_0'],
    'tower_mirror': ['hw1_rd_10','hei_hw1_rd_10'],
    'tower_port': ['po1_04_2'],
    # online the heist pack's copies replace the port's base files (update.rpf: hei_po1_03_5, hi@hei_po1_03_5);
    # with only the base files trimmed the tank's whole collision stayed standing after it fell (seen 13 Dec 2026)
    'tank_port': ['po1_03_5','hi@po1_03_5','hei_po1_03_5','hi@hei_po1_03_5'],
    'pylon_cypress': ['id1_rd_0','hi@id1_rd_0'],
}


def select(sid,points):
    z = points[:,2]
    if sid=='pylon_cypress':
        # On the slope the four lattice feet extend below the nominal pivot.
        if z.min() < -1:
            corners = np.abs(np.abs(points[:,:2]+[4.44,4.47])-[4.44,4.47])
            return np.all(corners<.65) and z.max()>1.0 and z.min()>-5.0
        return np.all(np.abs(points[:,:2]+[4.44,4.47])<=[8.3,5.15]) and z.max()>1
    if z.mean()<0.22 or z.min() < -1.0: return False
    if sid=='tank_port':
        return np.all(np.abs(points[:,:2])<=[1.75,1.85]) and z.max()<9.1
    return np.all(np.abs(points[:,:2])<=2.32) and z.max()<12


def main(original,world,port,out):
    out.mkdir(exist_ok=True,parents=True)
    text = (RES/'shared/targets.lua').read_text(encoding='utf8')
    archetypes = []
    for sid,keys in FILES.items():
        match = re.search(r"id = '"+sid+r"'.*?coords = vec3\(([^)]+)\), heading = ([-.\d]+)",text,re.S)
        pos = np.fromstring(match[1],sep=',')
        inv = Matrix.Rotation(-np.radians(float(match[2])),4,'Z')
        inv.translation = -(inv.to_3x3() @ S.MV(pos))
        pieces,minimum,maximum = [],[],[]
        for key in keys:
            file = key+'.ybn'
            src = original/file
            if not src.exists():
                src = next((port if sid.endswith('_port') else world).glob('*/'+file))
            asset = try_load_asset(str(src))
            total = 0
            for ci,c in enumerate(asset.children):
                if not hasattr(c,'geometry_vertices'): continue
                v = (S.child_world(c)-pos)@np.array(inv)[:3,:3].T
                take = [i for i,pr in enumerate(c.geometry_primitives) if select(sid,v[list(pr.vertices)])]
                if not take: continue
                total += len(take)
                if 'hei_' not in key:          # the same shapes again: the contact object takes them once
                    g,lo,hi = local_child(c,take,inv)
                    pieces.append(g)
                    minimum.append(lo)
                    maximum.append(hi)
                asset.children[ci] = trimmed_child(c,set(take))
            print(sid,key,total,flush=True)
            assert total>0
            asset.children = [c for c in asset.children if c is not None]
            restore_boxes(asset)
            save_asset(asset,TARGET,out,key)
            assert len(try_load_asset(str(out/file)).children)==len(asset.children)
        name = 'abg_st_'+sid
        d = tiny_drawable(name)
        bounds = AssetBoundComposite()
        bounds.children = pieces
        lo,hi = np.min(minimum,0),np.max(maximum,0)
        mid = (lo+hi)/2
        bounds.bb_min,bounds.bb_max,bounds.centroid = Vector(tuple(lo)),Vector(tuple(hi)),Vector(tuple(mid))
        d.bounds = bounds
        restore_boxes(bounds)
        save_asset(d,TARGET,out,name)
        assert len(try_load_asset(str(out/(name+'.ydr'))).bounds.children)==len(pieces)
        archetypes.append(Archetype(name,ArchetypeType.BASE,0,500.,0,500.,TXD,'','',name,
            bounds.bb_min,bounds.bb_max,bounds.centroid,float(np.linalg.norm(hi-lo)/2),name,ArchetypeAssetType.DRAWABLE,[]))
    save_asset(AssetMapTypes(name='abg_c4_contact',archetypes=archetypes),TARGET,out,'abg_c4_contact')


if __name__=='__main__':
    main(*map(Path,sys.argv[-4:]))
