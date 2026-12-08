"""Review pictures of a fractured structure: every chunk in its own colour, whole and pulled apart.

    blender -b --python fracview.py -- <structure id> [explode factor] [out.png]

Reads shared/frac/<id>.lua and stream/frac/*.ydr; writes source/review/frac_<id>.png (Workbench render)."""
import math
import re
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from szio.gta5 import try_load_asset

RES = Path(__file__).resolve().parents[2]


def chunks_of(sid):
    txt = (RES / "shared" / "frac" / ("%s.lua" % sid)).read_text()
    out = []
    for m in re.finditer(r"\{ `(\w+)`, vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\), (\d+), (\d+), ([\d.]+) \}", txt):
        out.append((m.group(1), np.array([float(m.group(2)), float(m.group(3)), float(m.group(4))]), int(m.group(6))))
    return out


def mesh_from_ydr(path, name, collision=False):
    d = try_load_asset(str(path))
    verts, faces = [], []
    if collision:
        if d.bounds:
            for k in d.bounds.children:
                V = [tuple(v.co) for v in k.geometry_vertices]
                o = len(verts)
                verts += V
                faces += [tuple(o + i for i in pr.vertices) for pr in k.geometry_primitives if len(pr.vertices) == 3]
    else:
        for m in d.models[min(d.models.keys(), key=int)]:
            for g in m.geometries:
                o = len(verts)
                verts += [tuple(p) for p in np.asarray(g.vertex_buffer["Position"])]
                I = np.asarray(g.index_buffer).reshape(-1, 3)
                faces += [tuple(int(o + i) for i in t) for t in I]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate()
    return me


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    sid = argv[0]
    explode = float(argv[1]) if len(argv) > 1 else 0.35
    mode = argv[3] if len(argv) > 3 else "render"
    out = argv[2] if len(argv) > 2 and argv[2] != "-" else str(RES / "source" / "review" / ("frac_%s.png" % sid))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    ch = chunks_of(sid)
    cen = np.mean([c for _, c, _ in ch], 0)
    rng = np.random.default_rng(3)
    objs = []
    for name, c, flags in ch:
        for row, ex in ((0, 0.0), (1, explode)):
            me = mesh_from_ydr(RES / "stream" / "frac" / (name + ".ydr"), name, collision=(mode == "collision"))
            o = bpy.data.objects.new(name, me)
            sc.collection.objects.link(o)
            off = (c - cen) * ex
            o.location = Vector(tuple(c + off + np.array([0.0, 0.0, 0.0])))
            col = (0.35, 0.35, 0.38, 1) if flags & 1 else tuple(list(rng.uniform(0.25, 1.0, 3)) + [1.0])
            o.color = col
            o["row"] = row
            objs.append(o)
    # two scenes side by side: whole (row 0) and exploded (row 1) - shift the exploded copy
    span = max(np.ptp(np.array([c for _, c, _ in ch]), 0)) + 20.0
    for o in objs:
        if o["row"] == 1:
            o.location.x += span * 1.3
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.color_type = "OBJECT"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.render.resolution_x, sc.render.resolution_y = 1800, 800
    cam = bpy.data.cameras.new("cam")
    cam.type = "ORTHO"
    cam.ortho_scale = span * 2.6
    co = bpy.data.objects.new("cam", cam)
    sc.collection.objects.link(co)
    sc.camera = co
    mid = Vector((cen[0] + span * 0.65, cen[1], cen[2]))
    d = Vector((1.0, -1.4, 0.9)).normalized() * 300
    co.location = mid + d
    co.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)
    print("WROTE", out)


main()
