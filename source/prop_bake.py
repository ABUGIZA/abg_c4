"""Unwrap the whole abg_prop game prop into one atlas and bake its three game maps with Cycles.

unwrap(scene)          one UV layer "bake" for every part, packed together (same texel density everywhere)
bake(scene, size)      -> dict(d=..., n=..., s=...) of uint8 arrays (top row first), ready for texlib.dds
    d  colour with dirt and edge wear          n  tangent-space normal (green flipped for the game's v-down UVs)
    s  specular map: R intensity, G gloss, B fresnel
Parts are baked in the state they are seen in: first everything in its starting state, then the split cables
(with the intact ones hidden), then the lit parts.
"""
import math

import bpy
import numpy as np

SWATCH = "uv_swatch"


def parts(scene):
    return [o for o in scene.objects if o.type == "MESH" and "group" in o.keys()]


def unwrap(scene):
    objs = parts(scene)
    # the tiny stitches share one texel patch instead of thousands of islands
    bpy.ops.mesh.primitive_plane_add(size=0.012, location=(0, 0, -0.25), rotation=(math.pi, 0, 0))
    sw = bpy.context.object
    sw.name = SWATCH
    sw["shade"], sw["group"], sw["smooth"], sw["helper"] = "thread", "none", 30.0, 1
    import prop_shade
    sw.data.materials.append(prop_shade.make("thread"))
    todo = [o for o in objs if o.name != "stitches"] + [sw]
    for o in objs + [sw]:
        lay = o.data.uv_layers.get("bake") or o.data.uv_layers.new(name="bake")
        o.data.uv_layers.active = lay
        lay.active_render = True
    bpy.ops.object.select_all(action="DESELECT")
    for o in todo:
        o.select_set(True)
    bpy.context.view_layer.objects.active = todo[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.0025, area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    # stitches -> centre of the swatch island
    uv = np.zeros(len(sw.data.loops) * 2)
    sw.data.uv_layers["bake"].data.foreach_get("uv", uv)
    c = uv.reshape(-1, 2).mean(0)
    st = bpy.data.objects.get("stitches")
    if st:
        n = len(st.data.loops)
        st.data.uv_layers["bake"].data.foreach_set("uv", np.tile(c, n))
    # report texel density spread (uv area / surface area per part)
    dens = []
    for o in todo:
        me = o.data
        a3 = sum(p.area for p in me.polygons)
        u = np.zeros(len(me.loops) * 2)
        me.uv_layers["bake"].data.foreach_get("uv", u)
        u = u.reshape(-1, 2)
        a2 = 0.0
        for p in me.polygons:
            pts = u[p.loop_start:p.loop_start + p.loop_total]
            x, y = pts[:, 0], pts[:, 1]
            a2 += 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        if a3 > 1e-7:
            dens.append(math.sqrt(a2 / a3))
    dens = np.array(dens)
    return float(np.median(dens)), float(np.percentile(dens, 5)), float(np.percentile(dens, 95))


def _set_output(mode):
    for m in bpy.data.materials:
        nt = m.node_tree
        if not nt or "OUT" not in nt.nodes:
            continue
        src = {"col": "E_COL", "spec": "E_SPEC", "bsdf": "BSDF"}[mode]
        for l in list(nt.nodes["OUT"].inputs["Surface"].links):
            nt.links.remove(l)
        nt.links.new(nt.nodes[src].outputs[0], nt.nodes["OUT"].inputs["Surface"])


def _target(img):
    for m in bpy.data.materials:
        nt = m.node_tree
        if nt and "BAKE" in nt.nodes:
            n = nt.nodes["BAKE"]
            n.image = img
            for x in nt.nodes:
                x.select = False
            n.select = True
            nt.nodes.active = n


def bake(scene, size=2048, samples=24):
    S = scene
    S.render.engine = "CYCLES"
    S.cycles.samples = samples
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev in ("OPTIX", "CUDA"):
            prefs.compute_device_type = dev
            prefs.get_devices()
            if any(d.type == dev for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == dev
                S.cycles.device = "GPU"
                break
    except Exception:
        pass
    S.render.bake.margin = 8
    S.render.bake.use_clear = False
    S.render.bake.target = "IMAGE_TEXTURES"
    S.render.bake.use_selected_to_active = False
    imgs = {}
    for key, cs, fill in (("d", "sRGB", (0.1, 0.1, 0.1, 1)), ("s", "Non-Color", (0.2, 0.2, 0.5, 1)), ("n", "Non-Color", (0.5, 0.5, 1.0, 1))):
        im = bpy.data.images.new("abg_prop_" + key, size, size, alpha=False)
        im.colorspace_settings.name = cs
        im.generated_color = fill
        imgs[key] = im
    objs = [o for o in parts(S) if o.name != "stitches"]

    def is_split(o):
        return o["group"].endswith("_split")

    def is_lit(o):
        return o["group"].endswith("_on")

    def is_digit(o):
        return o["group"] in ("seg_h", "seg_v", "colon")

    rounds = [
        ("base", [o for o in objs if not is_split(o) and not is_lit(o) and not is_digit(o)], lambda o: is_split(o) or is_lit(o) or is_digit(o)),
        ("split", [o for o in objs if is_split(o)], lambda o: o["group"].endswith("_intact") or is_lit(o) or is_digit(o)),
        ("lit", [o for o in objs if is_lit(o) or is_digit(o)], lambda o: False),
    ]
    for rname, sel, hidden in rounds:
        for o in parts(S):
            o.hide_render = bool(hidden(o)) or o in sel
        # bake one joined copy of the round's parts (one object bakes far faster than two hundred)
        bpy.ops.object.select_all(action="DESELECT")
        copies = []
        for o in sel:
            c = o.copy()
            c.data = o.data.copy()
            for k in list(c.keys()):
                del c[k]
            S.collection.objects.link(c)
            c.hide_render = False
            c.select_set(True)
            copies.append(c)
        bpy.context.view_layer.objects.active = copies[0]
        bpy.ops.object.join()
        joined = bpy.context.view_layer.objects.active
        joined.data.uv_layers.active = joined.data.uv_layers["bake"]
        for mode, key, btype in (("col", "d", "EMIT"), ("spec", "s", "EMIT"), ("bsdf", "n", "NORMAL")):
            if rname == "lit" and key == "n":
                continue
            _set_output(mode)
            _target(imgs[key])
            if btype == "NORMAL":
                bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT")
            else:
                bpy.ops.object.bake(type="EMIT")
            print("BAKE", rname, key, flush=True)
        me = joined.data
        bpy.data.objects.remove(joined)
        bpy.data.meshes.remove(me)
    _set_output("bsdf")
    for o in parts(S):
        o.hide_render = False
    out = {}
    for key, im in imgs.items():
        a = np.zeros(size * size * 4, np.float32)
        im.pixels.foreach_get(a)
        a = a.reshape(size, size, 4)[::-1, :, :3]            # top row first
        if key == "n":
            a = a.copy()
            a[..., 1] = 1.0 - a[..., 1]                        # the game's UVs run downwards
        out[key] = np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return out
