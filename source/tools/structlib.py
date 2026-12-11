"""Map structures (buildings, bridges) for abg_c4: find a structure's collision in the game's static map collision,
cut it out, and build a separate collision object for it. Runs inside Blender 5.2 (Sollumz libs szio + pymateria;
mathutils for distance queries). Game files are only read; results are written to the resource's stream folder.

How a structure is found: its visual models (map entities from the .ymap files) are loaded in world space; every
collision polygon of the area's static .ybn files that lies on the surface of those models belongs to the structure.
Floors at ground level are kept in the map (they stay as a foundation after a collapse)."""
import copy
import glob
import math
import os
import pickle

import numpy as np
from mathutils import Matrix, Quaternion, Vector as MV
from mathutils.bvhtree import BVHTree
from pymateria.rpf7 import PackFile, PackFileEntryArchive
from szio.gta5 import (AssetBoundComposite, AssetBoundGeometry, BoundPrimitiveType, try_load_asset)

GAME = r"C:\Program Files\Rockstar Games\Grand Theft Auto V Legacy"
TERRAIN_WORDS = ("SAND", "GRASS", "DIRT", "GRAVEL", "CLAY", "MUD", "SOIL", "ROCK", "STONE", "BUSHES", "LEAVES", "TWIGS", "SNOW",
                 "ICE", "WATER", "MARSH", "HAY", "STUBBLE")


