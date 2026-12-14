"""Far block models (SLOD) without the fallen structure.

    blender -b --python slodcut.py -- <structures.json> <cache dir>

From a few hundred metres on the game no longer draws a building's own far model (LOD) but a merged model of the
whole block (SLOD), and from further away a model of several blocks. The FIB tower is drawn by dt1_05_slod (with the
IAA tower and the plaza) and by dt1_lod_03_04_05_11 (four blocks): swapping those for nothing would take the
neighbours away too. So for every SLOD above a structure's far models this tool writes a copy without the triangles
that lie inside the structure's box (above its foot), and the client swaps the original for the copy while the
structure is down (shared/slods.lua). Map models named under "cut" in structures.json (near models that cover the
structure and its surroundings, such as the FIB plaza's trims) get a cut copy the same way.

Reads shared/structures.lua (written by structbuild.py) and the game's map files; writes stream/slod/abg_sl_*.ydr,
stream/abg_c4_slods.ytyp and shared/slods.lua."""
import copy
import glob
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
from mathutils import Quaternion
from szio.gta5 import (Archetype, ArchetypeAssetType, ArchetypeType, AssetFormat, AssetMapTypes, AssetTarget, AssetVersion,
                       save_asset, try_load_asset)
from szio.types import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import structlib as S  # noqa: E402

RES = Path(__file__).resolve().parents[2]
TARGET = [AssetTarget(AssetFormat.NATIVE, AssetVersion.GEN8)]
YTYP = "abg_c4_slods"
MARGIN = 1.0          # metres around the structure's box
FOOT = 2.0            # triangles whose middle is lower than base + FOOT stay (ground, street)
ABOVE = 30.0          # and the box reaches this far above the structure


def joaat(s):
    h = 0
    for c in s.lower().encode():
        h = (h + c) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= h >> 6
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= h >> 11
    return (h + (h << 15)) & 0xFFFFFFFF


def vec(s):
    return np.array([float(v) for v in s.split(",")])


def zone_volume(st_spec):
    """A bridge in zones: (axis, half width, lowest falling height, [(s0, s1), ...]) in its local frame."""
    fs = st_spec["frac"]
    ax = np.array([fs["axis"][0], fs["axis"][1], 0.0])
    ax /= np.linalg.norm(ax)
    half = float((st_spec.get("gap_take") or {}).get("w") or abs(fs.get("clip", {}).get("w", [-15.0, 15.0])[1])) + 2.0
    zlo = max([f["z"][1] for f in fs.get("fixed", []) if set(f) == {"z"}] or [-999.0])
    return ax, half, zlo, [tuple(z) for z in fs["bake"]["zones"]]


