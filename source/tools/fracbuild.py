"""Build the pre-fractured chunks of the map structures of abg_c4 (bridges, buildings) from the game's own models.

    blender -b --python fracbuild.py -- <structures.json> <cache dir> [structure ids...]

Run structbuild.py first (it cuts the structures' collision out of the map and writes stream/struct/abg_st_<id>.ydr,
whose polygons are cut here into the chunks' collision). For every structure with a "frac" entry in structures.json:
  * stream/frac/abg_fr_<short>_<n>.ydr: one chunk each - its piece of the structure's models with their own textures
    (the archetype points at the map's texture set) and its piece of the collision;
  * stream/abg_c4_frac.ytyp: the archetypes of every chunk (all structures in one file);
  * shared/frac/<id>.lua: chunk list (model, centre, mass, fixed/grounded) and which chunks touch (support graph).
"frac" settings: short (name part), axis (local x/y direction of a bridge's length; the s/w/z frame of the regions),
cell [s, w, z] (chunk size), fixed (regions that never fall: abutments, piers), fixed_cell, density, fill (solid part
of the hull: decks ~0.5, buildings ~0.2), lod (draw distance), uv (texture metres on cut faces)."""
import glob
import json
import math
import os
import pickle
import sys
import zlib
from pathlib import Path

import numpy as np
from mathutils import Matrix, Quaternion, Vector as MV
from mathutils.kdtree import KDTree
from szio.gta5 import (Archetype, ArchetypeAssetType, ArchetypeType, AssetBoundComposite, AssetBoundGeometry, AssetDrawable,
                       AssetMapTypes, BoundPrimitive, BoundPrimitiveType, BoundVertex, CollisionFlags, Geometry, LodLevel, Model,
                       RenderBucket, ShaderGroup, save_asset, try_load_asset)
from szio.types import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fraclib as F  # noqa: E402
import structbuild as SB  # noqa: E402
import structlib as S  # noqa: E402

RES = SB.RES
TARGET = SB.TARGET
YTYP = "abg_c4_frac"

TYPE_FLAGS = (CollisionFlags.MAP_TYPE_WEAPON | CollisionFlags.MAP_TYPE_MOVER | CollisionFlags.MAP_TYPE_HORSE
              | CollisionFlags.MAP_TYPE_COVER | CollisionFlags.MAP_TYPE_VEHICLE)
INCLUDE_FLAGS = (CollisionFlags.VEHICLE_NON_BVH_TYPE | CollisionFlags.VEHICLE_BVH_TYPE | CollisionFlags.PED_TYPE
                 | CollisionFlags.RAGDOLL_TYPE | CollisionFlags.HORSE_TYPE | CollisionFlags.HORSE_RAGDOLL_TYPE
                 | CollisionFlags.OBJECT_TYPE | CollisionFlags.PLANT_TYPE | CollisionFlags.PROJECTILE_TYPE
                 | CollisionFlags.EXPLOSION_TYPE | CollisionFlags.FORKLIFT_FORKS_TYPE | CollisionFlags.WEAPON_TEST
                 | CollisionFlags.CAMERA_TEST | CollisionFlags.AI_TEST | CollisionFlags.SCRIPT_TEST | CollisionFlags.WHEEL_TEST
                 | CollisionFlags.GLASS_TYPE)


def txd_index(cache):
    pk = os.path.join(cache.root, "txd_index.pkl")
    if os.path.exists(pk):
        return pickle.load(open(pk, "rb"))
    out = {}
    for y in glob.glob(os.path.join(cache.root, "*", "*.ytyp")):
        a = try_load_asset(y)
        if a is None:
            continue
        for ar in a.archetypes or []:
            out[str(ar.name).lower()] = str(ar.texture_dictionary)
    pickle.dump(out, open(pk, "wb"))
    return out


