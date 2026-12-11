"""Build the map structures of abg_c4 (buildings, bridges) from the game's own map files.

    blender -b --python structbuild.py -- <structures.json> <cache dir>

For every structure in structures.json:
  * its collision polygons are cut out of the area's static collision (.ybn, normal and hi@) - the edited files are
    written to stream/struct/ under their original names, so they replace the game's files on this server;
  * the cut polygons become a collision object abg_st_<id>.ydr (stream/struct/), placed by the scripts where the
    structure stands while it is intact and moved with it when it collapses;
  * shared/structures.lua gets the data the scripts need (map entities to hide and copy, LOD entities, box, base).
A top-down and a side picture of each structure is written to source/review/struct_<id>.png (to place supports)."""
import glob
import json
import re
import math
import os
import pickle
import sys
from pathlib import Path

import numpy as np
from mathutils import Matrix, Quaternion, Vector as MV
from szio.gta5 import (Archetype, ArchetypeAssetType, ArchetypeType, AssetBoundComposite, AssetBoundGeometry, AssetDrawable,
                       AssetFormat, AssetMapTypes, AssetTarget, AssetVersion, BoundVertex, Geometry, LodLevel, Model,
                       RenderBucket, ShaderGroup, ShaderInst, ShaderParameter, save_asset, try_load_asset)
from szio.gta5.drawables import VertexDataType
from szio.types import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import structlib as S  # noqa: E402

RES = Path(__file__).resolve().parents[2]
TARGET = [AssetTarget(AssetFormat.NATIVE, AssetVersion.GEN8)]
YTYP = "abg_c4_structs"
TXD = "abg_prop_tx"
DT_STD = np.dtype([("Position", "<f4", (3,)), ("Normal", "<f4", (3,)), ("Colour0", "u1", (4,)), ("TexCoord0", "<f4", (2,))])


def bound_files_index(cache):
    pk = os.path.join(cache.root, "ybn_boxes.pkl")
    if os.path.exists(pk):
        return pickle.load(open(pk, "rb"))
    out = {}
    import glob
    for p in sorted(glob.glob(os.path.join(cache.root, "*", "*.ybn"))):
        a = try_load_asset(p)
        if a is not None:
            out[p] = (np.array(tuple(a.bb_min)), np.array(tuple(a.bb_max)))
    pickle.dump(out, open(pk, "wb"))
    return out


DLC_PREFIXES = ("hei_", "lr_", "bkr_", "ex_", "imp_", "gr_", "ba_", "sm_", "xm_", "h4_", "tr_", "sf_")


def copy_key(path):
    """hi@hei_hw1_rd_9.ybn -> hi@hw1_rd_9.ybn: the base name of an online map pack's renamed copy."""
    n = os.path.basename(path).lower()
    pre, rest = (n.split("@", 1)[0] + "@", n.split("@", 1)[1]) if "@" in n else ("", n)
    for p in DLC_PREFIXES:
        if rest.startswith(p):
            return pre + rest[len(p):]
    return n


def files_near(index, lo, hi, pad=2.0):
    return [p for p, (bl, bh) in index.items() if np.all(bl - pad <= hi) and np.all(bh + pad >= lo)]


def v4(*a):
    a = list(a) + [0.0] * (4 - len(a))
    return Vector(tuple(float(x) for x in a))


def tiny_drawable(name):
    """The collision object needs some drawable: one zero-area triangle (draws nothing)."""
    vb = np.zeros(3, DT_STD)
    vb["Position"] = [[0, 0, 0], [0.001, 0, 0], [0, 0.001, 0]]
    vb["Normal"] = [[0, 0, 1]] * 3
    vb["Colour0"] = 255
    sh = ShaderInst("default", "default.sps", RenderBucket.OPAQUE, [
        ShaderParameter("diffusesampler", "abg_body_d"), ShaderParameter("matmaterialcolorscale", v4(1, 0, 0, 1)),
        ShaderParameter("hardalphablend", v4(1)), ShaderParameter("usetessellation", v4(0)), ShaderParameter("wetnessmultiplier", v4(1)),
        ShaderParameter("globalanimuv1", v4(0, 1, 0)), ShaderParameter("globalanimuv0", v4(1, 0, 0))])
    d = AssetDrawable()
    d.name = name
    d.shader_group = ShaderGroup([sh], {})
    d.models = {LodLevel.HIGH: [Model(0, [Geometry(VertexDataType.DEFAULT, vb, np.array([0, 1, 2], np.uint32), np.zeros(0, np.uint32), 0)], 255, False, 0, 0)]}
    d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
    return d


