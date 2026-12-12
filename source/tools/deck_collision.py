"""Move residual structural contacts to the standing proxy after structbuild.
Blender -- <original struct directory> <country_03 cache> <output root>."""
import sys
from pathlib import Path
import json
import numpy as np
from mathutils import Quaternion
sys.path.insert(0, str(Path(__file__).resolve().parent))
from slodcut import read_structures
from structbuild import copy_key, S, RES, TARGET, Vector, local_child, trimmed_child, save_asset, try_load_asset

# Coordinates along and across each span, then height above its model origin.
# These are deck contacts, not the underlying ground or independent approaches.
DECK = {
    'house_sandy': (0,0,0,('cs4_06_1','lr_cs4_06_1','hei_cs4_06_1')),
    'ls_house_canal': (0,0,0,('vb_05_1',)),
    'bridge_river': (4.2, 7.5, 12, ('cs4_03_17','cs3_railway_0','cs4_railway_0')),
    'bridge_approach': (4.3, 2.7, 6, ('cs4_03_17','cs4_railway_0','cs4_03_4','cs4_railway_2')),
    'ls_bridge_rail': (6.5, -1.5, 2, ('id2_rail_0','id2_rail_2','id1_34_0')),
    'ls_bridge_river': (27, 6, 12, ('id1_26_0','id2_00_1','id1_rd_12')),
    'bridge_cnc': (4.6, .25, 2.5, ('cs4_12_1','cs4_roads_4')),
}


def restore_boxes(asset):
    # Decoding a quantized box and exporting it again can turn the
    # three perpendicular axes into a skewed frame. Restore its axes.
    from structbuild import BoundVertex
    for child in asset.children:
        if not hasattr(child,'geometry_primitives'): continue
        for pr in list(child.geometry_primitives):
            if pr.primitive_type != S.BoundPrimitiveType.BOX: continue
            vertices = child.geometry_vertices
            points = np.array([tuple(vertices[i].co) for i in pr.vertices])
            center = points.mean(0)
            axes = (points[0]+points[1:])/2-center
            sizes = np.linalg.norm(axes,axis=1)
            assert min(sizes)>0
            u,_,vh = np.linalg.svd(axes*sizes[:,None])
            a,b,c = (u@vh)*sizes[:,None]
            corrected = center+np.array([a+b+c,a-b-c,b-a-c,c-a-b])
            if np.max(abs(corrected-points))>.02:
                # A skewed primitive cannot be exported as a rectangular box.
                from fracbuild import box_tris, BoundPrimitive
                child.geometry_primitives.remove(pr)
                for tri in box_tris(points):
                    start = len(vertices)
                    vertices.extend(BoundVertex(Vector(tuple(x)),vertices[pr.vertices[0]].color) for x in tri)
                    child.geometry_primitives.append(BoundPrimitive.new_triangle(start,start+1,start+2,pr.material))
                continue
            start = len(vertices)
            vertices.extend(BoundVertex(Vector(tuple(x)),vertices[i].color) for x,i in zip(corrected,pr.vertices))
            pr.vertices = list(range(start,start+4))


