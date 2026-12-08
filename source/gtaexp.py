"""Small GTA V drawable writer for abg_c4 (Blender 5.2 + Sollumz szio). Taken from abg_safehouse/source/build.py so that
this resource builds on its own. A model is a list of pieces: dict(group, mat, P, Nn, UV|None, uvrot, uvoff)."""
import json
import math
import os

import numpy as np
from mathutils import Vector as MV
from mathutils.bvhtree import BVHTree
from szio.gta5 import (Archetype, ArchetypeAssetType, ArchetypeType, AssetDrawable, AssetMapTypes, Geometry, LodLevel, Model,
                       RenderBucket, ShaderGroup, ShaderInst, ShaderParameter, save_asset)
from szio.gta5.drawables import Light, LightFlashiness, LightType, VertexDataType
from szio.gta5.textures import EmbeddedTexture
from szio.types import DataSource, Vector

import prop_mats as mats

TEX = {}          # texture name -> (w, h, bytes)


# ----------------------------------------------------------------------------- textures / shaders
def load_textures(cache):
    index = json.load(open(os.path.join(cache, "index.json")))
    for name, (w, h) in index.items():
        TEX[name] = (w, h, open(os.path.join(cache, name + ".dds"), "rb").read())


def emb(name):
    w, h, data = TEX[name]
    return EmbeddedTexture(name, w, h, DataSource.create(data, name + ".dds"))


def v4(*a):
    a = list(a) + [0.0] * (4 - len(a))
    return Vector(tuple(float(x) for x in a))


def shader_for(mat):
    """-> (ShaderInst, [embedded texture names], has_tangent, white_vertex_colour)"""
    m = mats.M[mat]
    k = m["kind"]
    anim = [ShaderParameter("globalanimuv1", v4(0, 1, 0)), ShaderParameter("globalanimuv0", v4(1, 0, 0))]
    if k == "pbr":
        d, n, s = f"abg_{mat}_d", f"abg_{mat}_n", f"abg_{mat}_s"
        if False:
            d, n, s = "abg_trowel_d", "abg_trowel_n", "abg_trowel_s"
        return ShaderInst("normal_spec", "normal_spec.sps", RenderBucket.OPAQUE, [
            ShaderParameter("diffusesampler", d), ShaderParameter("bumpsampler", n), ShaderParameter("specsampler", s),
            ShaderParameter("hardalphablend", v4(1)), ShaderParameter("usetessellation", v4(0)), ShaderParameter("wetnessmultiplier", v4(1)),
            ShaderParameter("bumpiness", v4(m["bump"])), ShaderParameter("specmapintmask", v4(1, 0, 0)),
            ShaderParameter("specularintensitymult", v4(m["si"])), ShaderParameter("specularfalloffmult", v4(m["sf"])),
            ShaderParameter("specularfresnel", v4(m["fr"]))]), ([] if m.get("shared") else [d, n, s]), True, False
    if k in ("flat", "img"):
        d = f"abg_{mat}_d"
        return ShaderInst("default", "default.sps", RenderBucket.OPAQUE, [
            ShaderParameter("diffusesampler", d), ShaderParameter("matmaterialcolorscale", v4(1, 0, 0, 1)), ShaderParameter("hardalphablend", v4(1)),
            ShaderParameter("usetessellation", v4(0)), ShaderParameter("wetnessmultiplier", v4(1))] + anim), [d], False, False
    if k in ("em", "emimg"):
        d = m.get("tex") or f"abg_{mat}_d"
        return ShaderInst("emissive", "emissive.sps", RenderBucket.OPAQUE, [
            ShaderParameter("diffusesampler", d), ShaderParameter("matmaterialcolorscale", v4(1, 0, 0, 1)), ShaderParameter("hardalphablend", v4(1)),
            ShaderParameter("usetessellation", v4(0)), ShaderParameter("emissivemultiplier", v4(m["mult"]))] + anim), ([] if m.get("shared") else [d]), False, True
    if k == "glass":
        return ShaderInst("glass_env", "glass_env.sps", RenderBucket.ALPHA, [
            ShaderParameter("diffusesampler", "abg_glass_d"), ShaderParameter("bumpsampler", "abg_glass_n"), ShaderParameter("specsampler", "abg_glass_s"),
            ShaderParameter("usetessellation", v4(0)), ShaderParameter("bumpiness", v4(1)), ShaderParameter("specmapintmask", v4(1, 0, 0)),
            ShaderParameter("specularintensitymult", v4(1.2)), ShaderParameter("specularfalloffmult", v4(180)), ShaderParameter("specularfresnel", v4(0.95))] + anim), \
            ["abg_glass_d", "abg_glass_n", "abg_glass_s"], True, True
    raise ValueError(k)


