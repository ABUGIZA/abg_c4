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
                       RenderBucket, ShaderGroup, ShaderInst, ShaderParameter, save_asset, try_load_asset)
from szio.gta5.drawables import VertexDataType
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
        ydr = cache.drawable(e["name"]) if e else None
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


# ----------------------------------------------------------------------------- broken edges of a bridge (zones)
# A deck that breaks does not leave a clean cut: the edge that stays is ragged, some pieces stay standing out of it,
# some hang down from it, and the reinforcing steel (rebar) of the concrete sticks out of the broken faces, bent.
# "break" settings (frac.break, bridges with bake kind "zones"): band (m into the zone, m out of it) around each zone
# edge with fine cells "cell"; teeth = chance a band cell inside the zone stays (less the deeper in); bite = chance
# a band cell outside the zone falls with it; hang = chance an edge piece of the deck top hangs from the edge;
# rebar = { z = [lo, hi] (local height of the concrete), spacing, len = [min, max], r }.

REBAR_TX = "abg_rebar_d"


def rebar_texture():
    """A small rusty steel texture with ribs (64 x 64 DXT1, all mip levels), embedded in the chunks that carry rebar."""
    import struct
    from szio.gta5.textures import EmbeddedTexture
    from szio.types import DataSource
    rng = np.random.default_rng(11)
    n = 64
    u = np.arange(n)
    rib = 0.72 + 0.28 * (np.abs(((u % 8) - 3.5) / 3.5))           # darker grooves between the ribs, along the bar
    base = np.array([92.0, 58.0, 38.0])
    img = base[None, None, :] * rib[None, :, None] * (0.8 + 0.4 * rng.random((n, n, 1)))
    img[..., :] += (rng.random((n, n, 1)) < 0.08) * np.array([40.0, 18.0, 4.0])   # orange rust flecks
    img = np.clip(img, 0, 255)

    def dxt1(im):
        h, w = im.shape[:2]
        out = bytearray()
        for by in range(0, max(h, 4), 4):
            for bx in range(0, max(w, 4), 4):
                blk = im[by:by + 4, bx:bx + 4].reshape(-1, 3)
                if len(blk) < 16:
                    blk = np.resize(blk, (16, 3))
                lum = blk @ np.array([0.3, 0.59, 0.11])
                c0, c1 = blk[int(lum.argmax())], blk[int(lum.argmin())]

                def p565(c):
                    return (int(c[0]) >> 3) << 11 | (int(c[1]) >> 2) << 5 | (int(c[2]) >> 3)
                a, b = p565(c0), p565(c1)
                if a < b:
                    a, b, c0, c1 = b, a, c1, c0
                pal = [c0, c1, (2 * c0 + c1) / 3, (c0 + 2 * c1) / 3]
                idx = 0
                for i, px in enumerate(blk):
                    k = int(np.argmin([np.sum((px - q) ** 2) for q in pal])) if a != b else 0
                    idx |= k << (2 * i)
                out += struct.pack("<HHI", a, b, idx)
        return bytes(out)
    data, mips, im, w = b"", 0, img, n
    while True:
        data += dxt1(im)
        mips += 1
        if w == 1:
            break
        w //= 2
        im = im.reshape(w, 2, w, 2, 3).mean((1, 3)) if w >= 1 else im
    hdr = bytearray(128)
    hdr[0:4] = b"DDS "
    struct.pack_into("<7I", hdr, 4, 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000, n, n, (n // 4) * (n // 4) * 8, 0, mips)
    struct.pack_into("<2I4s", hdr, 76, 32, 0x4, b"DXT1")
    struct.pack_into("<I", hdr, 108, 0x1000 | 0x400000 | 0x8)
    return EmbeddedTexture(REBAR_TX, n, n, DataSource.create(bytes(hdr) + data, REBAR_TX))


def rebar_shader():
    return ShaderInst("default", "default.sps", RenderBucket.OPAQUE, [
        ShaderParameter("diffusesampler", REBAR_TX), ShaderParameter("matmaterialcolorscale", SB.v4(1, 0, 0, 1)),
        ShaderParameter("hardalphablend", SB.v4(1)), ShaderParameter("usetessellation", SB.v4(0)),
        ShaderParameter("wetnessmultiplier", SB.v4(1)), ShaderParameter("globalanimuv1", SB.v4(0, 1, 0)),
        ShaderParameter("globalanimuv0", SB.v4(1, 0, 0))])


def seg_dist(p, segs):
    d = 1e9
    for a, b in segs:
        ab = b - a
        L = float(ab @ ab)
        t = 0.0 if L < 1e-12 else min(1.0, max(0.0, float((p - a) @ ab) / L))
        d = min(d, float(np.linalg.norm(p - (a + ab * t))))
    return d


def one_bar(p, nvec, rng, rb, scale=1.0, blocker=None):
    """One bar out of a broken face at p (normal nvec out of the chunk): a polyline, or None."""
    lmin, lmax = rb.get("len", [0.3, 1.5])
    down = np.array([0.0, 0.0, -1.0])
    n = nvec + rng.normal(0, 0.12, 3)
    n /= np.linalg.norm(n)
    L = (lmin + (lmax - lmin) * rng.random() ** 1.6) * scale
    if blocker is not None:                           # stop short of a piece that stays beyond the gap
        hit = blocker.ray_cast(MV(tuple(p + n * 0.05)), MV(tuple(n)), L)
        if hit[0] is not None:
            L = max(0.0, hit[3] - 0.08)
        if L < 0.12:
            return None
    L1 = L * (0.3 + 0.5 * rng.random())
    p1 = p + n * L1
    side = np.cross(n, [0.0, 0.0, 1.0])
    side = side / (np.linalg.norm(side) + 1e-9) * rng.normal(0, 0.6)
    bend = np.radians(10 + 75 * rng.random())
    d2 = n * math.cos(bend) + (down + side) / np.linalg.norm(down + side) * math.sin(bend)
    d2 /= np.linalg.norm(d2)
    p2 = p1 + d2 * (L - L1)
    mid = p1 + (n + d2) / np.linalg.norm(n + d2) * 0.04
    return [p - nvec * 0.05, p1 - n * 0.04, mid, p2]


def face_bars(face, sign, rng, rb, step, scale=1.0, blocker=None):
    """Bars out of a solid broken face (solid_faces), on the side whose outward normal is sign * face n."""
    full = face["full"]
    if not full:
        return []
    nvec = face["n"] * sign
    u, v = F.plane_basis(face["n"])
    zlo, zhi = rb.get("z", [-999.0, 999.0])
    sp = rb.get("spacing", 0.3)
    # the steel runs along the deck and across it: it sticks out of the upright broken faces; out of a flat one (a
    # piece broken off the top of another) only a few bars, or they stand up like grass
    flat = abs(float(face["n"][2])) > 0.6
    cnt = rng.poisson(len(full) * step * step / (sp * sp) * (1.0 - rb.get("drop", 0.35)) * (0.12 if flat else 1.0))
    bars = []
    for _ in range(int(cnt)):
        p = full[int(rng.integers(len(full)))] + (u * (rng.random() - 0.5) + v * (rng.random() - 0.5)) * step
        if zlo <= p[2] <= zhi:
            b = one_bar(p, nvec, rng, rb, scale, blocker)
            if b:
                bars.append(b)
    return bars


def rebar_bars(tris, segs, nvec, rng, rb, scale=1.0, blocker=None):
    """Bars sticking out of a broken face (cap triangles, normal nvec out of the chunk): polylines of points."""
    spacing = rb.get("spacing", 0.3)
    lmin, lmax = rb.get("len", [0.3, 1.5])
    zlo, zhi = rb.get("z", [-999.0, 999.0])
    outline = [(np.array(a[:3]), np.array(b[:3])) for a, b, _ in segs]
    bars = []
    down = np.array([0.0, 0.0, -1.0])
    for tri in tris:
        P = np.array(tri)[:, :3]
        area = F.polygon_area(P)
        cnt = rng.poisson(area / (spacing * spacing) * (1.0 - rb.get("drop", 0.35)))
        for _ in range(int(cnt)):
            a, b = rng.random(2)
            if a + b > 1.0:
                a, b = 1.0 - a, 1.0 - b
            p = P[0] + (P[1] - P[0]) * a + (P[2] - P[0]) * b
            if not (zlo <= p[2] <= zhi) or seg_dist(p, outline) < rb.get("cover", 0.07):
                continue
            n = nvec + rng.normal(0, 0.12, 3)
            n /= np.linalg.norm(n)
            L = (lmin + (lmax - lmin) * rng.random() ** 1.6) * scale
            if blocker is not None:                       # stop short of a piece that stays beyond the gap
                hit = blocker.ray_cast(MV(tuple(p + n * 0.05)), MV(tuple(n)), L)
                if hit[0] is not None:
                    L = max(0.0, hit[3] - 0.08)
                if L < 0.12:
                    continue
            L1 = L * (0.3 + 0.5 * rng.random())
            p1 = p + n * L1
            # the rest is bent: mostly down (pulled by what fell), some sideways
            side = np.cross(n, [0.0, 0.0, 1.0])
            side = side / (np.linalg.norm(side) + 1e-9) * rng.normal(0, 0.6)
            bend = np.radians(10 + 75 * rng.random())
            d2 = n * math.cos(bend) + (down + side) / np.linalg.norm(down + side) * math.sin(bend)
            d2 /= np.linalg.norm(d2)
            p2 = p1 + d2 * (L - L1)
            mid = p1 + (n + d2) / np.linalg.norm(n + d2) * 0.04     # rounded bend
            bars.append([p - nvec * 0.05, p1 - n * 0.04, mid, p2])
    return bars


def bar_rows(bars, r, pivot, sides=5):
    """DT_STD vertices + indices of the bars (prisms along the polylines, closed at the free end)."""
    pos, nrm, uv, idx = [], [], [], []
    for pts in bars:
        pts = [np.array(p) for p in pts]
        tang = []
        for i in range(len(pts)):
            a = pts[max(0, i - 1)]
            b = pts[min(len(pts) - 1, i + 1)]
            t = b - a
            tang.append(t / (np.linalg.norm(t) + 1e-9))
        ref = np.array([0.0, 0.0, 1.0]) if abs(tang[0][2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        rings, s = [], 0.0
        for i, (p, t) in enumerate(zip(pts, tang)):
            if i:
                s += float(np.linalg.norm(p - pts[i - 1]))
            u = np.cross(t, ref)
            if np.linalg.norm(u) < 0.2:                   # bent towards the carried frame: take another reference
                u = np.cross(t, [0.0, 0.0, 1.0] if abs(t[2]) < 0.9 else [1.0, 0.0, 0.0])
            u /= np.linalg.norm(u) + 1e-9
            v = np.cross(t, u)
            ref = np.cross(u, t)                          # parallel transport, no quarter-turn per ring
            ring = []
            for k in range(sides + 1):
                ang = 2 * math.pi * k / sides
                dvec = u * math.cos(ang) + v * math.sin(ang)
                ring.append(len(pos))
                pos.append(p + dvec * r - pivot)
                nrm.append(dvec)
                uv.append((s / 0.12, k / sides))
            rings.append(ring)
        for ra, rb_ in zip(rings, rings[1:]):
            for k in range(sides):
                idx += [ra[k], rb_[k + 1], rb_[k], ra[k], ra[k + 1], rb_[k + 1]]
        tip = len(pos)                                    # the cut end
        pos.append(pts[-1] + tang[-1] * r * 0.3 - pivot)
        nrm.append(tang[-1])
        uv.append((s / 0.12 + 0.5, 0.5))
        last = rings[-1]
        for k in range(sides):
            idx += [last[k], last[k + 1], tip]
    if not pos:
        return None
    vb = np.zeros(len(pos), SB.DT_STD)
    vb["Position"] = np.array(pos)
    vb["Normal"] = np.array(nrm)
    vb["Colour0"] = 255
    vb["TexCoord0"] = np.array(uv)
    return vb, np.array(idx, np.uint32)


def solid_inside(bvh, p):
    """Is p inside the structure's body? The game's models are shells (a deck is its top and its underside, nothing
    between): straight up the first surface must face up and straight down the first one must face down."""
    up = bvh.ray_cast(MV(tuple(p)), MV((0.0, 0.0, 1.0)), 40.0)
    if up[0] is None or up[1].z < 0.2:
        return False
    dn = bvh.ray_cast(MV(tuple(p)), MV((0.0, 0.0, -1.0)), 40.0)
    return dn[0] is not None and dn[1].z < -0.2


def solid_faces(seeds, kd, pairs, bvh, rng, step=0.5, amp=0.09):
    """The broken faces between neighbouring chunks, where they cut through the structure's body: for each pair (k, j)
    the Voronoi face between their seeds is sampled on a grid, kept where it lies inside the body (solid_inside), its
    edge found by bisection, and its surface made rough (broken concrete). Returns {(k, j): face} for k < j with
    face = dict(n (normal from k to j), tris (corner positions, wound to face +n), full (points well inside, for rebar))."""
    out = {}
    # broken concrete is angular, not wavy: a little of a short wave and a random offset per point (the same point
    # on both sides of a face, so the two pieces still fit together)
    waves = [(rng.normal(0, 1, 3), rng.uniform(0, 2 * math.pi)) for _ in range(2)]
    for wv in waves:
        wv[0][:] = wv[0] / np.linalg.norm(wv[0]) * 6.0

    def rough(p):
        h = zlib.crc32(np.round(p, 3).astype(np.float32).tobytes()) / 4294967295.0
        wave = sum(abs(math.sin(float(d @ p) + ph)) for d, ph in waves) - 1.0
        return amp * (0.45 * wave + 1.1 * (h - 0.5))
    for k, j in pairs:
        sk, sj = seeds[k], seeds[j]
        n = sj - sk
        dist = float(np.linalg.norm(n))
        if dist < 1e-6:
            continue
        n = n / dist
        m = (sk + sj) / 2
        u, v = F.plane_basis(n)
        R = dist * 2.0 + 4.0
        poly = [m + (u * a + v * b) * R for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        tags = [frozenset()] * 4
        planes = []
        for (_, i, _) in kd.find_range(MV(tuple(sk)), dist + 2 * R):
            if i in (k, j):
                continue
            nv = seeds[i] - sk
            ln = np.linalg.norm(nv)
            if ln < 1e-9:
                continue
            nv = nv / ln
            d = float(nv @ ((seeds[i] + sk) / 2))
            planes.append((nv, d))
            poly, tags = F.clip_polygon(poly, tags, nv, d, i)
            if len(poly) < 3:
                break
        if len(poly) < 3:
            continue
        P = np.array(poly)
        P2 = np.c_[(P - m) @ u, (P - m) @ v]

        def in_poly(x, y):
            for a in range(len(P2)):
                b = (a + 1) % len(P2)
                if (P2[b][0] - P2[a][0]) * (y - P2[a][1]) - (P2[b][1] - P2[a][1]) * (x - P2[a][0]) < -1e-9:
                    return False
            return True
        if (P2[1][0] - P2[0][0]) * (P2[2][1] - P2[0][1]) - (P2[1][1] - P2[0][1]) * (P2[2][0] - P2[0][0]) < 0:
            P2 = P2[::-1]
        lo, hi = P2.min(0), P2.max(0)
        nu = int(math.ceil((hi[0] - lo[0]) / step)) + 1
        nv_ = int(math.ceil((hi[1] - lo[1]) / step)) + 1
        if nu * nv_ > 40000:
            continue
        xs = lo[0] + np.arange(nu) * (hi[0] - lo[0]) / max(1, nu - 1)
        ys = lo[1] + np.arange(nv_) * (hi[1] - lo[1]) / max(1, nv_ - 1)

        def world(x, y):
            return m + u * x + v * y

        def ok(x, y):
            return in_poly(x, y) and solid_inside(bvh, world(x, y))
        G = np.zeros((nu, nv_), bool)
        for a in range(nu):
            for b in range(nv_):
                G[a, b] = ok(xs[a], ys[b])
        if G.sum() < 2:
            continue

        def snap(pa, pb):                              # pa inside, pb outside: the edge between them
            for _ in range(6):
                c = ((pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2)
                if ok(*c):
                    pa = c
                else:
                    pb = c
            return pa
        tris2, edge_pts = [], set()
        for a in range(nu - 1):
            for b in range(nv_ - 1):
                cs = [(a, b), (a + 1, b), (a + 1, b + 1), (a, b + 1)]
                ins = [G[c] for c in cs]
                if not any(ins):
                    continue
                pts = []
                for q in range(4):
                    c0, c1 = cs[q], cs[(q + 1) % 4]
                    p0 = (xs[c0[0]], ys[c0[1]])
                    p1 = (xs[c1[0]], ys[c1[1]])
                    if ins[q]:
                        pts.append(p0)
                    if ins[q] != ins[(q + 1) % 4]:
                        e = snap(p0, p1) if ins[q] else snap(p1, p0)
                        edge_pts.add(e)
                        pts.append(e)
                for t in range(1, len(pts) - 1):
                    tris2.append((pts[0], pts[t], pts[t + 1]))
        if not tris2:
            continue
        # rough surface, flat at the edge (so it meets the cut surfaces of the model)
        full = []
        for a in range(1, nu - 1):
            for b in range(1, nv_ - 1):
                if G[a - 1:a + 2, b - 1:b + 2].all():
                    full.append(world(xs[a], ys[b]))

        def disp(p2):
            w = world(*p2)
            if p2 in edge_pts:
                return w
            a = int(round((p2[0] - lo[0]) / ((hi[0] - lo[0]) / max(1, nu - 1) or 1)))
            b = int(round((p2[1] - lo[1]) / ((hi[1] - lo[1]) / max(1, nv_ - 1) or 1)))
            inner = 0 < a < nu - 1 and 0 < b < nv_ - 1 and G[a - 1:a + 2, b - 1:b + 2].all()
            return w + n * rough(w) * (1.0 if inner else 0.6)
        cache_ = {}

        def D(p2):
            if p2 not in cache_:
                cache_[p2] = disp(p2)
            return cache_[p2]
        tris = []
        for t in tris2:
            A, B, C = D(t[0]), D(t[1]), D(t[2])
            if np.dot(np.cross(B - A, C - A), n) < 0:   # wound to face +n (from k towards j)
                B, C = C, B
            tris.append((A, B, C))
        out[(k, j)] = dict(n=n, tris=tris, full=[f + n * rough(f) for f in full])
    return out


def break_plan(st, fs, seeds, fixed, sreg, rsegs, csegs, rng):
    """Which seed falls with which zone (0 = stays) and which hang from the edge, for a bridge in zones."""
    bk = fs.get("bake", {})
    ns = len(seeds)
    zone_of = np.zeros(ns, int)
    hang = np.zeros(ns, bool)
    if bk.get("kind") != "zones":
        return None, hang
    B = F.frame_of(fs.get("axis", [1.0, 0.0]))
    Sf = seeds @ B.T
    zones = bk["zones"]
    for k in range(ns):
        if fixed[k]:
            continue
        for zi, (s0, s1) in enumerate(zones):
            if s0 <= Sf[k, 0] < s1:
                zone_of[k] = zi + 1
    br = fs.get("break")
    if not br:
        return zone_of, hang
    wi, wo = br.get("band", [3.0, 1.6])
    edges = []                                          # (s of the edge, zone number, +1 = zone on the right)
    for zi, (s0, s1) in enumerate(zones):
        edges += [(s0, zi + 1, 1), (s1, zi + 1, -1)]
    teeth = set()
    for k in range(ns):
        if sreg[k] > -2:
            continue                                    # only the cells of the break bands
        for e, zn, side in edges:
            d = (Sf[k, 0] - e) * side                   # > 0 inside the zone
            if 0 <= d < wi and zone_of[k] == zn and rng.random() < br.get("teeth", 0.5) * (1 - d / wi) ** 1.2:
                teeth.add(k)
            elif -wo < d < 0 and zone_of[k] == 0 and rng.random() < br.get("bite", 0.25) * (1 + d / wo) ** 1.5:
                zone_of[k] = zn
    adj = [set(rsegs[k]) | set(csegs[k]) for k in range(ns)]
    # a piece that stays must hold on to what stays (else it would hang in the air): grow from the standing part
    stay = {k for k in range(ns) if zone_of[k] == 0}
    todo = list(stay)
    while todo:
        k = todo.pop()
        for j in adj[k]:
            if j in teeth and j not in stay:
                stay.add(j)
                todo.append(j)
    kept = 0
    for k in teeth:
        if k in stay:
            zone_of[k] = 0
            kept += 1
    # pieces of the deck next to what stays hang down from it ("hang_z": local height range of the deck)
    hz = br.get("hang_z", br.get("z", [-999.0, 999.0]))
    for k in range(ns):
        if zone_of[k] and sreg[k] <= -2 and hz[0] <= Sf[k, 2] <= hz[1] \
                and any(zone_of[j] == 0 for j in adj[k]) and rng.random() < br.get("hang", 0.3):
            hang[k] = True
    print("  break edges: %d band cells, %d stay as teeth (%d tried), %d hang" % (
        int((sreg <= -2).sum()), kept, len(teeth), int(hang.sum())))
    return zone_of, hang


def band_regions(fs):
    """The break bands around every zone edge (fraclib.make_seeds seeds them with fine cells)."""
    br, bk = fs.get("break"), fs.get("bake", {})
    if not br or bk.get("kind") != "zones":
        return []
    wi, wo = br.get("band", [3.0, 1.6])
    z = br.get("z", [-6.0, 999.0])
    out = []
    for s0, s1 in bk["zones"]:
        for lo_, hi_ in ((s0 - wo, s0 + wi), (s1 - wi, s1 + wo)):
            b = {"s": [lo_, hi_], "z": z, "cell": br["cell"]}
            if "near_m" in br:
                b["near_m"] = br["near_m"]
            out.append(b)
    return out


GTXD_RPF = ("x64g.rpf", "levels/gta5/generic/gtxd.rpf")   # the map's shared texture sets and their parent table


def game_gtxd(cache, names=()):
    """The map's texture parents: {child: parent} (lower case) from gtxd.ymt in levels/gta5/generic/gtxd.rpf.
    gtxd.ymt and the shared sets named in `names` (e.g. hollywoodrd, globalroads) are extracted into <cache>/_gtxd."""
    d = os.path.join(cache.root, "_gtxd")
    need = {n for n in {"gtxd.ymt"} | {t + ".ytd" for t in names} if not os.path.exists(os.path.join(d, n))}
    if need:
        from pymateria.rpf7 import PackFile, PackFileEntryArchive
        os.makedirs(d, exist_ok=True)
        pf = PackFile.import_rpf(os.path.join(S.GAME, GTXD_RPF[0]), GTXD_RPF[0])
        for e in pf.entries:
            if isinstance(e, PackFileEntryArchive) and str(e.path).replace("\\", "/").lower() == GTXD_RPF[1]:
                for se in e.archive.entries:
                    n = os.path.basename(str(se.path)).lower()
                    if n in need:
                        with open(os.path.join(d, n), "wb") as f:
                            se.export(f)
    import re as _re
    import struct as _st
    b = open(os.path.join(d, "gtxd.ymt"), "rb").read()
    par, cur = {}, None
    # RBF: <item><parent>text</parent><child>text</child></item>; parent and child are elements 3 and 4
    for m in _re.finditer(rb"([\x03\x04])\x00(?:\x06\x00parent|\x05\x00child)?\x00{6}\xfd\xff(....)", b, _re.S):
        n = _st.unpack("<i", m.group(2))[0]
        txt = b[m.end():m.end() + n].rstrip(b"\0").decode("latin-1").lower()
        if m.group(1) == b"\x03":
            cur = txt
        elif cur is not None:
            par[txt], cur = cur, None
    return par


def txd_chain(par, t):
    out = [t.lower()]
    while out[-1] in par and par[out[-1]] not in out:
        out.append(par[out[-1]])
    return out


def ytd_textures(cache, t):
    """{lower name: texture} of a game texture set: a map area's (extracted with the area) or a shared one (_gtxd)."""
    ps = glob.glob(os.path.join(cache.root, "*", t + ".ytd"))
    if not ps:
        game_gtxd(cache, [t])
        ps = glob.glob(os.path.join(cache.root, "_gtxd", t + ".ytd"))
    if not ps:
        cache._extract(lambda a, n: n == t + ".ytd")
        ps = glob.glob(os.path.join(cache.root, "*", t + ".ytd"))
    if not ps:
        return None
    a = try_load_asset(ps[0])
    return {str(k).lower(): v for k, v in (a.textures if a is not None else {}).items()}


def own_texture_set(fs, short, slots, cache, out_dir):
    """frac.own_txd = {"parent": map texture set, "merge": [other texture sets]}: one texture set of the structure's
    own (abg_fr_<short>_tx.ytd) whose parent is "parent" (gtxd.meta, written here), holding the textures that the
    "merge" sets and their own parents give and the parent's chain does not. Every chunk is then one model: an
    archetype names one texture set, and the other sets of a chunk needed extra models (the steel bridge: 674 extra
    models on 1137 chunks). The chains come from the game's gtxd.ymt, e.g. hw1_10 -> hwblockfwymp -> hollywoodrd."""
    ot = fs.get("own_txd")
    if not ot:
        return None
    own = "abg_fr_%s_tx" % short
    parent = ot["parent"].lower()
    merge = [t.lower() for t in ot.get("merge", [])]
    want, embedded = set(), {}
    for sl in slots:
        if str(sl["txd"]).lower() in merge + [parent]:
            names = {str(p.value).lower() for p in sl["shader"].parameters if isinstance(p.value, str) and p.value}
            emb = {str(k).lower(): v for k, v in (sl["emb"] or {}).items()}
            want |= names - set(emb)
            # the model's own (embedded) textures go into the set once, at their size, instead of a 512 px copy in
            # every chunk (Vinewood: 114 MB of chunks, most of it copies of three textures)
            embedded.update({k: v for k, v in emb.items() if k in names})
            sl["txd"], sl["emb"] = own, None
    par = game_gtxd(cache)
    up = txd_chain(par, parent)                       # found through the parent: not copied
    sets = []
    for t in merge:
        sets += [c for c in txd_chain(par, t) if c not in up and c not in sets]
    tex = {}
    for t in sets:
        tx = ytd_textures(cache, t)
        if tx is None:
            print("  own txd: no %s.ytd in the game files" % t)
            continue
        for k, v in tx.items():
            if k in want and k not in tex:
                tex[k] = v
    clash = sorted(k for k in embedded if k in tex)
    tex.update(embedded)                              # a model's own texture wins over a set's one of the same name
    save_asset(AssetTextureDictionary_(tex), TARGET, out_dir, own)
    seen = set(tex)
    for t in up:
        seen |= set(ytd_textures(cache, t) or {})
    gp = RES / "gtxd.meta"                            # the resource's parent table: other structures' entries are kept
    items = {}
    if gp.exists():
        import re as _re
        for m in _re.finditer(r"<parent>(\w+)</parent>\s*<child>(\w+)</child>", gp.read_text(encoding="utf-8")):
            items[m.group(2)] = m.group(1)
    items[own] = ot["parent"]
    body = "".join("    <Item>\n      <parent>%s</parent>\n      <child>%s</child>\n    </Item>\n" % (p, c) for c, p in sorted(items.items()))
    gp.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!-- generated by source/tools/fracbuild.py: each bridge\'s own '
                  'texture set (stream/frac/abg_fr_*_tx.ytd) and the map texture set it takes the rest from -->\n'
                  "<CMapParentTxds>\n  <txdRelationships>\n%s  </txdRelationships>\n</CMapParentTxds>\n" % body, encoding="utf-8")
    left = sorted({str(sl["txd"]) for sl in slots} - {own})
    print("  own txd %s: %d textures (%d were embedded in the models%s) from %s; parent chain %s; not found anywhere: %s; "
          "other sets left: %s" % (own, len(tex), len(embedded), (", same name as a set's: %s" % clash) if clash else "",
                                   sets, " -> ".join(up), sorted(want - seen) or "none", left or "none"))
    return own


def AssetTextureDictionary_(tex):
    from szio.gta5.textures import AssetTextureDictionary
    return AssetTextureDictionary(textures=tex)


def zone_info(st, fs, ents, parts, main_e, M0inv, chunks, ctris):
    """A bridge in zones: (zones, props). zones: its axis, deck height and width (local) and the zones' s ranges - the
    client turns off the roads and walking paths over a fallen zone and wakes up the cars and people left in the air
    there. props: loose map props standing on a falling zone (street lamps, electric boxes, cones) with the chunk under
    each: hidden when it falls, a copy rides that chunk down (San Andreas Ave kept 14 lamps standing over the gap, 11 Dec)."""
    bake = fs.get("bake", {})
    if bake.get("kind") != "zones":
        return None, []
    ax = np.array([fs["axis"][0], fs["axis"][1], 0.0])
    ax /= np.linalg.norm(ax)
    wv = np.array([-ax[1], ax[0], 0.0])
    zones = [tuple(z) for z in bake["zones"]]
    half = float((st.get("gap_take") or {}).get("w") or abs(fs.get("clip", {}).get("w", [-15.0, 15.0])[1]))
    # deck: area-weighted median height of the upward faces of the collision over the zones, near the middle
    C = ctris.mean(1) if len(ctris) else np.zeros((0, 3))
    N = np.cross(ctris[:, 1] - ctris[:, 0], ctris[:, 2] - ctris[:, 0]) if len(ctris) else np.zeros((0, 3))
    A = np.linalg.norm(N, axis=1) / 2 if len(ctris) else np.zeros(0)
    up = (N[:, 2] / np.maximum(2 * A, 1e-9) > 0.85) if len(ctris) else np.zeros(0, bool)
    sv, ww = C @ ax, C @ wv
    inz = np.zeros(len(C), bool)
    for s0, s1 in zones:
        inz |= (sv >= s0) & (sv <= s1)
    m = up & inz & (np.abs(ww) <= half * 0.7)
    if m.sum() == 0:
        raise SystemExit("%s: no deck faces in its zones" % st["id"])
    o = np.argsort(C[m, 2])
    cw = np.cumsum(A[m][o])
    deck = float(C[m, 2][o][np.searchsorted(cw, cw[-1] / 2)])
    info = dict(axis=ax, deck=deck, width=2 * half, zones=zones)
    # loose props on the zones
    taken = {(e["name"], e["guid"]) for e, _ in parts}
    qs_inv = Quaternion(main_e["q"]).inverted()
    props = []
    for e in ents:
        if not e["name"].startswith("prop_") or (e["name"], e["guid"]) in taken or e["lod_level"] in (1, 2, 3, 4, 6):
            continue
        L = (np.array(M0inv) @ np.r_[e["pos"], 1.0])[:3]
        s, w, z = float(L @ ax), float(L @ wv), float(L[2])
        if abs(w) > half + 1.5 or not (deck - 2.0 <= z <= deck + 10.0):
            continue
        if not any(s0 + 0.3 <= s <= s1 - 0.3 for s0, s1 in zones):
            continue
        best, bz = None, -1e9
        for i, c in enumerate(chunks):
            if not c.get("zone"):
                continue
            lo, hi = c["c"] + c["lo"], c["c"] + c["hi"]
            if lo[0] - 0.3 <= L[0] <= hi[0] + 0.3 and lo[1] - 0.3 <= L[1] <= hi[1] + 0.3 and hi[2] <= z + 1.5 and hi[2] > bz:
                best, bz = i, hi[2]
        if best is None:
            d = [(np.hypot(*(c["c"][:2] - L[:2])), i) for i, c in enumerate(chunks) if c.get("zone") and c["c"][2] < z + 1.0]
            if not d:
                continue
            best = min(d)[1]
        q = qs_inv @ Quaternion(e["q"])
        props.append((e["name"], L, (q.x, q.y, q.z, q.w), best + 1))
    print("  zones: deck %.2f, width %.1f; %d loose props ride the falling chunks %s" % (
        deck, 2 * half, len(props), sorted({p[0] for p in props})))
    return info, props


def build_structure(st, ents, cache, txds, out_dir):
    sid, fs = st["id"], dict(st["frac"])
    fs["bands"] = band_regions(fs)
    short = fs["short"]
    parts, main_e, M0inv, base_z, clip = structure_parts(st, ents, cache)
    base_local = float((np.array(M0inv) @ np.array([0.0, 0.0, base_z, 1.0]))[2] + np.array(M0inv)[2, 0] * 0)  # rotation is about z
    base_local = base_z - main_e["pos"][2]
    slots = render_slots(parts, M0inv, txds, st, clip)
    remainders = [x for x in slots if x.get("remainder")]
    slots = [x for x in slots if not x.get("remainder")]
    own_texture_set(fs, short, slots, cache, out_dir)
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
    zone_of, hang = break_plan(st, fs, seeds, fixed, sreg, rsegs, csegs, rng)
    rb = (fs.get("break") or {}).get("rebar")
    blocker, rebar_tex, hinges = None, None, {}
    if zone_of is not None and rb:
        from mathutils.bvhtree import BVHTree
        V, Fc = [], []
        for k2 in range(ns):
            if zone_of[k2] == 0:
                for si, R in rpolys[k2]:
                    for tri in fan(list(R)):
                        Fc.append((len(V), len(V) + 1, len(V) + 2))
                        V += [tuple(x[:3]) for x in tri]
        blocker = BVHTree.FromPolygons(V, Fc) if Fc else None
        rebar_tex = rebar_texture()
    # solid broken faces between the chunks (the game's models are hollow shells; a cut through them showed paper-thin
    # edges): between what falls and what stays, and between falling pieces (they tumble), not inside what stays
    faces, fstep = {}, (fs.get("break") or {}).get("face_step", 0.5)
    if zone_of is not None and fs.get("break") and fs["break"].get("solid", True):
        pairs = set()
        for k2 in range(ns):
            for j2 in set(rsegs[k2]) | set(csegs[k2]):
                if k2 < j2 and g[k2] != g[j2] and (zone_of[k2] or zone_of[j2]):
                    pairs.add((k2, j2))
        faces = solid_faces(seeds, kd, sorted(pairs), bvh, np.random.default_rng(zlib.crc32((sid + "faces").encode())), fstep)
        print("  solid broken faces: %d of %d neighbour pairs, %d triangles" % (len(faces), len(pairs), sum(len(f["tris"]) for f in faces.values())))
    face_of = {}
    for (a2, b2), f in faces.items():
        face_of.setdefault(a2, []).append((b2, f, 1.0))
        face_of.setdefault(b2, []).append((a2, f, -1.0))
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
        if faces:
            caps = []                             # the solid faces below close the cuts instead
        for j, (nvec, tris, segs) in caps:
            area = sum(F.polygon_area(np.array(t)) for t in tris)
            cap_area[(k, g[j])] = max(cap_area.get((k, g[j]), 0.0), area)
            cnt = {}
            prefer = fs.get("cap_parts", [])
            for a, b, si in segs:
                # a broken face shows the structure's concrete, not the road surface or a decal laid on it
                w = 2 if slots[si]["opaque"] else 0.01
                if slots[si]["name"] in prefer:
                    w *= 6
                cnt[si] = cnt.get(si, 0) + w
            si = max(cnt, key=cnt.get)
            seg_rows = [a for a, b, s2 in segs if s2 == si] + [b for a, b, s2 in segs if s2 == si]
            u, v = F.plane_basis(nvec)
            for tri in tris:
                by_slot.setdefault(si, []).append(cap_rows(slots[si], tri, nvec, u, v, seg_rows, uvs))
        # solid broken faces of this chunk, drawn with its concrete (cap_parts) or else its main opaque surface
        bars, fill_rows, fill_si = [], [], None
        if faces and by_slot:
            prefer = fs.get("cap_parts", [])
            opq = [si for si in by_slot if slots[si]["opaque"]] or list(by_slot)
            si = max(opq, key=lambda x: (slots[x]["name"] in prefer, len(by_slot[x])))
            base_rows = [r for t in by_slot[si][:200] for r in t]
            fill_si = si
            for m in mem:
                for j, f, sign in face_of.get(m, []):
                    if g[j] == k:
                        continue
                    u, v = F.plane_basis(f["n"])
                    for A, B, C in f["tris"]:
                        tri = (A, B, C) if sign > 0 else (A, C, B)
                        nt = np.cross(tri[1] - tri[0], tri[2] - tri[0])
                        ln = np.linalg.norm(nt)
                        if ln < 1e-9:
                            continue
                        fill_rows.append(cap_rows(slots[si], tri, nt / ln, u, v, base_rows, uvs))
                    zk, zj = zone_of[m], zone_of[j]
                    if rebar_tex is not None and (zk == 0) != (zj == 0):
                        bars += face_bars(f, sign, rng, rb, fstep, 1.0 if zk == 0 else rb.get("fall_scale", 0.45),
                                          blocker if zk == 0 else None)
                    if zk and zj == 0 and hang[m] and k not in hinges and f["tris"]:
                        Pt = np.array([p for t in f["tris"] for p in t])
                        top = Pt[Pt[:, 2] > Pt[:, 2].max() - 0.3]
                        out_ = -f["n"] * sign                    # from what stays towards the hanging piece
                        ax = np.cross(out_, [0.0, 0.0, 1.0])
                        if np.linalg.norm(ax) > 0.3:
                            hinges[k] = dict(pivot=top.mean(0).tolist(), axis=(ax / np.linalg.norm(ax)).tolist(), out=out_.tolist())
        # rebar out of the faces this chunk breaks off along (staying edge: long bars; a falling piece: short ones),
        # and where a hanging piece is held: along the top of its face towards what stays
        if rebar_tex is not None:
            zk = zone_of[k]
            for j, (nvec, tris, segs) in caps:
                zj = zone_of[j]
                if (zk == 0) == (zj == 0):
                    continue                      # only faces between what stays and what falls
                scale = 1.0 if zk == 0 else rb.get("fall_scale", 0.45)
                bars += rebar_bars(tris, segs, nvec, rng, rb, scale, blocker if zk == 0 else None)
                if zk and hang[k] and k not in hinges:
                    P = np.array([p[:3] for t in tris for p in t])
                    top = P[P[:, 2] > P[:, 2].max() - 0.3]
                    ax = np.cross(-nvec, [0.0, 0.0, 1.0])
                    if np.linalg.norm(ax) > 0.3:
                        hinges[k] = dict(pivot=top.mean(0).tolist(), axis=(ax / np.linalg.norm(ax)).tolist(), out=(-nvec).tolist())
        # back faces for the opaque surfaces (thin walls seen from inside a tumbling chunk)
        for si in list(by_slot):
            if slots[si]["opaque"] and fs.get("backfaces", True):
                n0 = len(by_slot[si])
                by_slot[si] += [flip(t, slots[si]["lay"]) for t in by_slot[si][:n0]]
        if fill_rows:                             # (the solid faces close the piece: no back faces for them)
            by_slot[fill_si] += fill_rows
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
        # drawable(s): an archetype has one texture set, so the geometry of each other texture set of the chunk (the road
        # on a bridge chunk, its decals) is an extra model without collision, placed and moved with the chunk.
        # (With one model per chunk the road lost its textures: a flat beige deck with dark patches, seen 11 Dec.)
        groups = {}
        for si, L in by_slot.items():
            groups.setdefault(slots[si]["txd"], []).append(si)
        order = sorted(groups, key=lambda t: -sum(len(by_slot[si]) for si in groups[t]))
        extras = []

        def drawable_of(dname, sis, with_bars):
            shaders, skey, geoms, emb, mask = [], {}, [], {}, 0
            for si in sis:
                s = slots[si]
                if s["shader_key"] not in skey:
                    skey[s["shader_key"]] = len(shaders)
                    shaders.append(s["shader"])
                if s["emb"]:
                    emb.update(used_embedded(s["shader"], s["emb"]))
                mask |= s["mask"]
                rows = [r for t in by_slot[si] for r in t]
                for vb, ib in build_geometry(s, rows, pivot):
                    geoms.append(Geometry(s["vdt"], vb, ib, np.zeros(0, np.uint32), skey[s["shader_key"]]))
            br_ = bar_rows(bars, rb.get("r", 0.022), pivot) if (with_bars and bars) else None
            if br_ is not None:
                shaders.append(rebar_shader())
                emb[REBAR_TX] = rebar_tex
                geoms.append(Geometry(VertexDataType.DEFAULT, br_[0], br_[1], np.zeros(0, np.uint32), len(shaders) - 1))
                mask |= 1
            if not geoms:
                return SB.tiny_drawable(dname)
            d = AssetDrawable()
            d.name = dname
            d.shader_group = ShaderGroup(shaders, emb)
            d.models = {LodLevel.HIGH: [Model(0, geoms, mask or 255, False, 0, 0)]}
            d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
            return d
        d = drawable_of(name, groups[order[0]] if order else [], True)
        # collision embedded in the model: the chunk is a frozen object moved along its baked fall (kinematic), like
        # the structures' collision objects. (GTA's own physics does not run on such custom props: tried in game with
        # the Dynamic flag and with the collision in a separate .ybn - the object stays static.)
        bounds = make_bounds(ct, cm, pivot, tmpl_mat)
        d.bounds = bounds
        save_asset(d, TARGET, out_dir, name)
        Pl = P - pivot
        lo, hi = Pl.min(0), Pl.max(0)
        txd = order[0] if order else SB.TXD
        # physics dictionary = the chunk's own name when it has collision: with the field empty the game never loads the
        # collision inside the .ydr (seen in game 7 Dec 2026: the standing rest of a bridge let the player fall through)
        archs.append(Archetype(name, ArchetypeType.BASE, 0, float(fs.get("lod", 400.0)), 0, 60.0, txd, "", "",
                               name if bounds is not None else "",
                               Vector(tuple(lo)), Vector(tuple(hi)), Vector(tuple((lo + hi) / 2)),
                               float(np.linalg.norm(hi - lo) / 2), name, ArchetypeAssetType.DRAWABLE, []))
        for xi, t in enumerate(order[1:]):
            xname = "%s_t%d" % (name, xi + 1)
            dx = drawable_of(xname, groups[t], False)
            dx.bounds = None
            save_asset(dx, TARGET, out_dir, xname)
            extras.append(xname)
            archs.append(Archetype(xname, ArchetypeType.BASE, 0, float(fs.get("lod", 400.0)), 0, 60.0, t, "", "", "",
                                   Vector(tuple(lo)), Vector(tuple(hi)), Vector(tuple((lo + hi) / 2)),
                                   float(np.linalg.norm(hi - lo) / 2), xname, ArchetypeAssetType.DRAWABLE, []))
        grounded = float(P[:, 2].min()) < base_local + fs.get("ground", 0.6)
        mass = vol * fs.get("density", 2400.0) * fs.get("fill", 0.4)
        zone = int(zone_of[k]) if zone_of is not None else None
        chunks.append(dict(k=k, name=name, c=pivot, m=mass, fixed=bool(fixed[k]) or zone == 0, ground=grounded,
                           r=float(np.linalg.norm(hi - lo) / 2), lo=lo, hi=hi, tris=sum(len(L) for L in by_slot.values()),
                           ctris=len(ct), collision=bounds is not None, zone=zone, bars=len(bars),
                           hinge=hinges.get(k) if zone else None, extras=extras))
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
                           lo=lo, hi=hi, tris=sum(len(r["tris"]) for r in group), ctris=0, collision=False,
                           zone=0 if zone_of is not None else None))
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
         "-- Chunks of %s: { model, centre (local to the structure), mass kg, flags (1 fixed, 2 on the ground, 4 hangs from the" % sid,
         "-- edge), radius, zone it falls with (bridges; 0 = stays), { extra models: its other texture sets, no collision } }",
         "-- contacts: pairs of chunk numbers that share a cut face (the support graph) and the face's area (m2).",
         "ABG_FRAC = ABG_FRAC or {}",
         "ABG_FRAC.%s = {" % sid,
         "    chunks = {"]
    for c in chunks:
        zf = ", %d" % (c.get("zone") or 0)
        if c.get("extras"):
            zf += ", { %s }" % ", ".join("`%s`" % x for x in c["extras"])
        L.append("        { `%s`, %s, %.0f, %d, %.2f%s }," % (c["name"], lua_v(c["c"]), c["m"], (1 if c["fixed"] else 0) + (2 if c["ground"] else 0)
                                                            + (4 if c.get("hinge") else 0), c["r"], zf))
    L.append("    },")
    L.append("    contacts = {")
    for a, b, ar in edges:
        L.append("        { %d, %d, %.1f }," % (a, b, ar))
    L.append("    },")
    zinfo, zprops = zone_info(st, fs, ents, parts, main_e, M0inv, chunks, ctris)
    if zinfo:
        L.append("    -- a bridge in zones: axis, deck height and width (local), the zones' ranges along the axis; loose props on")
        L.append("    -- them: { model, place (local), rotation (local, x y z w), chunk it rides }")
        L.append("    zones = { axis = %s, deck = %.3f, width = %.1f, list = { %s } }," % (
            lua_v(zinfo["axis"]), zinfo["deck"], zinfo["width"], ", ".join("{ %.2f, %.2f }" % z for z in zinfo["zones"])))
        L.append("    props = {")
        for name, p, q, ci in zprops:
            L.append("        { `%s`, %s, { %.6f, %.6f, %.6f, %.6f }, %d }," % (name, lua_v(p), q[0], q[1], q[2], q[3], ci))
        L.append("    },")
    L.append("}")
    (RES / "shared" / "frac").mkdir(parents=True, exist_ok=True)
    (RES / "shared" / "frac" / ("%s.lua" % sid)).write_text("\n".join(L) + "\n", encoding="utf-8")
    # where the hanging pieces are held (fracbake.py swings them down there instead of letting them fall)
    meta = {c["name"]: c["hinge"] for c in chunks if c.get("hinge")}
    (Path(cache.root) / ("frac_hinges_%s.json" % sid)).write_text(json.dumps(meta), encoding="utf-8")
    print("  rebar: %d bars on %d chunks; %d chunks with extra texture-set models" % (
        sum(c.get("bars", 0) for c in chunks), sum(1 for c in chunks if c.get("bars")), sum(1 for c in chunks if c.get("extras"))))
    return archs


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0]))
    only = set(argv[2:])
    cache = S.Cache(argv[1], spec.get("sources", [["x64t.rpf", "country_04"]]), spec.get("game_dlc"))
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
        for old in [q for e in ("ydr", "ybn", "ytd") for q in out_dir.glob("abg_fr_%s_*.%s" % (short, e))]:
            old.unlink()
        keep = [a for a in keep if not str(a.name).startswith("abg_fr_%s_" % short)]
        archs_all += build_structure(st, ents, cache, txds, out_dir)
    save_asset(AssetMapTypes(name=YTYP, archetypes=keep + archs_all), TARGET, RES / "stream", YTYP)
    print("DONE", len(archs_all), "chunks")


if __name__ == "__main__":
    main()