# ----------------------------------------------------------------------------- game files
class Cache:
    """Extracts files of map areas into `root` on first use. sources = [(archive, area folder), ...], e.g.
    ("x64t.rpf", "country_04") for the north of the map or ("x64k.rpf", "scentral_01") for South Los Santos."""

    def __init__(self, root, sources=(("x64t.rpf", "country_04"),), game_dlc=None):
        """game_dlc: the newest online pack of the server's game build ("mp2024_01" for 3258, structures.json
        "game_dlc"): the patches and online map packs of that build are laid over the base files (mapfiles.py)."""
        self.root, self.sources, self.game_dlc = root, [tuple(s) for s in sources], game_dlc
        os.makedirs(root, exist_ok=True)

    def _extract(self, want, sources=None):
        for rpf, region in sources or self.sources:
            pf = PackFile.import_rpf(os.path.join(GAME, rpf), rpf)
            for e in pf.entries:
                if not isinstance(e, PackFileEntryArchive) or region not in str(e.path).replace("\\", "/").split("/"):
                    continue
                area = os.path.basename(str(e.path))[:-4]
                for se in e.archive.entries:
                    n = os.path.basename(str(se.path).lower())
                    if want(area, n):
                        d = os.path.join(self.root, area)
                        os.makedirs(d, exist_ok=True)
                        with open(os.path.join(d, n), "wb") as f:
                            se.export(f)

    def _mark(self, rpf, region):
        return os.path.join(self.root, ".base_%s_%s" % (rpf.replace(".", "_"), region))

    def ensure(self):
        """Every ymap, ybn and ytyp of the areas (small); drawables are taken on demand. Adding an area later extracts
        it and drops the entity list, so it is read again with the new area."""
        legacy = os.path.join(self.root, ".base")                  # caches made before areas could be listed
        if os.path.exists(legacy) and not os.path.exists(self._mark("x64t.rpf", "country_04")):
            open(self._mark("x64t.rpf", "country_04"), "w").write("ok")
        new = [s for s in self.sources if not os.path.exists(self._mark(*s))]
        if new:
            self._extract(lambda a, n: n.endswith((".ymap", ".ybn", ".ytyp")), new)
            for s in new:
                open(self._mark(*s), "w").write("ok")
            # (txd_index.pkl too: kept from before an area was added, every model of the new area pointed at a texture
            # set named after itself, which does not exist - the Vinewood bridge's chunks showed no road, 11 Dec)
            for f in ("entities.pkl", "ybn_boxes.pkl", "txd_index.pkl"):
                if os.path.exists(os.path.join(self.root, f)):
                    os.remove(os.path.join(self.root, f))
        if self.game_dlc:
            self.apply_layers(bool(new))

    def apply_layers(self, again=False):
        """Lay the build's patches and online map packs over the extracted base files (once; again after new areas):
        every file of each archive in the order the game mounts them - a same-named file replaces the earlier one
        (the effective version of a collision file or model), renamed ones (hei_id2_14_0.ybn) are added. An online
        pack's .ymap set replaces the area's own: a new hei_x.ymap takes the place of x.ymap (keys.json keeps which
        file stands for which original name, so a later pack's lr_x.ymap replaces hei_x.ymap)."""
        import json
        import mapfiles
        regions = sorted({r for _, r in self.sources})
        mark = os.path.join(self.root, ".layers_%s" % self.game_dlc)
        if os.path.exists(mark) and not again:
            return
        upd = mapfiles.find_update(GAME, self.game_dlc)
        L = mapfiles.layers(GAME, upd, regions)
        kp = os.path.join(self.root, "keys.json")
        keys = json.load(open(kp)) if os.path.exists(kp) else {}
        opened = {}
        n_files = 0
        for lay in L:
            if lay["top"] not in opened:
                # (the archive name keys its encryption: FiveM keeps update.rpf as "update+update.rpf_<hash>")
                opened[lay["top"]] = PackFile.import_rpf(lay["top"], os.path.basename(lay["top"]).split("+")[-1].split(".rpf")[0] + ".rpf")
            e = mapfiles.entry(opened[lay["top"]], lay["inner"])
            if e is None or not isinstance(e, PackFileEntryArchive):
                print("  layer missing:", lay["pack"], lay["inner"])
                continue
            d = os.path.join(self.root, lay["area"])
            os.makedirs(d, exist_ok=True)
            ak = keys.setdefault(lay["area"], {})
            for se in e.archive.entries:
                if isinstance(se, PackFileEntryArchive):
                    continue
                n = os.path.basename(str(se.path)).lower()
                if "." not in n or n.startswith("."):
                    continue
                if lay["meta_replace"] and n.endswith(".ymap"):
                    have = {f: ak.get(f, f) for f in os.listdir(d) if f.endswith(".ymap")}
                    match = [(len(k), f, k) for f, k in have.items() if f != n and (n == k or n.endswith("_" + k))]
                    if match:
                        _, old, k = max(match)
                        os.remove(os.path.join(d, old))
                        ak.pop(old, None)
                        ak[n] = k
                with open(os.path.join(d, n), "wb") as f:
                    se.export(f)
                n_files += 1
            print("  layer %-12s %-24s %s" % (lay["pack"], lay["area"], "(replaces the area's .ymap set)" if lay["meta_replace"] else ""))
        json.dump(keys, open(kp, "w"), indent=0)
        for f in ("entities.pkl", "ybn_boxes.pkl", "txd_index.pkl"):
            if os.path.exists(os.path.join(self.root, f)):
                os.remove(os.path.join(self.root, f))
        open(mark, "w").write("%d layers, %d files, update %s" % (len(L), n_files, os.path.basename(upd[0])))
        print("map layers of %s: %d archives, %d files" % (self.game_dlc, len(L), n_files))

    def drawable(self, name):
        hits = glob.glob(os.path.join(glob.escape(self.root), "*", name + ".ydr"))
        miss = os.path.join(self.root, ".missing")
        known = set(open(miss).read().split()) if os.path.exists(miss) else set()
        if not hits and name not in known:
            self._extract(lambda a, n: n == name + ".ydr")
            hits = glob.glob(os.path.join(glob.escape(self.root), "*", name + ".ydr"))
            if not hits:
                open(miss, "a").write(name + " ")
        return hits[0] if hits else None