EMPTY = "abg_empty"


def empty_model():
    """An empty building model (draws nothing, no collision), saved as stream/abg_empty.ydr; returns its archetype.
    While a structure is down the client swaps its far models (LOD) for it: CreateModelHide does not reach LOD
    entities, and swapping them for a prop (a physics object) crashed the game."""
    save_asset(tiny_drawable(EMPTY), TARGET, RES / "stream", EMPTY)
    return Archetype(EMPTY, ArchetypeType.BASE, 0, 1000.0, 0, 1000.0, TXD, "", "", "", Vector((-0.01, -0.01, -0.01)),
                     Vector((0.01, 0.01, 0.01)), Vector((0.0, 0.0, 0.0)), 0.02, EMPTY, ArchetypeAssetType.DRAWABLE, [])


def local_child(child, keep, Minv):
    """Geometry of the primitives `keep` of a static child, moved into the structure's local space."""
    g = S.split_geometry(child, keep)
    V = S.child_world(child)
    used = sorted({v for i in keep for v in child.geometry_primitives[i].vertices})
    L = (np.c_[V[used], np.ones(len(used))] @ np.array(Minv).T)[:, :3]
    g.geometry_vertices = [BoundVertex(Vector(tuple(p)), bv.color) for p, bv in zip(L, g.geometry_vertices)]
    g.composite_transform = Matrix.Identity(4)
    lo, hi = L.min(0), L.max(0)
    g.bb_min, g.bb_max = Vector(tuple(lo)), Vector(tuple(hi))
    g.geometry_center = Vector(tuple((lo + hi) / 2))
    g.centroid = Vector(tuple((lo + hi) / 2))
    return g, lo, hi


def trimmed_child(child, cut):
    keep = [i for i in range(len(child.geometry_primitives)) if i not in cut]
    if not keep:
        return None
    g = S.split_geometry(child, keep)
    V = np.array([tuple(v.co) for v in g.geometry_vertices])
    g.bb_min, g.bb_max = Vector(tuple(V.min(0))), Vector(tuple(V.max(0)))
    return g


def picture(T_local, path, title):
    """Top view (x right, y up) and side view (x right, z up) of the structure, 1 px = 0.1 m, grid every 5 m."""
    import bpy
    P = T_local.reshape(-1, 3)
    lo, hi = P.min(0) - 1, P.max(0) + 1
    s = 0.1
    W = int((hi[0] - lo[0]) / s) + 1
    H1 = int((hi[1] - lo[1]) / s) + 1
    H2 = int((hi[2] - lo[2]) / s) + 1
    img = np.ones((H1 + H2 + 4, W, 3), np.float32) * 0.12
    for t in T_local:
        for (a, b) in ((0, 1), (1, 2), (2, 0)):
            p, q = t[a], t[b]
            n = int(max(abs(q[0] - p[0]), abs(q[1] - p[1]), abs(q[2] - p[2])) / s) + 2
            for f in np.linspace(0, 1, n):
                x = p + (q - p) * f
                i = int((x[0] - lo[0]) / s)
                j1 = int((x[1] - lo[1]) / s)
                j2 = int((x[2] - lo[2]) / s)
                img[j1, i] = np.minimum(1.0, img[j1, i] + 0.25 * np.array([0.9, 0.85, 0.6]))
                img[H1 + 4 + j2, i] = np.minimum(1.0, img[H1 + 4 + j2, i] + 0.25 * np.array([0.6, 0.85, 0.9]))
    for gx in np.arange(math.ceil(lo[0] / 5) * 5, hi[0], 5):
        img[:, int((gx - lo[0]) / s)] += 0.12 if gx else 0.5
    for gy in np.arange(math.ceil(lo[1] / 5) * 5, hi[1], 5):
        img[int((gy - lo[1]) / s), :] += 0.12 if gy else 0.5
    im = bpy.data.images.new(title, W, img.shape[0], alpha=False)
    px = np.concatenate([np.clip(img, 0, 1), np.ones(img.shape[:2] + (1,), np.float32)], 2)
    im.pixels.foreach_set(px.reshape(-1))
    im.filepath_raw = path
    im.file_format = "PNG"
    im.save()
    return lo, hi