# ----------------------------------------------------------------------------- ambient occlusion
def hemi_dirs(n=14):
    out = []
    for i in range(n):
        u = (i + 0.5) / n
        r, phi = math.sqrt(u), i * 2.399963
        out.append((r * math.cos(phi), r * math.sin(phi), math.sqrt(max(0.0, 1.0 - u))))
    return np.array(out)


DIRS = hemi_dirs()


def make_bvh(pieces):
    P = np.concatenate([p["P"] for p in pieces if mats.M[p["mat"]]["kind"] != "glass"])
    verts = [MV(v) for v in P.tolist()]
    tris = [(i, i + 1, i + 2) for i in range(0, len(verts), 3)]
    return BVHTree.FromPolygons(verts, tris, all_triangles=True)


AO_DIST = 0.06


def bake_ao(P, N, bvh, maxd=AO_DIST, strength=0.9):
    key = np.round(np.hstack([P * 5000.0, N * 6.0])).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    Pu, Nu = P[first], N[first]
    # tangent frames
    a = np.where(np.abs(Nu[:, [2]]) < 0.9, np.array([[0.0, 0.0, 1.0]]), np.array([[1.0, 0.0, 0.0]]))
    t1 = np.cross(a, Nu)
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True) + 1e-12
    t2 = np.cross(Nu, t1)
    D = DIRS[None, :, 0, None] * t1[:, None, :] + DIRS[None, :, 1, None] * t2[:, None, :] + DIRS[None, :, 2, None] * Nu[:, None, :]
    O = Pu + Nu * 0.0012
    occ = np.zeros(len(Pu))
    cast = bvh.ray_cast
    nd = len(DIRS)
    Ol, Dl = O.tolist(), D.tolist()
    for i in range(len(Ol)):
        o, acc = Ol[i], 0.0
        for d in Dl[i]:
            hit = cast(o, d, maxd)
            if hit[0] is not None:
                n = hit[1]
                if d[0] * n[0] + d[1] * n[1] + d[2] * n[2] > 0.0:
                    continue          # hit a back face: the ray started inside a trim piece that touches this surface
                acc += 1.0 - hit[3] / maxd
        occ[i] = acc / nd
    ao = np.clip(1.0 - strength * occ * 1.25, 0.28, 1.0)
    return ao[inv]


# ----------------------------------------------------------------------------- geometry
DT_TAN = np.dtype([("Position", "<f4", (3,)), ("Normal", "<f4", (3,)), ("Colour0", "u1", (4,)), ("TexCoord0", "<f4", (2,)), ("Tangent", "<f4", (4,))])
DT_STD = np.dtype([("Position", "<f4", (3,)), ("Normal", "<f4", (3,)), ("Colour0", "u1", (4,)), ("TexCoord0", "<f4", (2,))])


def box_uv(P, tile, uvrot):
    tri = P.reshape(-1, 3, 3)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ax = np.repeat(np.argmax(np.abs(fn), axis=1), 3)
    ua = np.choose(ax, [1, 0, 0])
    va = np.choose(ax, [2, 2, 1])
    if uvrot:
        ua, va = va, ua
    idx = np.arange(len(P))
    return np.stack([P[idx, ua] / tile, -P[idx, va] / tile], 1)


def tangents(P, N, UV):
    tri, uv = P.reshape(-1, 3, 3), UV.reshape(-1, 3, 2)
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    det = np.where(np.abs(det) < 1e-12, 1e-12, det)
    T = (e1 * d2[:, [1]] - e2 * d1[:, [1]]) / det[:, None]
    Bt = (e2 * d1[:, [0]] - e1 * d2[:, [0]]) / det[:, None]
    T, Bt = np.repeat(T, 3, axis=0), np.repeat(Bt, 3, axis=0)
    t = T - N * np.sum(N * T, axis=1, keepdims=True)
    ln = np.linalg.norm(t, axis=1, keepdims=True)
    bad = ln[:, 0] < 1e-9
    t = np.where(bad[:, None], np.cross(N, np.array([[0.0, 0.0, 1.0]])) + 1e-6, t / np.where(ln < 1e-9, 1.0, ln))
    w = np.where(np.sum(np.cross(N, t) * Bt, axis=1) < 0, -1.0, 1.0)
    return np.hstack([t, w[:, None]])