def clip_zone(g, M, origin, R, ax, half, zlo, ranges):
    """Cut the parts of a far model's geometry that lie over the given zone ranges (local frame of the bridge):
    triangles crossing a zone end are split there (a far model's bridge deck can be one long triangle), the pieces
    over a zone, across the deck and above the lowest falling height, go. -> number of triangles cut (or split)."""
    vb = g.vertex_buffer
    P = np.asarray(vb["Position"], dtype=np.float64)
    I = np.asarray(g.index_buffer).reshape(-1, 3)
    W = P @ M[:3, :3].T + M[:3, 3]
    L = (W - origin) @ R
    S_ = L @ ax
    wv = np.array([-ax[1], ax[0], 0.0])
    Wd = L @ wv
    cuts = sorted({c for r in ranges for c in r})
    rows = [vb[i] for i in range(len(vb))]
    new_rows = []

    def lerp(a, b, u):
        r = np.zeros(1, dtype=vb.dtype)[0]
        for name in vb.dtype.names:
            x = np.asarray(rows_all(a)[name], dtype=np.float64) * (1 - u) + np.asarray(rows_all(b)[name], dtype=np.float64) * u
            r[name] = np.round(x) if np.issubdtype(vb.dtype[name].base, np.integer) else x
        return r

    def rows_all(i):
        return rows[i] if i < len(rows) else new_rows[i - len(rows)]
    s_of = list(S_)
    w_of, z_of = list(Wd), list(L[:, 2])

    def add(a, b, u):
        new_rows.append(lerp(a, b, u))
        s_of.append(s_of[a] * (1 - u) + s_of[b] * u)
        w_of.append(w_of[a] * (1 - u) + w_of[b] * u)
        z_of.append(z_of[a] * (1 - u) + z_of[b] * u)
        return len(rows) + len(new_rows) - 1

    def inside(poly):
        sc = np.mean([s_of[i] for i in poly])
        wc = np.mean([w_of[i] for i in poly])
        zc = np.mean([z_of[i] for i in poly])
        return abs(wc) <= half and zc >= zlo and any(s0 <= sc <= s1 for s0, s1 in ranges)
    out, n_cut = [], 0
    for tri in I:
        tri = [int(v) for v in tri]
        ss = [s_of[i] for i in tri]
        if max(abs(w_of[i]) for i in tri) > half + 50 or max(z_of[i] for i in tri) < zlo or \
                not any(max(ss) >= s0 and min(ss) <= s1 for s0, s1 in ranges):
            out.append(tri)
            continue
        polys = [tri]
        for c in cuts:                               # split at every zone end the triangle crosses
            nxt = []
            for poly in polys:
                sv = [s_of[i] - c for i in poly]
                if min(sv) >= -1e-6 or max(sv) <= 1e-6:
                    nxt.append(poly)
                    continue
                a_side, b_side = [], []
                for k in range(len(poly)):
                    i, j = poly[k], poly[(k + 1) % len(poly)]
                    si, sj = sv[k], sv[(k + 1) % len(poly)]
                    (a_side if si < 0 else b_side).append(i)
                    if (si < 0) != (sj < 0):
                        m = add(i, j, si / (si - sj))
                        a_side.append(m)
                        b_side.append(m)
                nxt += [p for p in (a_side, b_side) if len(p) >= 3]
            polys = nxt
        if len(polys) == 1 and not inside(polys[0]) and polys[0] == tri:
            out.append(tri)
            continue
        n_cut += 1
        for poly in polys:
            if not inside(poly):
                out += [[poly[0], poly[k], poly[k + 1]] for k in range(1, len(poly) - 1)]
    if not n_cut:
        return 0
    if new_rows:
        nb = np.zeros(len(rows) + len(new_rows), dtype=vb.dtype)
        nb[:len(rows)] = vb
        for k, r in enumerate(new_rows):
            nb[len(rows) + k] = r
        g.vertex_buffer = nb
    dt = np.asarray(g.index_buffer).dtype
    if len(rows) + len(new_rows) > 65535 and dt.itemsize < 4:
        dt = np.uint32
    g.index_buffer = np.array(out, dtype=dt).reshape(-1) if out else np.zeros(0, dtype=dt)
    return n_cut


def read_structures():
    """shared/structures.lua -> {sid: dict(origin, q (w, x, y, z), base, lo, hi, lods [(name, pos, emissive)])}."""
    txt = (RES / "shared" / "structures.lua").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"^    (\w+) = \{\n(.*?)^    \},", txt, re.S | re.M):
        sid, body = m.group(1), m.group(2)
        o = re.search(r"origin = vec3\(([^)]*)\), q = \{ ([^}]*) \}", body)
        b = re.search(r"base = ([-\d.]+), box = \{ vec3\(([^)]*)\), vec3\(([^)]*)\) \}", body)
        lods = [(n, vec(p), bool(em)) for n, em, p in
                re.findall(r"\{ model = `([^`]+)`,( emissive = true,)? pos = vec3\(([^)]*)\) \}", body.split("lods =", 1)[1])]
        x, y, z, w = vec(o.group(2))
        out[sid] = dict(origin=vec(o.group(1)), q=(w, x, y, z), base=float(b.group(1)), lo=vec(b.group(2)), hi=vec(b.group(3)),
                        lods=lods)
    return out


def far_drawable(e, archs, ydd, cache):
    ar = archs.get(e["name"])
    if ar is None:
        return None, None, None
    if ar.asset_type == ArchetypeAssetType.DRAWABLE_DICTIONARY:
        dd = ydd(str(ar.drawable_dictionary).lower())
        want = "hash_%08X" % joaat(e["name"])
        d = None if dd is None else next((v for k, v in dd.drawables.items() if str(k).lower() in (want.lower(), e["name"])), None)
        return ar, d, str(ar.drawable_dictionary) + ".ydd"
    f = cache.drawable(str(ar.asset_name or e["name"]).lower())
    return ar, (try_load_asset(f) if f else None), str(ar.asset_name) + ".ydr"