def structure_parts(st, ents, cache):
    """The structure's parts and its axes, as structbuild.py finds them."""
    parts, hide_only = [], []
    for sel in st["parts"]:
        e = S.find_entity(ents, sel["name"], sel.get("near") or st.get("near"))
        ydr = cache.drawable(sel["name"])
        if e is None or ydr is None:
            raise SystemExit("missing %s in %s" % (sel["name"], st["id"]))
        (hide_only if sel.get("hide_only") else parts).append((e, ydr))
    main_e = parts[0][0]
    M0 = Quaternion(main_e["q"]).to_matrix().to_4x4()
    M0.translation = MV(main_e["pos"])
    M0inv = M0.inverted()
    clip = {sel["name"] for sel in st["parts"] if sel.get("clip")}
    Ts = []
    for e, p in parts:
        T = S.render_tris(p, S.entity_matrix(e))
        Ts.append(T[S.clip_mask(T, M0inv, st)] if e["name"] in clip else T)
    T = np.concatenate(Ts)
    lo = T.reshape(-1, 3).min(0)
    base_z = float(st.get("base", lo[2]))
    if st.get("auto", True):
        parts += SB.attached_entities(ents, cache, parts + hide_only, M0inv, T, base_z, st)
    return parts, main_e, M0inv, base_z, clip


def render_slots(parts, M0inv, txds, st=None, clip=()):
    """Every geometry of the parts' highest detail model, moved into the structure's local space."""
    slots = []
    for pi, (e, ydr) in enumerate(parts):
        if not ydr:
            continue
        d = try_load_asset(ydr)
        lods = sorted(d.models.keys(), key=lambda k: int(k))
        M = np.array(M0inv @ S.entity_matrix(e))
        A, t = M[:3, :3], M[:3, 3]
        txd = txds.get(e["name"], e["name"])
        for m in d.models[lods[0]]:
            for gi, g in enumerate(m.geometries):
                lay = F.Layout(g.vertex_buffer.dtype)
                V = lay.transform(lay.to_float(g.vertex_buffer), A, t)
                I = np.asarray(g.index_buffer, dtype=np.int64).reshape(-1, 3)
                sh = d.shader_group.shaders[g.shader_index]
                tris = V[I]
                rest = None
                if e["name"] in clip:
                    # world positions of the triangles decide which lie on the structure; the rest stays where it is
                    pc = lay.cols("pos")[0][0]
                    Pw = (np.c_[tris[:, :, pc:pc + 3].reshape(-1, 3), np.ones(len(tris) * 3)] @ np.array(M0inv.inverted()).T)[:, :3]
                    msk = S.clip_mask(Pw.reshape(-1, 3, 3), M0inv, st)
                    tris, rest = tris[msk], tris[~msk]
                base = dict(part=pi, name=e["name"], lay=lay, vdt=g.vertex_data_type, shader=sh,
                            shader_key=(pi, g.shader_index), txd=txd, emb=d.shader_group.embedded_textures,
                            mask=m.render_bucket_mask, opaque=(sh.render_bucket == RenderBucket.OPAQUE))
                if len(tris):
                    slots.append(dict(base, tris=tris))
                if rest is not None and len(rest):
                    slots.append(dict(base, tris=rest, remainder=True))
    return slots


def collision_tris(proxy_path):
    """Triangles (n, 3, 3) of the structure's collision object (local space) and each one's material."""
    d = try_load_asset(proxy_path)
    tris, mats, other = [], [], 0
    for k in d.bounds.children:
        if k is None or not hasattr(k, "geometry_primitives"):
            continue
        V = np.array([tuple(v.co) for v in k.geometry_vertices])
        for pr in k.geometry_primitives:
            if pr.primitive_type == BoundPrimitiveType.TRIANGLE:
                tris.append(V[list(pr.vertices)])
                mats.append(pr.material)
            elif pr.primitive_type == BoundPrimitiveType.BOX:
                # a box is given by four corners (v0, v1 diagonal of one face... Rage: 4 vertices, the box's corners)
                c = V[list(pr.vertices)]
                cen = c.mean(0) * 2 - c.mean(0)
                for tri in box_tris(c):
                    tris.append(tri)
                    mats.append(pr.material)
            else:
                other += 1
    if other:
        print("  collision: %d spheres/capsules/cylinders left out" % other)
    return np.array(tris), mats