def attached_entities(ents, cache, parts, Minv, T, base_z, st):
    """Map entities that belong to the structure and must fall with it: models of the same map area inside its box
    (roof parts, awnings, window glow, wall decals) and props fixed above the ground on it (dishes, vents, lights)."""
    taken = {(e["name"], e["guid"]) for e, _ in parts}
    skip = tuple(st.get("exclude", [])) + ("cablemesh", "_lod", "_slod", "glue", "gnd", "land", "weed", "grass", "rock", "retwall",
                                            "terrain", "_rd", "road", "bush", "tree", "agave", "cactus", "palm", "plant", "telegraph",
                                            "sign_road", "fnc", "fence", "barrel", "rub_", "pallet", "litter", "pylon", "skip_")
    bvh = S.bvh_of(T)
    TL = (np.c_[T.reshape(-1, 3), np.ones(T.shape[0] * 3)] @ np.array(Minv).T)[:, :3]
    llo, lhi = TL.min(0) - 0.4, TL.max(0) + 0.4
    lhi[2] += 1.2
    out = []
    for e in ents:
        if (e["name"], e["guid"]) in taken or any(k in e["name"] for k in skip) or e["lod_level"] not in (0, 5):
            continue
        p = (np.array(Minv) @ np.r_[e["pos"], 1.0])[:3]
        if not (np.all(p >= llo) and np.all(p <= lhi)):
            continue
        if not e["name"].startswith("prop_"):
            # a map model: belongs to the structure when most of it lies on the structure's surface
            ydr = cache.drawable(e["name"])
            if ydr is None:
                # fragment or dictionary model (cloth awnings...): by its position inside the footprint, above the ground
                if np.all(p[:2] >= llo[:2] + 0.6) and np.all(p[:2] <= lhi[:2] - 0.6) and e["pos"][2] > base_z + 1.0:
                    out.append((e, None))
                    taken.add((e["name"], e["guid"]))
                    print("  part +", e["name"], "(by position)")
                continue
            t = S.render_tris(ydr, S.entity_matrix(e))
            if len(t) == 0:
                continue
            V = t.reshape(-1, 3)
            V = V[np.linspace(0, len(V) - 1, min(len(V), 240)).astype(int)]
            on = np.mean([(bvh.find_nearest(MV(v))[3] or 99) < 1.5 for v in V])
            z0, z1 = t[..., 2].min(), t[..., 2].max()
            inside = bool(np.all(p[:2] >= llo[:2] + 0.6) and np.all(p[:2] <= lhi[:2] - 0.6))
            flat_on_ground = z1 - z0 < 0.6 and z0 < base_z + 0.5
            # most of it on the structure's surface, or (awnings, signs) standing inside its footprint above the ground
            if flat_on_ground or not (on >= st.get("attach_share", 0.6) or (inside and z1 > base_z + 1.5 and on >= 0.15)):
                continue
            out.append((e, ydr))
        elif e["pos"][2] > base_z + 1.2 and (bvh.find_nearest(MV(e["pos"]))[3] or 99) < 1.2:
            out.append((e, None))                            # a prop fixed on a wall or the roof
        else:
            continue
        taken.add((e["name"], e["guid"]))
        print("  part +", e["name"])
    return out