def zone_slods(sid, st, sp, R, ents, parent_of, archs, ydd, cache, out_dir, new_archs):
    """Block models above a bridge in zones: one cut copy per set of fallen zones (zones = bit mask)."""
    ax, half, zlo, zones = zone_volume(sp)
    starts = []
    for name, pos, _ in st["lods"]:
        le = min((e for e in ents if e["name"] == name), key=lambda e: np.linalg.norm(np.array(e["pos"]) - pos), default=None)
        if le is not None and np.linalg.norm(np.array(le["pos"]) - pos) <= 1.0:
            starts.append(le)
    slods, seen = [], set()
    for le in starts:
        p = parent_of(le)
        while p is not None:
            if (p["ymap"], p["index"]) not in seen:
                seen.add((p["ymap"], p["index"]))
                slods.append(p)
            p = parent_of(p)
    entries = []
    for k, e in enumerate(slods):
        ar, d0, src = far_drawable(e, archs, ydd, cache)
        if d0 is None:
            print("  %s: slod %s: drawable not found (%s)" % (sid, e["name"], src))
            continue
        M = np.array(S.entity_matrix(e))
        time = ar.type == ArchetypeType.TIME
        for mask in range(1, 2 ** len(zones)):
            ranges = [z for i, z in enumerate(zones) if mask & (1 << i)]
            d = copy.deepcopy(d0)
            cut = 0
            for lod, models in list((d.models or {}).items()):
                for m in models:
                    for g in m.geometries:
                        cut += clip_zone(g, M, st["origin"], R, ax, half, zlo, ranges)
                    m.geometries = [g for g in m.geometries if len(np.asarray(g.index_buffer))]
                d.models[lod] = [m for m in models if m.geometries]
                if not d.models[lod]:
                    del d.models[lod]
            print("SLOD %s zones %d: %s (level %d, %s%s): %d triangles cut" % (sid, mask, e["name"], e["lod_level"], src,
                                                                              ", night lights" if time else "", cut))
            if not cut or time:
                continue
            new = "abg_sl_%s_%d_z%d" % (sid, k, mask)
            save_asset(d, TARGET, out_dir, new)
            new_archs.append(Archetype(new, ar.type, ar.flags, ar.lod_dist, ar.special_attribute, ar.hd_texture_dist,
                                       ar.texture_dictionary, "", "", "", ar.bb_min, ar.bb_max, ar.bs_center, ar.bs_radius, new,
                                       ArchetypeAssetType.DRAWABLE, [], time_flags=getattr(ar, "time_flags", 0)))
            entries.append("{ model = `%s`, pos = vec3(%.3f, %.3f, %.3f), swap = `%s`, zones = %d }" % (
                e["name"], e["pos"][0], e["pos"][1], e["pos"][2], new, mask))
    return ("    %s = { %s }," % (sid, ", ".join(entries))) if entries else ""


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0]))
    cache = S.Cache(argv[1], spec["sources"], spec.get("game_dlc"))
    cache.ensure()
    ents = S.load_entities(cache)
    by_key = {(e["ymap"], e["index"]): e for e in ents}

    ymap_parent = {}

    def parent_map(ymap):
        if ymap not in ymap_parent:
            f = glob.glob(os.path.join(glob.escape(cache.root), "*", ymap))
            a = try_load_asset(f[0]) if f else None
            p = str(getattr(a, "parent_name", "") or "").lower()
            ymap_parent[ymap] = (p + ".ymap") if p and not p.endswith(".ymap") else p
        return ymap_parent[ymap]

    def parent_of(e):
        """The entity's LOD parent: same .ymap first (LOD -> SLOD1 in dt1_05.ymap), then the .ymap's parent file."""
        if e["parent"] < 0:
            return None
        for ym in (e["ymap"], parent_map(e["ymap"])):
            p = by_key.get((ym, e["parent"]))
            if p is not None and p["lod_level"] > e["lod_level"]:
                return p
        return None

    archs = {}
    # (the online map packs' archetype files first: they define the far models the game uses online)
    for f in sorted(glob.glob(os.path.join(glob.escape(cache.root), "*", "*.ytyp")),
                    key=lambda f: (not os.path.basename(f).startswith(("hei_", "lr_", "bkr_")), f)):
        try:
            a = try_load_asset(f)
        except Exception:
            continue
        for ar in getattr(a, "archetypes", None) or []:
            archs.setdefault(str(ar.name).lower(), ar)

    ydd_cache = {}

    def ydd(name):
        if name not in ydd_cache:
            hits = glob.glob(os.path.join(glob.escape(cache.root), "*", name + ".ydd"))
            if not hits:
                cache._extract(lambda a, n: n == name + ".ydd")
                hits = glob.glob(os.path.join(glob.escape(cache.root), "*", name + ".ydd"))
            ydd_cache[name] = try_load_asset(hits[0]) if hits else None
        return ydd_cache[name]

    out_dir = RES / "stream" / "slod"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("abg_sl_*.ydr"):
        old.unlink()
    new_archs, lua = [], []
    spec_by_id = {s["id"]: s for s in spec["structures"]}
    for sid, st in read_structures().items():
        R = np.array(Quaternion(st["q"]).to_matrix())            # local -> world
        sp = spec_by_id.get(sid, {})
        if sp.get("frac", {}).get("bake", {}).get("kind") == "zones":
            # a bridge in zones: only a zone falls, the ends stay. Its block models get a copy for every set of fallen
            # zones (steel bridge: west, east, both), each without those zones only; the client swaps in the one that
            # matches (from far away the whole bridge stood again over the gap - 11 Dec)
            lua.append(zone_slods(sid, st, sp, R, ents, parent_of, archs, ydd, cache, out_dir, new_archs))
            continue
        lo, hi = st["lo"] - MARGIN, st["hi"] + MARGIN
        hi[2] += ABOVE              # (signs and lights on the roof stick out of the collision box: the FIB logo)
        slods, seen = [], set()
        starts, extra = [], []
        for name, pos, _ in st["lods"]:
            le = min((e for e in ents if e["name"] == name), key=lambda e: np.linalg.norm(np.array(e["pos"]) - pos), default=None)
            if le is None or np.linalg.norm(np.array(le["pos"]) - pos) > 1.0:
                print("  %s: lod %s not found" % (sid, name))
                continue
            starts.append(le)
        # far models of other map pieces standing in the structure (roof props: dt1_props_combo0110_01_lod on the FIB):
        # swapped for the empty model too, and their block models cut like the structure's own
        own = {(e["ymap"], e["index"]) for e in starts}
        for e in ents:
            if e["lod_level"] != 1 or (e["ymap"], e["index"]) in own:
                continue
            L = (np.array(e["pos"]) - st["origin"]) @ R
            if np.all(L >= lo) and np.all(L <= hi) and e["pos"][2] > st["base"] + FOOT:
                ar = archs.get(e["name"])
                if ar is not None and ar.type != ArchetypeType.TIME and "hedge" not in e["name"]:   # (hedges on the plaza stay)
                    extra.append(e)
                    starts.append(e)
        for le in starts:
            p = parent_of(le)
            while p is not None:
                key = (p["ymap"], p["index"])
                if key not in seen:
                    seen.add(key)
                    slods.append(p)
                p = parent_of(p)
        # map models of the block that reach into the structure but are not part of it, because they cover the
        # surroundings too ("cut" in structures.json): cut the same way. dt1_05_detailsc holds the FIB plaza's trims and
        # the tower's own trim strip at 74 m, which stood in the air over the rubble (14 Dec 2026). Added last, so the
        # numbers of the block copies before them stay.
        for name in sp.get("cut", []):
            ce = min((e for e in ents if e["name"] == name), key=lambda e: np.linalg.norm(np.array(e["pos"]) - st["origin"]),
                     default=None)
            if ce is None:
                print("  %s: cut model %s not found" % (sid, name))
            elif (ce["ymap"], ce["index"]) not in seen:
                seen.add((ce["ymap"], ce["index"]))
                slods.append(ce)
        entries = []
        for k, e in enumerate(slods):
            ar = archs.get(e["name"])
            if ar is None:
                print("  %s: slod %s: no archetype in the cached .ytyp files" % (sid, e["name"]))
                continue
            if ar.asset_type == ArchetypeAssetType.DRAWABLE_DICTIONARY:
                dd = ydd(str(ar.drawable_dictionary).lower())
                want = "hash_%08X" % joaat(e["name"])
                d = None if dd is None else next((v for k, v in dd.drawables.items() if str(k).lower() in (want.lower(), e["name"])), None)
                src = str(ar.drawable_dictionary) + ".ydd"
            else:
                f = cache.drawable(str(ar.asset_name or e["name"]).lower())
                d = try_load_asset(f) if f else None
                src = str(ar.asset_name) + ".ydr"
            if d is None:
                print("  %s: slod %s: drawable not found (%s)" % (sid, e["name"], src))
                continue
            d = copy.deepcopy(d)          # (another structure may use the same block model)
            M = np.array(S.entity_matrix(e))
            cut = total = 0
            for lod, models in list((d.models or {}).items()):
                keep_models = []
                for m in models:
                    keep_geoms = []
                    for g in m.geometries:
                        P = np.asarray(g.vertex_buffer["Position"], dtype=np.float64)
                        I = np.asarray(g.index_buffer).reshape(-1, 3)
                        W = P @ M[:3, :3].T + M[:3, 3]
                        L = (W - st["origin"]) @ R
                        inside = np.all((L[I] >= lo) & (L[I] <= hi), axis=(1, 2)) & (W[I][:, :, 2].mean(1) > st["base"] + FOOT)
                        total += len(I)
                        cut += int(inside.sum())
                        if inside.all():
                            continue
                        if inside.any():
                            g.index_buffer = I[~inside].reshape(-1).astype(np.asarray(g.index_buffer).dtype)
                        keep_geoms.append(g)
                    if keep_geoms:
                        m.geometries = keep_geoms
                        keep_models.append(m)
                if keep_models:
                    d.models[lod] = keep_models
                else:
                    del d.models[lod]
            time = ar.type == ArchetypeType.TIME
            print("SLOD %s: %s (level %d, %s%s): %d of %d triangles inside" % (sid, e["name"], e["lod_level"], src,
                                                                               ", night lights" if time else "", cut, total))
            if not cut:
                continue
            if not d.models:               # all of it was the structure: the empty model takes its place
                if not time:
                    entries.append("{ model = `%s`, pos = vec3(%.3f, %.3f, %.3f), swap = `abg_empty` }" % (e["name"], *e["pos"]))
                continue
            new = "abg_sl_%s_%d" % (sid, k)
            save_asset(d, TARGET, out_dir, new)
            new_archs.append(Archetype(new, ar.type, ar.flags, ar.lod_dist, ar.special_attribute, ar.hd_texture_dist,
                                       ar.texture_dictionary, "", "", "", ar.bb_min, ar.bb_max, ar.bs_center, ar.bs_radius, new,
                                       ArchetypeAssetType.DRAWABLE, [], time_flags=getattr(ar, "time_flags", 0)))
            entries.append("{ model = `%s`, pos = vec3(%.3f, %.3f, %.3f), swap = `%s`%s }" % (
                e["name"], e["pos"][0], e["pos"][1], e["pos"][2], new, ", time = true" if time else ""))
        for e in extra:
            print("  %s: far model %s stands in it: swapped for the empty model" % (sid, e["name"]))
            entries.append("{ model = `%s`, pos = vec3(%.3f, %.3f, %.3f), swap = `abg_empty` }" % (e["name"], *e["pos"]))
        if entries:
            lua.append("    %s = { %s }," % (sid, ", ".join(entries)))
    lua = [x for x in lua if x]
    # an empty night-light model: stand-in for the night-light far models of the structures (lit windows). A day model
    # (abg_empty) in their place crashed the game; this one is of the same kind (time archetype, all hours)
    import shutil
    shutil.copyfile(RES / "stream" / "abg_empty.ydr", out_dir / "abg_empty_t.ydr")
    new_archs.append(Archetype("abg_empty_t", ArchetypeType.TIME, 0, 1000.0, 0, 1000.0, "abg_prop_tx", "", "", "",
                               Vector((-0.01, -0.01, -0.01)), Vector((0.01, 0.01, 0.01)), Vector((0.0, 0.0, 0.0)), 0.02,
                               "abg_empty_t", ArchetypeAssetType.DRAWABLE, [], time_flags=0x00FFFFFF))
    save_asset(AssetMapTypes(name=YTYP, archetypes=new_archs), TARGET, RES / "stream", YTYP)
    head = ("-- generated by source/tools/slodcut.py - do not edit by hand.\n"
            "-- Far block models (SLOD) above each structure, and a copy without the structure that is swapped in while it is down.\n")
    (RES / "shared" / "slods.lua").write_text(head + "ABG_SLODS = {\n" + "\n".join(lua) + "\n}\n", encoding="utf-8")
    print("DONE", len(new_archs), "far block copies")


if __name__ == "__main__":
    main()
