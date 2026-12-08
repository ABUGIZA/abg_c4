"""Build every game file of the abg_prop game prop.

    python prop_tex.py <cache>                                   (system Python: paints the source images)
    blender -b --python prop_build.py -- <stream dir> <cache> [review dir]

Writes into the stream dir: abg_prop*.ydr (one model per part group), abg_prop_tx.ytd (the shared baked atlas),
abg_c4_props.ytyp; and shared/prop_layout.lua. With a review dir it also saves the baked maps as PNG.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gtaexp as gx  # noqa: E402
import prop_bake  # noqa: E402
import prop_mats as D  # noqa: E402
import prop_model  # noqa: E402
import prop_shade  # noqa: E402
import texlib as T  # noqa: E402

from szio.gta5 import AssetFormat, AssetMapTypes, AssetTarget, AssetVersion, save_asset  # noqa: E402
from szio.gta5.textures import AssetTextureDictionary  # noqa: E402

TARGET = [AssetTarget(AssetFormat.NATIVE, AssetVersion.GEN8)]
YTYP = "abg_c4_props"
SIZE = 2048


def model_name(group):
    return "abg_prop" if group == "body" else "abg_prop_" + group


def game_mat(group):
    if group == "screen_on":
        return "prop_screen"
    return "prop_glow" if group.endswith("_on") else "prop"


def pieces(scene):
    out = []
    for o in scene.objects:
        if o.type != "MESH" or "group" not in o.keys() or o.get("helper"):
            continue
        me = o.data
        me.calc_loop_triangles()
        n = len(me.loop_triangles) * 3
        if not n:
            continue
        li = np.zeros(n, np.int32)
        me.loop_triangles.foreach_get("loops", li)
        vi = np.zeros(len(me.loops), np.int32)
        me.loops.foreach_get("vertex_index", vi)
        co = np.zeros(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        nr = np.zeros(len(me.loops) * 3)
        me.corner_normals.foreach_get("vector", nr)
        uv = np.zeros(len(me.loops) * 2)
        me.uv_layers["bake"].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)[li]
        uv = np.stack([uv[:, 0], 1.0 - uv[:, 1]], 1)
        out.append(dict(group=o["group"], mat=game_mat(o["group"]), P=co.reshape(-1, 3)[vi[li]], Nn=nr.reshape(-1, 3)[li], UV=uv, uvrot=0,
                        uvoff=np.zeros(3), name=o.name))
    return out


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    out_dir, cache = Path(argv[0]), argv[1]
    review = argv[2] if len(argv) > 2 else None
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    layout = prop_model.build()
    prop_model.to_meshes()
    S = bpy.context.scene
    prop_shade.apply(S, cache)
    med, lo5, hi95 = prop_bake.unwrap(S)
    print("UV texel density (uv per metre): median %.3f, 5%% %.3f, 95%% %.3f  -> %.0f px/m at %d" % (med, lo5, hi95, med * SIZE, SIZE), flush=True)
    maps = prop_bake.bake(S, SIZE)
    print("baked t=%.0f" % (time.time() - t0), flush=True)
    tex = {"abg_prop_d": (maps["d"], "dxt1"), "abg_prop_n": (maps["n"], "dxt1"), "abg_prop_s": (T.downscale(maps["s"], SIZE // 2), "dxt1")}
    for name, (img, fmt) in tex.items():
        gx.TEX[name] = (int(img.shape[1]), int(img.shape[0]), T.dds(img, fmt, True))
        if review:
            im = bpy.data.images.new(name + "_png", img.shape[1], img.shape[0], alpha=False)
            im.colorspace_settings.name = "sRGB" if name.endswith("_d") else "Non-Color"
            px = np.concatenate([img[::-1].astype(np.float32) / 255.0, np.ones(img.shape[:2] + (1,), np.float32)], 2)
            im.pixels.foreach_set(px.reshape(-1))
            im.filepath_raw = os.path.join(review, name + ".png")
            im.file_format = "PNG"
            im.save()
    ytd = AssetTextureDictionary(textures={n: gx.emb(n) for n in tex})
    save_asset(ytd, TARGET, out_dir, D.TXD)
    print("textures t=%.0f" % (time.time() - t0), flush=True)

    pcs = pieces(S)
    groups = sorted({p["group"] for p in pcs})
    unlit = ("seg_h", "seg_v", "colon")
    solid = [p for p in pcs if not p["group"].endswith("_split") and not p["group"].endswith("_on") and p["group"] not in unlit]
    bvh = gx.make_bvh(solid)
    archs, stats = [], {}
    lo_all = hi_all = None
    for old in out_dir.glob("abg_prop*.ydr"):
        old.unlink()
    for g in groups:
        gp = [p for p in pcs if p["group"] == g]
        name = model_name(g)
        lights = [l for l in prop_model.LIGHTS if l["group"] == g]
        use_bvh = None if (g in unlit or g.endswith("_on")) else bvh
        d, lo, hi, _ = gx.make_drawable(name, gp, lights, (1.0, 1.0), use_bvh)
        save_asset(d, TARGET, out_dir, name)
        archs.append(gx.arch(name, lo, hi, 120.0, D.TXD))
        stats[name] = sum(len(p["P"]) for p in gp) // 3
        if g == "body":
            lo_all, hi_all = lo, hi
    save_asset(AssetMapTypes(name=YTYP, archetypes=archs), TARGET, out_dir, YTYP)

    def v(p):
        return "vec3(%.4f, %.4f, %.4f)" % tuple(p)

    bars = ",\n".join("        %s = { model = `abg_prop_seg_%s`, x = %.4f, y = %.4f }" % (k, hv, x, y) for k, (hv, x, y) in D.BARS.items())
    lamps = ",\n".join("        { model = `abg_prop_lamp_%d_on`, colour = '%s' }" % (i, c) for i, c in enumerate(layout["lamps"]))
    cables = "".join("        %s = { intact = `abg_prop_cable_%s_intact`, split = `abg_prop_cable_%s_split`, pos = %s },\n" % (c, c, c, v(layout["cables"][c]))
                     for c in prop_model.CABLES)
    lua = f"""-- GENERATED by source/prop_build.py. Do not edit by hand.