def main(src, west, out):
    dest = out/'stream/struct'
    dest.mkdir(exist_ok=True,parents=True)
    specs = json.loads((RES/'source/tools/structures.json').read_text())
    sites = read_structures()
    files = {p.name:p for p in Path(west).glob('*/*cs3_railway_0.ybn')}
    files.update({p.name:p for p in src.glob('*.ybn')})
    proxies = {}
    for name,f in files.items():
        applicable = [sid for sid,(_,_,_,keys) in DECK.items() if f.stem.split('@')[-1] in keys]
        if not applicable: continue
        asset = try_load_asset(str(f))
        total = 0
        for ci,child in enumerate(asset.children):
            if not hasattr(child,'geometry_vertices'): continue
            world = S.child_world(child)
            if not len(world): continue
            removed = set()
            keep_faces = []
            for sid in applicable:
                width,low,high,_ = DECK[sid]
                site = sites[sid]
                spec = next(x['frac'] for x in specs['structures'] if x['id']==sid)
                axis = np.array([*spec.get('axis',[1.,0.]),0.])
                axis /= np.linalg.norm(axis)
                inv = Quaternion(site['q']).to_matrix().transposed().to_4x4()
                inv.translation = -(inv.to_3x3() @ S.MV(site['origin']))
                local = (world-site['origin']) @ np.array(inv)[:3,:3].T
                frame = np.column_stack((local @ axis, local @ [-axis[1],axis[0],0],local[:,2]))
                take = []
                for i,pr in enumerate(child.geometry_primitives):
                    if i in removed: continue
                    if sid in ('house_sandy','ls_house_canal'):
                        # Footprint in the building frame. Keep pavement,
                        # ground slabs and adjoining buildings in the map.
                        wall = local[list(pr.vertices)]
                        base = site['base']-site['origin'][2]
                        if wall[:,2].max()<base+1.15 or wall[:,2].min()<base-.55: continue
                        if np.all(wall>=site['lo']-.1) and np.all(wall<=site['hi']+.1):
                            if sid=='ls_house_canal' and (wall[:,0].max()>-2 or wall[:,0].min()<-6): continue
                            take.append(i)
                        continue
                    verts = frame[list(pr.vertices)]
                    x,y,z = verts.mean(0)
                    left,right = spec['bake']['zones'][0][0],spec['bake']['zones'][-1][1]
                    top = verts[:,2].max()
                    if abs(y)>width: continue
                    rail_beam = sid=='ls_bridge_rail' and name.endswith('id1_34_0.ybn') and top>-2.35 and top<0 and np.ptp(verts[:,0])>10
                    pier = sid=='ls_bridge_river' and name=='id1_26_0.ybn' and top>8 and -76<x<-60 and 10<y<23
                    if not (rail_beam or pier or low<=z<=high): continue
                    if not left<=x<=right:
                        if not (rail_beam or name=='id2_rail_0.ybn'): continue
                        if verts[:,0].min()>=right or verts[:,0].max()<=left: continue
                    if sid=='bridge_cnc' and not np.all(verts[:,2]>.18): continue
                    if pr.primitive_type==S.BoundPrimitiveType.BOX:
                        print('box',sid,name,verts.min(0),verts.max(0),flush=True)
                    # Leave the contact surface beyond the two abutments
                    # in the static sector, even for a single long box.
                    if verts[:,0].min()<left or verts[:,0].max()>right:
                        from fracbuild import box_tris
                        faces = box_tris(verts) if len(verts)==4 else [verts] if len(verts)==3 else []
                        for face in faces:
                            for edge,side in ((left,-1),(right,1)):
                                poly=[]
                                for a,b in zip(face,np.roll(face,-1,axis=0)):
                                    aa,bb = side*(a[0]-edge),side*(b[0]-edge)
                                    if aa>=0: poly.append(a)
                                    if aa*bb<0: poly.append(a+(b-a)*(aa/(aa-bb)))
                                for j in range(1,len(poly)-1):
                                    tri = np.array([poly[0],poly[j],poly[j+1]])
                                    world_tri = tri@np.array([axis,[-axis[1],axis[0],0],[0,0,1]])@np.array(inv)[:3,:3]+site['origin']
                                    m = np.array(child.composite_transform)
                                    points = (world_tri-m[:3,3])@m[:3,:3]
                                    keep_faces.append((points,pr))
                    take.append(i)
                if not take: continue
                if copy_key(name) != name and copy_key(name) in files:
                    removed.update(take)
                    continue
                if sid not in proxies:
                    proxies[sid] = try_load_asset(str(src/('abg_st_'+sid+'.ydr')))
                g,lo,hi = local_child(child,take,inv)
                bounds = proxies[sid].bounds
                bounds.children.append(g)
                bounds.bb_min = Vector(tuple(np.minimum(bounds.bb_min,lo)))
                bounds.bb_max = Vector(tuple(np.maximum(bounds.bb_max,hi)))
                bounds.centroid = Vector(tuple((np.array(bounds.bb_min)+np.array(bounds.bb_max))/2))
                removed.update(take)
                print('move',name,ci,sid,len(take),flush=True)
            if removed:
                from fracbuild import BoundPrimitive
                from structbuild import BoundVertex
                for points,pr in keep_faces:
                    start = len(child.geometry_vertices)
                    color = child.geometry_vertices[pr.vertices[0]].color
                    child.geometry_vertices.extend(BoundVertex(Vector(tuple(x)),color) for x in points)
                    child.geometry_primitives.append(BoundPrimitive.new_triangle(start,start+1,start+2,pr.material))
                asset.children[ci] = trimmed_child(child,removed)
                total += len(removed)
        if total:
            asset.children = [c for c in asset.children if c is not None]
            restore_boxes(asset)
            save_asset(asset,TARGET,dest,f.stem)
            check = try_load_asset(str(dest/name))
            assert len(check.children)==len(asset.children)
    for sid,d in proxies.items():
        key = 'abg_st_'+sid
        restore_boxes(d.bounds)
        save_asset(d,TARGET,dest,key)
        assert len(try_load_asset(str(dest/(key+'.ydr'))).bounds.children)==len(d.bounds.children)


if __name__=='__main__':
    main(*map(Path,sys.argv[-3:]))