# ----------------------------------------------------------------------------- map entities
def load_entities(cache):
    """-> list of dict(name, ymap, pos, q (world rotation, w x y z), sxy, sz, lod, parent, flags, guid)."""
    pk = os.path.join(cache.root, "entities.pkl")
    if os.path.exists(pk):
        return pickle.load(open(pk, "rb"))
    out = []
    for p in sorted(glob.glob(os.path.join(cache.root, "*", "*.ymap"))):
        try:
            a = try_load_asset(p)
        except Exception:
            continue
        if a is None or not hasattr(a, "entities"):
            continue
        for i, e in enumerate(a.entities or []):
            r = e.rotation                      # stored inverted in .ymap files (checked against the props already used)
            out.append(dict(name=str(e.archetype_name).lower(), ymap=os.path.basename(p), index=i, pos=tuple(e.position),
                            q=(float(r[0]), -float(r[1]), -float(r[2]), -float(r[3])), sxy=float(e.scale_xy), sz=float(e.scale_z),
                            lod=float(e.lod_dist), parent=int(e.parent_index), flags=int(e.flags.value), guid=int(e.guid),
                            lod_level=int(e.lod_level.value)))
    pickle.dump(out, open(pk, "wb"))
    return out


def find_entity(ents, name, near=None):
    """The map entity of a model (the nearest to `near`). An online map pack may have renamed it (id2_14_brga is
    hei_id2_14_brga online): then the entity of the renamed model."""
    c = [e for e in ents if e["name"] == name.lower()]
    if not c:
        c = [e for e in ents if e["name"].endswith("_" + name.lower()) and len(e["name"]) - len(name) <= 5]
    if near is not None and c:
        c.sort(key=lambda e: (e["pos"][0] - near[0]) ** 2 + (e["pos"][1] - near[1]) ** 2 + (e["pos"][2] - near[2]) ** 2)
    return c[0] if c else None


def entity_matrix(e):
    q = Quaternion(e["q"])
    m = q.to_matrix().to_4x4()
    m = m @ Matrix.Diagonal((e["sxy"], e["sxy"], e["sz"], 1.0))
    m.translation = MV(e["pos"])
    return m


def heading_of(e):
    w, x, y, z = e["q"]
    return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


# ----------------------------------------------------------------------------- render geometry
def render_tris(ydr_path, M):
    """World triangles (n,3,3) of the highest detail model of a drawable placed with matrix M."""
    d = try_load_asset(ydr_path)
    lods = sorted(d.models.keys(), key=lambda k: int(k))
    tris = []
    for g in (g for m in d.models[lods[0]] for g in m.geometries):
        P = np.asarray(g.vertex_buffer["Position"], dtype=np.float64)
        I = np.asarray(g.index_buffer, dtype=np.int64).reshape(-1, 3)
        tris.append(P[I])
    T = np.concatenate(tris) if tris else np.zeros((0, 3, 3))
    R = np.array(M)[:3, :3]
    t = np.array(M)[:3, 3]
    return T @ R.T + t


def bvh_of(T):
    verts = [tuple(v) for v in T.reshape(-1, 3)]
    polys = [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(T))]
    return BVHTree.FromPolygons(verts, polys, all_triangles=True, epsilon=0.0)


# ----------------------------------------------------------------------------- static collision
def static_files(cache, lo, hi, pad=2.0):
    """ybn files (normal and hi@) whose bounding box overlaps the box lo..hi."""
    out = []
    for p in sorted(glob.glob(os.path.join(cache.root, "*", "*.ybn"))):
        a = try_load_asset(p)
        if a is None:
            continue
        bl, bh = np.array(tuple(a.bb_min)), np.array(tuple(a.bb_max))
        if np.all(bl - pad <= hi) and np.all(bh + pad >= lo):
            out.append(p)
    return out


def child_world(child):
    """(vertices world (n,3), primitives) of a geometry child of a static composite."""
    V = np.array([tuple(v.co) for v in child.geometry_vertices], dtype=np.float64)
    M = np.array(child.composite_transform)
    if M.shape == (4, 4) and not np.allclose(M, np.eye(4)):
        V = V @ M[:3, :3].T + M[:3, 3]
    return V


def is_terrain(material_name):
    return any(w in material_name for w in TERRAIN_WORDS)