-- Offsets are local to the prop body (x = width, y = length towards the display end, z = out of the surface).
-- Every part model shares the body's origin: attach it with a zero offset. Display bars use digit position + bar offset.
ABG_PROP = {{
    body = `abg_prop`,
    size = {v(hi_all - lo_all)},
    centre = {v((lo_all + hi_all) / 2)},
    -- lit parts: off by default, the script attaches these models to turn them on (each carries a small light)
    screen_on = `abg_prop_screen_on`,
    indicator_on = `abg_prop_indicator_on`,
    lamps = {{
{lamps}
    }},
    digits = {{ {", ".join(v(p) for p in layout["digits"])} }},
    colon = {{ model = `abg_prop_colon`, pos = {v(layout["colon"])} }},
    bars = {{
{bars}
    }},
    buttons = {{
        confirm = {{ model = `abg_prop_btn_confirm`, pos = {v(layout["buttons"]["btn_confirm"])} }},
        cancel = {{ model = `abg_prop_btn_cancel`, pos = {v(layout["buttons"]["btn_cancel"])} }},
    }},
    cables = {{
{cables}    }},
}}
"""
    shared = Path(HERE).parent / "shared"
    shared.mkdir(exist_ok=True)
    (shared / "prop_layout.lua").write_text(lua, encoding="utf-8")
    info = dict(models=stats, total_tris=sum(stats.values()), body_size=[float(x) for x in (hi_all - lo_all)], body_min=[float(x) for x in lo_all],
                texel_px_per_m=med * SIZE, lights=len(prop_model.LIGHTS))
    (Path(HERE) / "prop_build_info.json").write_text(json.dumps(info, indent=1))
    print("PROP_BUILD_OK t=%.0f" % (time.time() - t0), json.dumps(info))
    if review:
        baked_preview(S, maps, review)


def baked_preview(S, maps, review):
    """Check renders that use ONLY the baked game maps (what the game gets), not the procedural materials."""
    from mathutils import Vector
    imgs = {}
    for key in ("d", "n", "s"):
        a = maps[key][::-1].astype(np.float32) / 255.0
        if key == "n":
            a = a.copy()
            a[..., 1] = 1.0 - a[..., 1]
        im = bpy.data.images.new("chk_" + key, a.shape[1], a.shape[0], alpha=False)
        im.colorspace_settings.name = "sRGB" if key == "d" else "Non-Color"
        im.pixels.foreach_set(np.concatenate([a, np.ones(a.shape[:2] + (1,), np.float32)], 2).reshape(-1))
        imgs[key] = im

    def mat(emissive):
        m = bpy.data.materials.new("chk")
        m.use_nodes = True
        nt = m.node_tree
        b = nt.nodes["Principled BSDF"]
        uv = nt.nodes.new("ShaderNodeUVMap")
        uv.uv_map = "bake"
        t = {}
        for key in imgs:
            t[key] = nt.nodes.new("ShaderNodeTexImage")
            t[key].image = imgs[key]
            nt.links.new(uv.outputs[0], t[key].inputs["Vector"])
        nt.links.new(t["d"].outputs["Color"], b.inputs["Base Color"])
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t["s"].outputs["Color"], sep.inputs[0])
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1.0
        nt.links.new(sep.outputs[1], inv.inputs[1])
        nt.links.new(inv.outputs[0], b.inputs["Roughness"])
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.uv_map = "bake"
        nt.links.new(t["n"].outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
        if emissive:
            nt.links.new(t["d"].outputs["Color"], b.inputs["Emission Color"])
            b.inputs["Emission Strength"].default_value = 3.0
        return m

    plain, glow = mat(False), mat(True)
    for o in S.objects:
        if o.type == "MESH" and "group" in o.keys():
            g = o["group"]
            o.data.materials.clear()
            o.data.materials.append(glow if g.endswith("_on") else plain)
            o.hide_render = g.endswith("_split") or g in ("seg_h", "seg_v", "colon", "none")
    w = bpy.data.worlds.new("w")
    S.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.052, 0.058, 1)
    for nm_, loc, e, size in (("key", (0.7, -0.6, 1.0), 26, 0.9), ("fill", (-0.9, 0.2, 0.6), 6, 1.2), ("rim", (0.0, 1.0, 0.5), 12, 0.8)):
        ld = bpy.data.lights.new(nm_, "AREA")
        ld.energy, ld.size = e, size
        lo = bpy.data.objects.new(nm_, ld)
        lo.location = loc
        S.collection.objects.link(lo)
        lo.rotation_euler = (Vector((0, 0, 0.05)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    S.collection.objects.link(cam)
    S.camera = cam
    cam.data.clip_start = 0.01
    S.cycles.samples = 40
    S.cycles.use_denoising = True
    S.render.resolution_x, S.render.resolution_y = 1280, 960
    try:
        S.view_settings.view_transform = "AgX"
    except Exception:
        pass
    for name, pos, tgt, lens in (("baked_threequarter", (0.62, -0.75, 0.80), (0, 0, 0.06), 70), ("baked_back", (-0.50, 0.90, 0.45), (0, 0.05, 0.07), 70),
                                 ("baked_close", (0.34, -0.12, 0.26), (0.11, -0.03, 0.1), 90)):
        cam.data.lens = lens
        cam.location = pos
        cam.rotation_euler = (Vector(tgt) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
        S.render.filepath = f"{review}/{name}.png"
        bpy.ops.render.render(write_still=True)
    print("BAKED_PREVIEW_OK")


main()