def make_drawable(name, pieces, lights, amb, bvh):
    by_mat = {}
    for p in pieces:
        by_mat.setdefault(p["mat"], []).append(p)
    shaders, textures, geoms, allpos = [], {}, [], []
    for mat in sorted(by_mat):
        m = mats.M[mat]
        sh, texs, has_tan, white = shader_for(mat)
        si = len(shaders)
        shaders.append(sh)
        for t in texs:
            textures[t] = emb(t)
        Ps, Ns, UVs = [], [], []
        for p in by_mat[mat]:
            Ps.append(p["P"])
            Ns.append(p["Nn"])
            UVs.append(p["UV"] if p["UV"] is not None else box_uv(p["P"] + p["uvoff"][None, :], m["tile"], p["uvrot"]))
        P, N, UV = np.concatenate(Ps), np.concatenate(Ns), np.concatenate(UVs)
        N = N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
        if white:
            col = np.full((len(P), 4), 255.0)
        else:
            ao = bake_ao(P, N, bvh) if (bvh is not None and m.get("ao", True)) else np.ones(len(P))
            col = np.stack([255.0 * amb[0] * ao, 255.0 * amb[1] * ao, np.zeros(len(P)), np.full(len(P), 255.0)], 1)
        cols = [P, N, UV, col]
        if has_tan:
            cols.append(tangents(P, N, UV))
        rec = np.hstack(cols)
        allpos.append(P)
        step = 60000
        for s0 in range(0, len(rec), step):
            chunk = rec[s0:s0 + step]
            uq, inv = np.unique(np.round(chunk, 5), axis=0, return_inverse=True)
            vb = np.zeros(len(uq), DT_TAN if has_tan else DT_STD)
            vb["Position"], vb["Normal"], vb["TexCoord0"] = uq[:, 0:3], uq[:, 3:6], uq[:, 6:8]
            vb["Colour0"] = np.clip(uq[:, 8:12] + 0.5, 0, 255).astype(np.uint8)
            if has_tan:
                vb["Tangent"] = uq[:, 12:16]
            geoms.append(Geometry(VertexDataType.DEFAULT, vb, inv.reshape(-1).astype(np.uint32), np.zeros(0, np.uint32), si))
    d = AssetDrawable()
    d.name = name
    d.shader_group = ShaderGroup(shaders, textures)
    d.models = {LodLevel.HIGH: [Model(0, geoms, 255, False, 0, 0)]}
    d.lod_thresholds = {LodLevel.HIGH: 9998.0, LodLevel.MEDIUM: 9998.0, LodLevel.LOW: 9998.0, LodLevel.VERYLOW: 9998.0}
    if lights:
        d.lights = [make_light(l, i) for i, l in enumerate(lights)]
    pos = np.concatenate(allpos)
    return d, pos.min(0).astype(float), pos.max(0).astype(float), sum(len(g.index_buffer) if hasattr(g, "index_buffer") else 0 for g in geoms)


def make_light(l, i):
    """l: dict(pos, rgb, intensity, falloff). Small point light, no shadows, all hours."""
    return Light(LightType.POINT, Vector(tuple(l["pos"])), Vector((0.0, 0.0, -1.0)), Vector((1.0, 0.0, 0.0)),
                 Vector((1.0, 1.0, 1.0)), tuple(int(c) for c in l["rgb"]), LightFlashiness.CONSTANT, l["intensity"], 0,
                 16777215, 0, 0, (i * 37 + 11) % 256, l["falloff"], 8.0, Vector((0.0, 0.0, -1.0)), 1.0,
                 0.0, 1.0, (255, 255, 255), 0.0, 1.0, 0.0, 0.0, 0.1, "", 0, 0, 0, 0, 0.01, 0, 0.0, 0.0)


def arch(name, lo, hi, lod, txd=""):
    c = (lo + hi) / 2
    return Archetype(name, ArchetypeType.BASE, 32, lod, 0, lod, txd, "", "", "", Vector(tuple(lo)), Vector(tuple(hi)),
                     Vector(tuple(c)), float(np.linalg.norm(hi - lo) / 2), name, ArchetypeAssetType.DRAWABLE, [])
