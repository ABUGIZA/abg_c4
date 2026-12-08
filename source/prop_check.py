"""Clearance check of the abg_prop game prop: does any thin part (cable, ribbon, strap, tab, seam) pass through another part?

    blender -b --python prop_check.py -- [out dir for clay renders]

For every vertex of a thin part it finds the nearest surface point of every other closed part and reports how deep
the vertex sits inside it. Intended contacts (a cable inside its own socket, the two halves of a split cable) are skipped.
"""
import os
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prop_model  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
prop_model.build()
prop_model.to_meshes()
S = bpy.context.scene
objs = [o for o in S.objects if o.type == "MESH" and "group" in o.keys()]
OPEN = ("display_screen", "board", "label_", "stitches")
THIN = ("cable_", "ribbon", "strap_", "seam_")
tris = 0
trees, verts = {}, {}
for o in objs:
    me = o.data
    me.calc_loop_triangles()
    tris += len(me.loop_triangles)
    vs = [v.co.copy() for v in me.vertices]
    verts[o.name] = vs
    if not o.name.startswith(OPEN) and o.name not in ("board",):
        trees[o.name] = BVHTree.FromPolygons(vs, [tuple(t.vertices) for t in me.loop_triangles], all_triangles=True)


def base(n):
    return n.replace("_m", "")


def allowed(a, b):
    """Intended contact pairs."""
    for k in ("red", "white", "yellow", "blue", "green_a", "green_b", "plug"):
        if a.startswith(f"cable_{k}") and (b.startswith(f"socket_{k}_") or b.startswith(f"cable_{k}")):
            return True
    if a.startswith("ribbon") and b.startswith("ribbon"):
        return True
    if a.startswith("cable_plug") and b.startswith("plug"):
        return True
    if a.startswith("seam_") and (b.startswith("body_block") or b.startswith("seam_")):
        return True                                    # the seam is part of the cloth
    if a.startswith("strap_") and b.startswith("clamp"):
        return False
    return False


def state_conflict(a, b):
    """Split cables never coexist with their own intact version; ignore split-vs-split of the same cable."""
    ga, gb = bpy.data.objects[a]["group"], bpy.data.objects[b]["group"]
    return ga.endswith("_split") and gb.endswith("_intact") and ga[:-6] == gb[:-7]


bad = []
for a in objs:
    if not a.name.startswith(THIN):
        continue
    for bn, tree in trees.items():
        if bn == a.name or allowed(a.name, bn) or state_conflict(a.name, bn) or state_conflict(bn, a.name):
            continue
        worst, where = 0.0, None
        for p in verts[a.name]:
            loc, nrm, idx, dist = tree.find_nearest(p, 0.02)
            if loc is None:
                continue
            d = (p - loc).dot(nrm)
            if d < -worst and dist > 1e-6:
                # confirm the point really is inside: a ray along the normal must leave through a back face
                hit = tree.ray_cast(p, nrm)
                if hit[0] is not None and hit[1].dot(nrm) > 0:
                    worst, where = -d, p
        if worst > 0.00025:
            bad.append((worst, a.name, bn, tuple(round(c, 4) for c in where)))
bad.sort(reverse=True)
print("CHECK objects %d triangles %d thin-part pairs with penetration > 0.25 mm: %d" % (len(objs), tris, len(bad)))
for w, a, b, at in bad[:40]:
    print("  CLIP %.2f mm  %s  into  %s  at %s" % (w * 1000, a, b, at))

if argv:
    out = argv[0]
    clay = bpy.data.materials.new("clay")
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(clay)
        for p in o.data.polygons:
            p.use_smooth = True
        if o["group"].endswith("_split") or o["group"].endswith("_on") or o["group"] in ("seg_h", "seg_v", "colon"):
            o.hide_render = True
    S.render.engine = "BLENDER_WORKBENCH"
    S.display.shading.light = "MATCAP"
    S.display.shading.show_cavity = True
    S.display.shading.cavity_type = "BOTH"
    S.render.resolution_x, S.render.resolution_y = 1400, 1100
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    S.collection.objects.link(cam)
    S.camera = cam
    cam.data.lens = 70
    cam.data.clip_start = 0.01
    for name, pos, tgt in (("clay_threequarter", (0.62, -0.75, 0.80), (0, 0, 0.06)), ("clay_top", (0.0, -0.02, 1.25), (0, 0, 0.06)),
                           ("clay_back", (-0.55, 0.95, 0.42), (0, 0, 0.06)), ("clay_under", (0.4, -0.5, -0.7), (0, 0, 0.05))):
        cam.location = pos
        cam.rotation_euler = (Vector(tgt) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
        S.render.filepath = f"{out}/{name}.png"
        bpy.ops.render.render(write_still=True)
print("CHECK_DONE")