def box_tris(c):
    """Rage box primitive: four vertices = four corners (the other four are mirrored through the centre)."""
    cen = (c[0] + c[1] + c[2] + c[3]) / 4
    allc = list(c) + [2 * cen - p for p in c]
    allc = np.array(allc)
    # take the box hull of the 8 corners
    import bmesh
    bm = bmesh.new()
    for p in allc:
        bm.verts.new(MV(p))
    bmesh.ops.convex_hull(bm, input=list(bm.verts))
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    out = [np.array([tuple(v.co) for v in f.verts]) for f in bm.faces]
    bm.free()
    return out


def fan(poly):
    return [(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1)]


def build_geometry(slot, rows, pivot):
    """rows: (n*3, k) triangle corners -> vertex buffer + index buffer (vertices shared), positions around pivot."""
    lay = slot["lay"]
    R = np.array(rows)
    pc = lay.cols("pos")[0][0]
    R[:, pc:pc + 3] -= pivot
    Q = np.round(R, 5)
    uniq, inv = np.unique(Q, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    geoms = []
    if len(uniq) <= 65000:
        geoms.append((lay.from_float(uniq), inv.astype(np.uint32)))
    else:                                    # too many vertices for one geometry: split by triangles
        n = len(R) // 3
        step = 20000
        for s in range(0, n, step):
            sub = R[s * 3:(s + step) * 3]
            u, iv = np.unique(np.round(sub, 5), axis=0, return_inverse=True)
            geoms.append((lay.from_float(u), iv.reshape(-1).astype(np.uint32)))
    return geoms


def cap_rows(slot, tri, nvec, u, v, seg_rows, uv_scale):
    """Rows for one cap triangle in a slot's vertex format: averaged vertex data of the cut outline, flat normal,
    texture coordinates projected on the cut plane."""
    lay = slot["lay"]
    base = np.mean(seg_rows, 0) if len(seg_rows) else np.zeros(lay.width)
    out = []
    for p in tri:
        r = base.copy()
        for c, n in lay.cols("pos"):
            r[c:c + 3] = p
        for c, n in lay.cols("nrm"):
            r[c:c + 3] = nvec
        for c, n in lay.cols("uv"):
            r[c] = float(np.dot(p, u)) / uv_scale
            r[c + 1] = float(np.dot(p, v)) / uv_scale
        for c, n in lay.cols("tan"):
            r[c:c + 3] = u
            if n == 4:
                r[c + 3] = 1.0
        out.append(r)
    return out


def flip(rows, lay):
    a, b, c = rows
    out = []
    for r in (a, c, b):
        r = r.copy()
        for cc, n in lay.cols("nrm"):
            r[cc:cc + 3] = -r[cc:cc + 3]
        out.append(r)
    return out


def make_bounds(ctris, cmats, pivot, template_mat):
    if not len(ctris):
        return None
    P = np.array(ctris).reshape(-1, 3) - pivot
    Q = np.round(P, 4)
    uniq, inv = np.unique(Q, axis=0, return_inverse=True)
    inv = inv.reshape(-1, 3)
    prims = []
    for (a, b, c), m in zip(inv, cmats):
        if a == b or b == c or a == c:
            continue
        prims.append(BoundPrimitive.new_triangle(int(a), int(b), int(c), m))
    if not prims:
        return None
    lo, hi = uniq.min(0), uniq.max(0)
    ext = hi - lo
    g = AssetBoundGeometry()
    g.geometry_vertices = [BoundVertex(Vector(tuple(p)), (255, 255, 255, 255)) for p in uniq]
    g.geometry_primitives = prims
    g.bb_min, g.bb_max = Vector(tuple(lo)), Vector(tuple(hi))
    g.geometry_center = Vector(tuple((lo + hi) / 2))
    g.centroid = Vector(tuple((lo + hi) / 2))
    g.cg = Vector((0.0, 0.0, 0.0))
    g.radius_around_centroid = float(np.linalg.norm(ext) / 2)
    g.margin = 0.04
    g.volume = float(np.prod(np.maximum(ext, 0.05)))
    g.inertia = Vector(((ext[1] ** 2 + ext[2] ** 2) / 12, (ext[0] ** 2 + ext[2] ** 2) / 12, (ext[0] ** 2 + ext[1] ** 2) / 12))
    g.composite_transform = Matrix.Identity(4)
    g.composite_collision_type_flags = TYPE_FLAGS
    g.composite_collision_include_flags = INCLUDE_FLAGS
    g.material = template_mat
    comp = AssetBoundComposite()
    comp.children = [g]
    comp.bb_min, comp.bb_max = g.bb_min, g.bb_max
    comp.centroid = g.centroid
    comp.cg = g.cg
    comp.radius_around_centroid = g.radius_around_centroid
    comp.margin = 0.04
    comp.volume = g.volume
    comp.inertia = g.inertia
    return comp


def lua_v(p):
    return "vec3(%.3f, %.3f, %.3f)" % tuple(p)


EMB_MAX = 512          # embedded textures larger than this (px) are carried at this size: every chunk holds its own copy


def shrink_dds(t, max_side=EMB_MAX):
    """An embedded texture with its largest mip levels dropped until it fits max_side (block-compressed DDS only).
    The Vinewood bridge's model embeds two 1024 px textures; at full size its 334 chunks weighed 122 MB (11 Dec)."""
    import struct
    from szio.gta5.textures import EmbeddedTexture
    from szio.types import DataSource
    src = t.data.read_bytes() if callable(getattr(t.data, "read_bytes", None)) else None
    if not src or src[:4] != b"DDS " or max(t.width, t.height) <= max_side:
        return t
    four = src[84:88]
    head = 128 + (20 if four == b"DX10" else 0)
    block = {b"DXT1": 8, b"ATI1": 8, b"BC4U": 8, b"DXT3": 16, b"DXT5": 16, b"ATI2": 16, b"BC5U": 16}.get(four)
    if block is None:
        return t                                   # uncompressed or DX10: left as it is
    h, w, mips = struct.unpack_from("<I", src, 12)[0], struct.unpack_from("<I", src, 16)[0], struct.unpack_from("<I", src, 28)[0]
    off = head
    while max(w, h) > max_side and mips > 1:
        off += max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block
        w, h, mips = max(1, w // 2), max(1, h // 2), mips - 1
    hdr = bytearray(src[:head])
    struct.pack_into("<I", hdr, 12, h)
    struct.pack_into("<I", hdr, 16, w)
    struct.pack_into("<I", hdr, 20, max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block)
    struct.pack_into("<I", hdr, 28, mips)
    return EmbeddedTexture(t.name, w, h, DataSource.create(bytes(hdr) + src[off:], t.name))


def used_embedded(shader, emb):
    """The model's own (embedded) textures this shader reads: a chunk carries only those, not the whole set
    (every chunk of the taco shop carried all 3.6 MB of it), at most EMB_MAX px."""
    names = {str(p.value).lower() for p in shader.parameters if isinstance(p.value, str)}
    return {k: shrink_dds(t) for k, t in emb.items() if str(k).lower() in names}


def build_structure(st, ents, cache, txds, out_dir):
    sid, fs = st["id"], st["frac"]
    short = fs["short"]
    parts, main_e, M0inv, base_z, clip = structure_parts(st, ents, cache)
    base_local = float((np.array(M0inv) @ np.array([0.0, 0.0, base_z, 1.0]))[2] + np.array(M0inv)[2, 0] * 0)  # rotation is about z
    base_local = base_z - main_e["pos"][2]
    slots = render_slots(parts, M0inv, txds, st, clip)
    remainders = [x for x in slots if x.get("remainder")]
    slots = [x for x in slots if not x.get("remainder")]
    print("STRUCT %s: %d parts, %d geometries, %d triangles; txd %s" % (sid, len(parts), len(slots),
          sum(len(s["tris"]) for s in slots), sorted({s["txd"] for s in slots})))
    ctris, cmats = collision_tris(str(RES / "stream" / "struct" / ("abg_st_%s.ydr" % sid)))
    print("  collision: %d triangles" % len(ctris))

    allpos = np.concatenate([s["tris"][:, :, s["lay"].cols("pos")[0][0]:s["lay"].cols("pos")[0][0] + 3].reshape(-1, 3) for s in slots])
    T = np.concatenate([s["tris"][:, :, s["lay"].cols("pos")[0][0]:s["lay"].cols("pos")[0][0] + 3] for s in slots])
    bvh = S.bvh_of(T)
    rng = np.random.default_rng(zlib.crc32(sid.encode()))
    seeds, fixed, sreg = F.make_seeds(allpos, bvh, fs, rng)
    ns = len(seeds)
    kd = KDTree(ns)
    for i, p in enumerate(seeds):
        kd.insert(MV(p), i)
    kd.balance()
    print("  %d seeds (%d fixed)" % (ns, int(fixed.sum())))

    # split the render geometry and the collision
    rpolys = [[] for _ in range(ns)]          # per chunk: (slot index, rows)
    rsegs = [dict() for _ in range(ns)]       # per chunk: key -> [(rowA, rowB, slot index)]
    for si, s in enumerate(slots):
        pc = s["lay"].cols("pos")[0][0]
        tr = s["tris"]
        if pc != 0:                            # positions first, as the clipper expects
            order = [pc, pc + 1, pc + 2] + [i for i in range(tr.shape[2]) if i not in (pc, pc + 1, pc + 2)]
            raise SystemExit("vertex format with Position not first: %s" % s["name"])
        nv = F.nearest_seeds(kd, tr[:, :, :3].reshape(-1, 3)).reshape(-1, 3)
        polys, segs = F.voronoi_split(tr, seeds, kd, nv)
        for k in range(ns):
            for R, ti in polys[k]:
                rpolys[k].append((si, R))
            for j, L in segs[k].items():
                rsegs[k].setdefault(j, []).extend((a, b, si) for a, b, _ in L)
    cpolys, csegs = [[] for _ in range(ns)], [dict() for _ in range(ns)]
    if len(ctris):
        nv = F.nearest_seeds(kd, ctris.reshape(-1, 3)).reshape(-1, 3)
        cp, cs = F.voronoi_split(ctris, seeds, kd, nv)
        for k in range(ns):
            cpolys[k] = [(R, ti) for R, ti in cp[k]]
            csegs[k] = cs[k]

    # touching cells of one fixed region that asks for it (a pier on a fine grid) are one chunk: they never move, and
    # as one piece the region's textures are carried once (the river bridge's piers made 160 chunks)
    grp = list(range(ns))

    def root(a):
        while grp[a] != a:
            grp[a] = grp[grp[a]]
            a = grp[a]
        return a
    regions = fs.get("fixed", [])
    for k in range(ns):
        r = sreg[k]
        if not fixed[k] or r < 0 or not regions[r].get("merge", "cell" in regions[r]):
            continue
        for j in list(rsegs[k]) + list(csegs[k]):
            if fixed[j] and sreg[j] == r:
                ra, rb = root(k), root(j)
                if ra != rb:
                    grp[max(ra, rb)] = min(ra, rb)
    g = [root(k) for k in range(ns)]
    members = {}
    for k in range(ns):
        members.setdefault(g[k], []).append(k)
    if len(members) < ns:
        print("  %d fixed cells merged into %d pieces" % (ns - len(members) + sum(1 for m in members.values() if len(m) > 1),
                                                          sum(1 for m in members.values() if len(m) > 1)))

    uvs = fs.get("uv", 3.0)
    chunks, archs = [], []
    cap_area = {}                                  # (piece, piece) -> area of the cut face
    # thin walls give no closed cut outline (no cap), but the cut line itself shows how much the chunks share:
    # its length times a wall thickness is the contact of two chunks of a building
    for k in range(ns):
        for j, L in rsegs[k].items():
            if g[j] == g[k]:
                continue
            ln = sum(float(np.linalg.norm(a[:3] - b[:3])) for a, b, _ in L)
            key = (g[k], g[j])
            cap_area[key] = max(cap_area.get(key, 0.0), ln * fs.get("wall", 0.3) * 0.5)
    tmpl_mat = cmats[0] if cmats else None
    for k, mem in members.items():
        if not any(rpolys[m] or cpolys[m] for m in mem):
            continue
        by_slot = {}
        for m in mem:
            for si, R in rpolys[m]:
                for tri in fan(list(R)):
                    by_slot.setdefault(si, []).append(list(tri))
        # caps from the render outline (all slots together), drawn with the slot most of the outline came from;
        # none between the cells of one merged piece
        caps = []
        for m in mem:
            cm_ = F.caps_for({j: [(a, b, si) for a, b, si in L] for j, L in rsegs[m].items() if g[j] != k}, m, seeds)
            caps += [(j, c) for j, c in cm_.items()]
        for j, (nvec, tris, segs) in caps:
            area = sum(F.polygon_area(np.array(t)) for t in tris)
            cap_area[(k, g[j])] = max(cap_area.get((k, g[j]), 0.0), area)
            cnt = {}
            for a, b, si in segs:
                cnt[si] = cnt.get(si, 0) + (2 if slots[si]["opaque"] else 1)
            si = max(cnt, key=cnt.get)
            seg_rows = [a for a, b, s2 in segs if s2 == si] + [b for a, b, s2 in segs if s2 == si]
            u, v = F.plane_basis(nvec)
            for tri in tris:
                by_slot.setdefault(si, []).append(cap_rows(slots[si], tri, nvec, u, v, seg_rows, uvs))
        # back faces for the opaque surfaces (thin walls seen from inside a tumbling chunk)
        for si in list(by_slot):
            if slots[si]["opaque"] and fs.get("backfaces", True):
                n0 = len(by_slot[si])
                by_slot[si] += [flip(t, slots[si]["lay"]) for t in by_slot[si][:n0]]
        # collision: clipped polygons + caps
        ct, cm = [], []
        for m in mem:
            for R, ti in cpolys[m]:
                for tri in fan(list(R)):
                    ct.append(np.array(tri))
                    cm.append(cmats[ti])
        ccaps = []
        for m in mem:
            ccaps += list(F.caps_for({j: L for j, L in csegs[m].items() if g[j] != k}, m, seeds).items())
        for j, (nvec, tris, segs) in ccaps:
            cnt = {}
            for a, b, ti in segs:
                cnt[ti] = cnt.get(ti, 0) + 1
            m = cmats[max(cnt, key=cnt.get)]
            for tri in tris:
                ct.append(np.array(tri))
                cm.append(m)
            cap_area[(k, g[j])] = max(cap_area.get((k, g[j]), 0.0), sum(F.polygon_area(np.array(t)) for t in tris))
        pts = [np.array(t)[:, :3].reshape(-1, 3) for L in by_slot.values() for t in L] + [t.reshape(-1, 3) for t in ct]
        if not pts:
            continue
        P = np.concatenate(pts)
        vol, cen = F.hull_props(P)
        pivot = np.array(cen)
        name = "abg_fr_%s_%03d" % (short, len(chunks) + 1)
        # drawable
        shaders, skey, geoms, emb, mask = [], {}, [], {}, 0
        for si, L in by_slot.items():
            s = slots[si]
            if s["shader_key"] not in skey:
                skey[s["shader_key"]] = len(shaders)
                shaders.append(s["shader"])
            if s["emb"]:
                emb.update(used_embedded(s["shader"], s["emb"]))
            mask |= s["mask"]
            rows = [r for t in L for r in t]
            for vb, ib in build_geometry(s, rows, pivot):
                geoms.append(Geometry(s["vdt"], vb, ib, np.zeros(0, np.uint32), skey[s["shader_key"]]))
        if not geoms:
            geoms_d = SB.tiny_drawable(name)
            d = geoms_d
        else:
            d = AssetDrawable()
            d.name = name
            d.shader_group = ShaderGroup(shaders, emb)
            d.models = {LodLevel.HIGH: [Model(0, geoms, mask or 255, False, 0, 0)]}
            d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
        # collision embedded in the model: the chunk is a frozen object moved along its baked fall (kinematic), like
        # the structures' collision objects. (GTA's own physics does not run on such custom props: tried in game with
        # the Dynamic flag and with the collision in a separate .ybn - the object stays static.)
        bounds = make_bounds(ct, cm, pivot, tmpl_mat)
        d.bounds = bounds
        save_asset(d, TARGET, out_dir, name)
        Pl = P - pivot
        lo, hi = Pl.min(0), Pl.max(0)
        txd = slots[next(iter(by_slot))]["txd"] if by_slot else SB.TXD
        # physics dictionary = the chunk's own name when it has collision: with the field empty the game never loads the
        # collision inside the .ydr (seen in game 7 Dec 2026: the standing rest of a bridge let the player fall through)
        archs.append(Archetype(name, ArchetypeType.BASE, 0, float(fs.get("lod", 400.0)), 0, 60.0, txd, "", "",
                               name if bounds is not None else "",
                               Vector(tuple(lo)), Vector(tuple(hi)), Vector(tuple((lo + hi) / 2)),
                               float(np.linalg.norm(hi - lo) / 2), name, ArchetypeAssetType.DRAWABLE, []))
        grounded = float(P[:, 2].min()) < base_local + fs.get("ground", 0.6)
        mass = vol * fs.get("density", 2400.0) * fs.get("fill", 0.4)
        chunks.append(dict(k=k, name=name, c=pivot, m=mass, fixed=bool(fixed[k]), ground=grounded,
                           r=float(np.linalg.norm(hi - lo) / 2), lo=lo, hi=hi, tris=sum(len(L) for L in by_slot.values()),
                           ctris=len(ct), collision=bounds is not None))
    # the rest of the clipped models (a road beyond the bridge): one fixed chunk per texture set, never moves, no
    # collision of its own (the map keeps the collision there)
    by_txd = {}
    for r in remainders:
        by_txd.setdefault(r["txd"], []).append(r)
    for txd, group in by_txd.items():
        P = np.concatenate([r["tris"][:, :, r["lay"].cols("pos")[0][0]:r["lay"].cols("pos")[0][0] + 3].reshape(-1, 3) for r in group])
        pivot = (P.min(0) + P.max(0)) / 2
        name = "abg_fr_%s_r%02d" % (short, len(archs) + 1)
        shaders, skey, geoms, emb, mask = [], {}, [], {}, 0
        for r in group:
            if r["shader_key"] not in skey:
                skey[r["shader_key"]] = len(shaders)
                shaders.append(r["shader"])
            if r["emb"]:
                emb.update(used_embedded(r["shader"], r["emb"]))
            mask |= r["mask"]
            rows = list(r["tris"].reshape(-1, r["tris"].shape[2]))
            for vb, ib in build_geometry(r, rows, pivot):
                geoms.append(Geometry(r["vdt"], vb, ib, np.zeros(0, np.uint32), skey[r["shader_key"]]))
        d = AssetDrawable()
        d.name = name
        d.shader_group = ShaderGroup(shaders, emb)
        d.models = {LodLevel.HIGH: [Model(0, geoms, mask or 255, False, 0, 0)]}
        d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
        d.bounds = None
        save_asset(d, TARGET, out_dir, name)
        lo, hi = P.min(0) - pivot, P.max(0) - pivot
        archs.append(Archetype(name, ArchetypeType.BASE, 0, float(fs.get("lod", 400.0)) + float(np.linalg.norm(hi - lo) / 2), 0, 60.0,
                               txd, "", "", "", Vector(tuple(lo)), Vector(tuple(hi)), Vector(tuple((lo + hi) / 2)),
                               float(np.linalg.norm(hi - lo) / 2), name, ArchetypeAssetType.DRAWABLE, []))
        chunks.append(dict(k=-1 - len(chunks), name=name, c=pivot, m=0.0, fixed=True, ground=True, r=float(np.linalg.norm(hi - lo) / 2),
                           lo=lo, hi=hi, tris=sum(len(r["tris"]) for r in group), ctris=0, collision=False))
        print("  remainder %s: %d triangles of %s" % (name, sum(len(r["tris"]) for r in group), sorted({r["name"] for r in group})))
    # support graph: chunks that share a cut face with a real area
    idx = {c["k"]: i + 1 for i, c in enumerate(chunks)}
    edges = []
    for (k, j), a in cap_area.items():
        if k < j and k in idx and j in idx:
            a2 = max(a, cap_area.get((j, k), 0.0))
            if a2 >= fs.get("min_contact", 0.15):
                edges.append((idx[k], idx[j], a2))
    print("  %d chunks (%d fixed, %d grounded), %d contacts, %d without collision; triangles: %d render, %d collision" % (
        len(chunks), sum(c["fixed"] for c in chunks), sum(c["ground"] for c in chunks), len(edges),
        sum(not c["collision"] for c in chunks), sum(c["tris"] for c in chunks), sum(c["ctris"] for c in chunks)))
    L = ["-- generated by source/tools/fracbuild.py from the game's map files - do not edit by hand.",
         "-- Chunks of %s: { model, centre (local to the structure), mass kg, flags (1 fixed, 2 on the ground), radius }" % sid,
         "-- contacts: pairs of chunk numbers that share a cut face (the support graph) and the face's area (m2).",
         "ABG_FRAC = ABG_FRAC or {}",
         "ABG_FRAC.%s = {" % sid,
         "    chunks = {"]
    for c in chunks:
        L.append("        { `%s`, %s, %.0f, %d, %.2f }," % (c["name"], lua_v(c["c"]), c["m"], (1 if c["fixed"] else 0) + (2 if c["ground"] else 0), c["r"]))
    L.append("    },")
    L.append("    contacts = {")
    for a, b, ar in edges:
        L.append("        { %d, %d, %.1f }," % (a, b, ar))
    L.append("    },")
    L.append("}")
    (RES / "shared" / "frac").mkdir(parents=True, exist_ok=True)
    (RES / "shared" / "frac" / ("%s.lua" % sid)).write_text("\n".join(L) + "\n", encoding="utf-8")
    return archs


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0]))
    only = set(argv[2:])
    cache = S.Cache(argv[1], spec.get("sources", [["x64t.rpf", "country_04"]]))
    cache.ensure()
    ents = S.load_entities(cache)
    txds = txd_index(cache)
    out_dir = RES / "stream" / "frac"
    out_dir.mkdir(parents=True, exist_ok=True)
    ytyp_path = RES / "stream" / (YTYP + ".ytyp")
    keep = []
    if ytyp_path.exists() and only:
        old = try_load_asset(str(ytyp_path))
        keep = list(old.archetypes or [])
    archs_all = []
    for st in spec["structures"]:
        if "frac" not in st or (only and st["id"] not in only):
            continue
        short = st["frac"]["short"]
        for old in list(out_dir.glob("abg_fr_%s_*.ydr" % short)) + list(out_dir.glob("abg_fr_%s_*.ybn" % short)):
            old.unlink()
        keep = [a for a in keep if not str(a.name).startswith("abg_fr_%s_" % short)]
        archs_all += build_structure(st, ents, cache, txds, out_dir)
    save_asset(AssetMapTypes(name=YTYP, archetypes=keep + archs_all), TARGET, RES / "stream", YTYP)
    print("DONE", len(archs_all), "chunks")


if __name__ == "__main__":
    main()
