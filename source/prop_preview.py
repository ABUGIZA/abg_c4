"""Review renders of the abg_prop game prop (Blender Cycles, procedural materials; not a game export).

    blender -b --python prop_preview.py -- <out dir> <source image cache> [name filter]

Renders overall views and close-ups of every cable end, the strap overlap, the display and the buttons.
"""
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prop_mats as D  # noqa: E402
import prop_model  # noqa: E402
import prop_shade  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
OUT, CACHE = argv[0], argv[1]
ONLY = argv[2] if len(argv) > 2 else ""
L = prop_model.build()
prop_model.to_meshes()
S = bpy.context.scene
prop_shade.apply(S, CACHE)

SEG = {"0": "abcdef", "5": "afgcd"}
extra = []
for (x, y, z), ch in zip(L["digits"], "0500"):
    for s in SEG[ch]:
        hv, bx, by = D.BARS[s]
        c = bpy.data.objects["seg_" + hv].copy()
        c.location = (x + bx, y + by, z)
        S.collection.objects.link(c)
        extra.append(c)
for nm in ("colon_0", "colon_1"):
    c = bpy.data.objects[nm].copy()
    c.location = Vector(L["colon"])
    S.collection.objects.link(c)
    extra.append(c)


def state(lit=False, split=False):
    for o in S.objects:
        g = o.get("group")
        if g is None:
            continue
        hide = False
        if g in ("seg_h", "seg_v", "colon"):
            hide = (o not in extra) or not lit
        elif g.endswith("_on"):
            hide = not lit
        elif g.endswith("_split"):
            hide = not split
        elif g.endswith("_intact"):
            hide = split
        o.hide_render = hide


w = bpy.data.worlds.new("w")
S.world = w
w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.052, 0.058, 1)
w.node_tree.nodes["Background"].inputs[1].default_value = 1.0
for nm, loc, e, size in (("key", (0.7, -0.6, 1.0), 26, 0.9), ("fill", (-0.9, 0.2, 0.6), 6, 1.2), ("rim", (0.0, 1.0, 0.5), 12, 0.8)):
    ld = bpy.data.lights.new(nm, "AREA")
    ld.energy, ld.size = e, size
    lo = bpy.data.objects.new(nm, ld)
    lo.location = loc
    S.collection.objects.link(lo)
    lo.rotation_euler = (Vector((0, 0, 0.05)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 0, -0.0005))
floor = bpy.context.object
fm = bpy.data.materials.new("floor")
fm.use_nodes = True
fm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.09, 0.09, 0.095, 1)
fm.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.7
floor.data.materials.append(fm)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
S.collection.objects.link(cam)
S.camera = cam
cam.data.clip_start = 0.01
S.render.engine = "CYCLES"
S.cycles.samples = 40
S.cycles.use_denoising = True
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for dev in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = dev
            prefs.get_devices()
            if any(d.type == dev for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == dev
                S.cycles.device = "GPU"
                print("PREVIEW device", dev)
                break
        except Exception:
            pass
except Exception as e:
    print("PREVIEW cpu", e)
S.render.resolution_x, S.render.resolution_y = 1280, 960
try:
    S.view_settings.view_transform = "AgX"
except Exception:
    S.view_settings.view_transform = "Filmic"


def shot(name, pos, tgt, lens=70, lit=False, split=False):
    if ONLY and ONLY not in name:
        return
    state(lit, split)
    cam.data.lens = lens
    cam.location = pos
    cam.rotation_euler = (Vector(tgt) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
    S.render.filepath = f"{OUT}/{name}.png"
    bpy.ops.render.render(write_still=True)


BT = D.BT
shot("01_threequarter", (0.62, -0.75, 0.80), (0, 0, 0.06))
shot("02_top", (0.0, -0.02, 1.25), (0, 0, 0.06))
shot("03_back_lit", (-0.50, 0.90, 0.45), (0, 0.05, 0.07), lit=True)
shot("04_display_lit", (0.10, 0.02, 0.42), (0.0, 0.15, BT + 0.03), lens=85, lit=True)
shot("05_buttons", (0.22, -0.16, 0.34), (0.06, -0.04, BT + 0.02), lens=85)
shot("06_cables_right_edge", (0.34, -0.12, 0.26), (0.11, -0.03, BT), lens=90)
shot("07_cables_clamp_right", (0.38, -0.30, 0.22), (0.17, -0.10, 0.08), lens=100)
shot("08_cables_left", (-0.38, -0.28, 0.24), (-0.14, -0.09, 0.09), lens=90)
shot("09_strip_sockets", (0.16, 0.48, 0.30), (0.02, 0.20, BT + 0.03), lens=100)
shot("10_strap_overlap", (0.26, -0.40, 0.26), (0.08, -0.17, BT), lens=100)
shot("11_switch", (-0.42, 0.40, 0.28), (-0.17, 0.19, 0.10), lens=100)
shot("12_split", (0.62, -0.75, 0.80), (0, 0, 0.06), split=True)
shot("13_side_low", (0.75, -0.15, 0.12), (0, -0.02, 0.06), lens=80)
print("PREVIEW_OK")

# inventory icon (ox_inventory image): transparent background, square. Run with the name filter "icon".
if ONLY == "icon":
    floor.hide_render = True
    S.render.film_transparent = True
    S.render.resolution_x = S.render.resolution_y = 512
    S.cycles.samples = 64
    shot("icon", (0.55, -0.62, 0.62), (0.0, 0.0, 0.07), lens=62, lit=True)