def classify(prims, V, bvh, base_z, mat_names, near=0.35, far=0.75):
    """Indices of primitives that lie on the structure's surface (to be cut out of the map)."""
    take = []
    for i, pr in enumerate(prims):
        idx = list(pr.vertices)
        P = V[idx]
        c = P.mean(0)
        if pr.primitive_type == BoundPrimitiveType.TRIANGLE:
            hit = bvh.find_nearest(MV(c))
            if hit[0] is None or hit[3] > near:
                continue
            if max((bvh.find_nearest(MV(p))[3] or 99) for p in P) > far:
                continue
            n = np.cross(P[1] - P[0], P[2] - P[0])
            ln = np.linalg.norm(n)
            if ln < 1e-9:
                continue
            nz = n[2] / ln
            if nz > 0.7 and c[2] < base_z + 0.8:      # floor at ground level: stays as a foundation
                continue
            if is_terrain(mat_names[pr.material.material_index]):
                continue
            take.append(i)
        else:                                          # box / sphere / capsule / cylinder: by its centre
            if is_terrain(mat_names[pr.material.material_index]):
                continue
            r = float(pr.radius or 0.0)
            hit = bvh.find_nearest(MV(c))
            if hit[0] is not None and hit[3] < near + r and c[2] > base_z + 0.5:
                take.append(i)
    return take


def material_names():
    import importlib
    cm = importlib.import_module("bl_ext.user_default.sollumz.ybn.collision_materials")
    return [m.name for m in cm.collisionmats]


def split_geometry(child, keep_idx):
    """Copy of a geometry child that holds only the primitives in keep_idx (vertices re-indexed)."""
    new = copy.deepcopy(child)
    prims = [child.geometry_primitives[i] for i in keep_idx]
    used = sorted({v for pr in prims for v in pr.vertices})
    remap = {o: n for n, o in enumerate(used)}
    new.geometry_vertices = [child.geometry_vertices[o] for o in used]
    out = []
    for pr in prims:
        p2 = copy.copy(pr)
        p2.vertices = [remap[v] for v in pr.vertices]
        out.append(p2)
    new.geometry_primitives = out
    return new


# ----------------------------------------------------------------------------- clipped parts
def clip_mask(T_world, M0inv, st):
    """Triangles (world, (n, 3, 3)) of a "clip" part that lie on the structure: their centre inside the region
    frac.clip = {"s": [a, b], "w": [a, b], "z": [a, b]} of the s/w/z frame (s along frac.axis, local to the structure).
    A long road model crossing a bridge belongs to the bridge only over the bridge."""
    fs = st.get("frac", {})
    reg = fs.get("clip")
    if not reg:
        return np.ones(len(T_world), bool)
    a = np.array([fs.get("axis", [1.0, 0.0])[0], fs.get("axis", [1.0, 0.0])[1], 0.0])
    a /= np.linalg.norm(a)
    w = np.array([-a[1], a[0], 0.0])
    C = T_world.mean(1)
    L = (np.c_[C, np.ones(len(C))] @ np.array(M0inv).T)[:, :3]
    F = np.c_[L @ a, L @ w, L[:, 2]]
    m = np.ones(len(C), bool)
    for k, i in (("s", 0), ("w", 1), ("z", 2)):
        if k in reg:
            m &= (F[:, i] >= reg[k][0]) & (F[:, i] <= reg[k][1])
    return m


def classify_clip(prims, V, bvh, M0inv, st, mat_names, taken, near=0.45):
    """Extra pass for structures with clipped parts (a road over a bridge): collision triangles of the road are
    often long and reach far past the bridge, so the normal test (every corner on the surface) misses them. A
    triangle is taken when any of a few points spread over it lies over the structure (clip region) on the
    surface. Its parts beyond the structure end up in the chunks that never fall (fracbuild.py splits them)."""
    out = []
    w = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1 / 3, 1 / 3, 1 / 3), (.5, .5, 0), (0, .5, .5), (.5, 0, .5),
         (.7, .15, .15), (.15, .7, .15), (.15, .15, .7)]
    W = np.array(w)
    for i, pr in enumerate(prims):
        if i in taken or pr.primitive_type != BoundPrimitiveType.TRIANGLE:
            continue
        if is_terrain(mat_names[pr.material.material_index]):
            continue
        P = V[list(pr.vertices)]
        Q = W @ P
        inside = clip_mask(np.repeat(Q[:, None, :], 3, axis=1), M0inv, st)
        for q, ok in zip(Q, inside):
            if ok:
                h = bvh.find_nearest(MV(q))
                if h[0] is not None and h[3] < near:
                    out.append(i)
                    break
    return out