def lua_v(p):
    return "vec3(%.3f, %.3f, %.3f)" % tuple(p)


def parent_ymap(ymap):
    """The area's main .ymap that holds the LOD models of a streamed .ymap: sc1_00c_strm_0.ymap -> sc1_00c.ymap."""
    import re
    return re.sub(r"_(strm|long|critical)_\d+\.ymap$", ".ymap", ymap)


def lua_q(q):          # (w, x, y, z) -> SetEntityQuaternion order x, y, z, w
    return "{ %.6f, %.6f, %.6f, %.6f }" % (q[1], q[2], q[3], q[0])


_TIME_ARCHS = None


def is_emissive(name, cache=None):
    """Night-light models (lit windows, lit logos): their far models are left alone, a model swap on them crashes the
    game. They are time archetypes in the .ytyp files (dt1_05_logo_lighta_lod), or named "emissive"/"emm"
    (cs4_06_emm_03_lod: the Sandy house crashed the game when it fell, 7 Dec)."""
    global _TIME_ARCHS
    if _TIME_ARCHS is None and cache is not None:
        _TIME_ARCHS = set()
        for f in glob.glob(os.path.join(glob.escape(cache.root), "*", "*.ytyp")):
            try:
                a = try_load_asset(f)
            except Exception:
                continue
            for ar in getattr(a, "archetypes", None) or []:
                if "TIME" in str(getattr(ar, "type", "")):
                    _TIME_ARCHS.add(str(ar.name).lower())
    return (name in (_TIME_ARCHS or ())) or "emissive" in name or re.search(r"(^|_)emm?(_|\d|$)", name) is not None


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0]))
    # map areas to read: [archive, area folder] pairs (default: the north of the map, country_04)
    cache = S.Cache(argv[1], spec.get("sources", [["x64t.rpf", "country_04"]]), spec.get("game_dlc"))
    cache.ensure()
    ents = S.load_entities(cache)
    mats = S.material_names()
    index = bound_files_index(cache)
    # every part must be there before anything is deleted: a missing one stopped a run half way on 11 Dec and left
    # stream/struct with 16 of its 122 files (the map's own collision files of those areas gone with them)
    for st in spec["structures"]:
        for sel in st["parts"]:
            e = S.find_entity(ents, sel["name"], sel.get("near") or st.get("near"))
            if e is None or cache.drawable(e["name"]) is None:
                raise SystemExit("missing %s in %s - nothing was changed" % (sel["name"], st["id"]))
    out_dir = RES / "stream" / "struct"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in list(out_dir.glob("*.ybn")) + list(out_dir.glob("abg_st_*.ydr")):     # this tool's own output only
        old.unlink()
    review = RES / "source" / "review"
    review.mkdir(parents=True, exist_ok=True)

    cuts = {}            # ybn path -> {child index: set(primitive index)}
    archs, lua = [], []
    for st in spec["structures"]:
        sid = st["id"]
        parts, hide_only = [], []
        for sel in st["parts"]:
            e = S.find_entity(ents, sel["name"], sel.get("near") or st.get("near"))
            ydr = cache.drawable(e["name"]) if e else None
            if e is None or ydr is None:
                raise SystemExit("missing %s in %s" % (sel["name"], sid))
            # "hide_only": a model that mixes bits of the structure with ground details (decals around its foot): it is
            # hidden while the structure is down, but it does not fall with it and its surfaces cut no collision
            (hide_only if sel.get("hide_only") else parts).append((e, ydr))
        main_e = parts[0][0]
        M0 = Quaternion(main_e["q"]).to_matrix().to_4x4()      # structure axes: the main part's position and rotation
        M0.translation = MV(main_e["pos"])
        M0inv = M0.inverted()
        clip = {sel["name"] for sel in st["parts"] if sel.get("clip")}

        def tris_of(e, p):
            # "clip": a long model (a road over a bridge) belongs to the structure only where it lies on it
            T = S.render_tris(p, S.entity_matrix(e))
            return T[S.clip_mask(T, M0inv, st)] if e["name"] in clip else T
        T = np.concatenate([tris_of(e, p) for e, p in parts])
        lo, hi = T.reshape(-1, 3).min(0), T.reshape(-1, 3).max(0)
        base_z = float(st.get("base", lo[2]))
        if st.get("auto", True):
            parts += attached_entities(ents, cache, parts + hide_only, M0inv, T, base_z, st)
            T = np.concatenate([tris_of(e, p) for e, p in parts if p])
            lo, hi = T.reshape(-1, 3).min(0), T.reshape(-1, 3).max(0)
        bvh = S.bvh_of(T)
        TL = T.reshape(-1, 3) @ np.array(M0inv)[:3, :3].T + np.array(M0inv)[:3, 3]
        llo, lhi = TL.min(0), TL.max(0)                        # the visual models' box in the structure's axes
        children, plo, phi, ncut = [], [], [], 0
        seen_keys = set()
        for f in sorted(files_near(index, lo, hi), key=lambda p: (copy_key(p) != os.path.basename(p).lower(), p)):
            # an online map pack's renamed copy of a collision file (hei_hw1_rd_9 = hw1_rd_9, same polygons): cut too -
            # which of the two the game loads is not known - but its polygons go into the collision object only once
            key = copy_key(f)
            dup = key in seen_keys
            seen_keys.add(key)
            a = try_load_asset(f)
            kids = a.children if isinstance(a, AssetBoundComposite) else [a]
            for ci, k in enumerate(kids):
                if not isinstance(k, AssetBoundGeometry):
                    continue
                take = S.classify(k.geometry_primitives, S.child_world(k), bvh, base_z, mats,
                                  near=st.get("near_dist", 0.35), far=st.get("far_dist", 0.75))
                if clip:
                    take = take + S.classify_clip(k.geometry_primitives, S.child_world(k), bvh, M0inv, st, mats, set(take))
                if "take_above" in st:
                    # a lattice tower: its collision is a simplified shell some way off the thin beams, so the surface
                    # test misses most of it (the Sandy antenna kept 95 triangles up to 72 m). Everything that is not
                    # terrain inside its box, above this height over its foot, is taken.
                    # (in the structure's own axes: a turned house's world box reaches into its neighbours)
                    Vw = S.child_world(k)
                    Mi = np.array(M0inv)
                    have = set(take)
                    for i, pr in enumerate(k.geometry_primitives):
                        if i in have:
                            continue
                        c = Vw[list(pr.vertices)].mean(0)
                        # (a gravel roof counts as terrain by its material; 12 m up nothing is the ground: the FIB roof)
                        if c[2] < base_z + 12.0 and S.is_terrain(mats[pr.material.material_index]):
                            continue
                        cl = Mi[:3, :3] @ c + Mi[:3, 3]
                        if np.all(cl[:2] >= llo[:2] - 0.3) and np.all(cl[:2] <= lhi[:2] + 0.3) and base_z + st["take_above"] < c[2] <= hi[2] + 1.0:
                            take.append(i)
                gt = st.get("gap_take")
                if gt and st.get("frac", {}).get("bake", {}).get("kind") == "zones":
                    # a bridge in zones: everything that is not terrain inside a falling zone, across the deck and in
                    # its height range, goes with the bridge. Polygons a little off its surfaces stayed in the map as
                    # an invisible floor under the gap (San Andreas Ave: 16 large polygons 4 m under the deck, 11 Dec).
                    Vw = S.child_world(k)
                    Mi = np.array(M0inv)
                    ax = np.array([st["frac"]["axis"][0], st["frac"]["axis"][1], 0.0])
                    ax /= np.linalg.norm(ax)
                    wv = np.array([-ax[1], ax[0], 0.0])
                    pad = gt.get("pad", 0.5)
                    have = set(take)
                    for i, pr in enumerate(k.geometry_primitives):
                        if i in have or S.is_terrain(mats[pr.material.material_index]):
                            continue
                        cl = Mi[:3, :3] @ Vw[list(pr.vertices)].mean(0) + Mi[:3, 3]
                        sv, ww, zz = float(cl @ ax), float(cl @ wv), float(cl[2])
                        if abs(ww) <= gt["w"] and gt["z"][0] <= zz <= gt["z"][1] and any(
                                z0 + pad <= sv <= z1 - pad for z0, z1 in st["frac"]["bake"]["zones"]):
                            take.append(i)
                take = [i for i in take if i not in cuts.get(f, {}).get(ci, set())]
                if not take:
                    continue
                cuts.setdefault(f, {}).setdefault(ci, set()).update(take)
                if dup:
                    print("  cut %-32s child %d: %d / %d (copy)" % (os.path.relpath(f, cache.root), ci, len(take), len(k.geometry_primitives)))
                    continue
                g, l, h = local_child(k, take, M0inv)
                g.composite_collision_type_flags = k.composite_collision_type_flags
                g.composite_collision_include_flags = k.composite_collision_include_flags
                children.append(g); plo.append(l); phi.append(h)
                ncut += len(take)
                print("  cut %-32s child %d: %d / %d" % (os.path.relpath(f, cache.root), ci, len(take), len(k.geometry_primitives)))
        name = "abg_st_" + sid
        if not children:                       # its collision is inside its own model: hiding it is enough
            print("STRUCT %s: no map collision to cut (own collision)" % sid)
            name = None
        else:
            comp = AssetBoundComposite()
            comp.children = children
            clo, chi = np.min(plo, 0), np.max(phi, 0)
            comp.bb_min, comp.bb_max = Vector(tuple(clo)), Vector(tuple(chi))
            comp.centroid = Vector(tuple((clo + chi) / 2))
            d = tiny_drawable(name)
            d.bounds = comp
            save_asset(d, TARGET, out_dir, name)
            c = (clo + chi) / 2
            # physics dictionary = the model's own name: with it empty the game never loads the collision inside the .ydr
            # (seen 7 Dec: rays and peds went through every collision object; game props name a dictionary here too)
            archs.append(Archetype(name, ArchetypeType.BASE, 0, 500.0, 0, 500.0, TXD, "", "", name, Vector(tuple(clo)), Vector(tuple(chi)),
                                   Vector(tuple(c)), float(np.linalg.norm(chi - clo) / 2), name, ArchetypeAssetType.DRAWABLE, []))
        TL = (np.c_[T.reshape(-1, 3), np.ones(T.shape[0] * 3)] @ np.array(M0inv).T)[:, :3].reshape(-1, 3, 3)
        llo, lhi = picture(TL, str(review / ("struct_%s.png" % sid)), sid)
        llo, lhi = TL.reshape(-1, 3).min(0), TL.reshape(-1, 3).max(0)
        print("STRUCT %s: %d polygons cut, local box %s .. %s, heading %.2f" % (sid, ncut, np.round(llo, 2), np.round(lhi, 2), S.heading_of(main_e)))

        # far models (LOD) of the parts: the client swaps them for an invisible stand-in while the structure is down.
        # A hidden close model makes the game draw its LOD even up close, so every LOD of the parts has to be found:
        # by name (<model>_lod) and by the map link (parent index into the area's main .ymap; names like
        # "sc1_00c_tacoshoplod" do not follow the pattern). A LOD that also stands for other buildings is left alone.
        lods, seen = [], set()
        own = {(e["ymap"], e["index"]) for e, _ in parts + hide_only}
        for e, _ in parts + hide_only:
            pmap = parent_ymap(e["ymap"])
            for le in ents:
                key = (le["ymap"], le["index"])
                if key in seen or np.linalg.norm(np.array(le["pos"]) - np.array(e["pos"])) > 60:
                    continue
                named = le["name"] == e["name"] + "_lod"
                linked = (e["lod_level"] == 0 and e["parent"] >= 0 and le["lod_level"] == 1 and le["index"] == e["parent"]
                          and le["ymap"] == pmap)
                if not (named or linked):
                    continue
                if linked and not named:
                    kids = [k for k in ents if k["lod_level"] == 0 and k["parent"] == le["index"] and parent_ymap(k["ymap"]) == pmap]
                    if any((k["ymap"], k["index"]) not in own for k in kids):
                        print("  lod %s also stands for %s: left" % (le["name"], [k["name"] for k in kids if (k["ymap"], k["index"]) not in own][:4]))
                        continue
                seen.add(key)
                lods.append(le)
                print("  lod", le["name"], "(by name)" if named else "(by map link)")
        L = ["    %s = {" % sid,
             "        origin = %s, q = %s, heading = %.3f," % (lua_v(main_e["pos"]), lua_q(main_e["q"]), S.heading_of(main_e)),
             "        base = %.3f, box = { %s, %s }, proxy = %s," % (base_z, lua_v(llo), lua_v(lhi), ("`%s`" % name) if name else "nil"),
             "        parts = {"]
        for e, _ in parts:
            # alt: the base model of a part an online map pack renamed (hidden too: harmless where it is not)
            alt = (" alt = `%s`," % copy_key(e["name"] + ".ydr")[:-4]) if copy_key(e["name"] + ".ydr")[:-4] != e["name"] else ""
            L.append("            { model = `%s`,%s pos = %s, q = %s, r = %.1f }," % (e["name"], alt, lua_v(e["pos"]), lua_q(e["q"]),
                     float(np.linalg.norm(lhi - llo)) / 2))
        for e, _ in hide_only:
            L.append("            { model = `%s`, pos = %s, q = %s, r = %.1f, hide = true }," % (e["name"], lua_v(e["pos"]),
                     lua_q(e["q"]), float(np.linalg.norm(lhi - llo)) / 2))
        L.append("        },")
        L.append("        lods = {" + "".join(" { model = `%s`,%s pos = %s }," % (le["name"], " emissive = true," if is_emissive(le["name"], cache) else "",
                                                                             lua_v(le["pos"])) for le in lods) + " },")
        L.append("    },")
        lua.append("\n".join(L))

    # the edited static collision files (every structure's cut in one file)
    for f, by_child in cuts.items():
        a = try_load_asset(f)
        if isinstance(a, AssetBoundComposite):
            kids = [trimmed_child(k, by_child[ci]) if (ci in by_child and k is not None) else k for ci, k in enumerate(a.children)]
            a.children = [k for k in kids if k is not None]      # an empty element stops the game from loading the map
        else:
            a = trimmed_child(a, by_child[0])
        base = os.path.basename(f)[:-4]
        save_asset(a, TARGET, out_dir, base)
        b = try_load_asset(str(out_dir / (base + ".ybn")))
        n_old = sum(len(k.geometry_primitives) for k in (try_load_asset(f).children or []) if isinstance(k, AssetBoundGeometry))
        n_new = sum(len(k.geometry_primitives) for k in (b.children or []) if isinstance(k, AssetBoundGeometry))
        print("YBN %s: %d -> %d primitives" % (base, n_old, n_new))

    archs.append(empty_model())
    save_asset(AssetMapTypes(name=YTYP, archetypes=archs), TARGET, RES / "stream", YTYP)
    head = ("-- generated by source/tools/structbuild.py from the game's map files - do not edit by hand.\n"
            "-- Map structures that can collapse: their map entities (parts) and LOD entities, the collision object (proxy)\n"
            "-- that replaces their collision cut out of the map, origin/rotation (q = x, y, z, w) and box in local axes.\n")
    (RES / "shared" / "structures.lua").write_text(head + "ABG_STRUCTURES = {\n" + "\n".join(lua) + "\n}\n", encoding="utf-8")
    print("DONE", len(spec["structures"]), "structures,", len(cuts), "collision files")


if __name__ == "__main__":
    main()
