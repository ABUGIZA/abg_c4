"""Bake the fall of a fractured structure's chunks with Blender's rigid body physics (Bullet), so every player sees the
same fall and the chunks keep their collision in the game (they are moved along the baked tracks).

    blender -b --python fracbake.py -- <structures.json> <cache dir> [structure ids...]

Needs fracbuild.py's output (stream/frac/*.ydr, shared/frac/<id>.lua). For every structure with frac.bake:
  * the ground around it is the game's own static collision (the structure's own polygons are already cut out of it);
  * chunks marked fixed (abutments, piers) stay and are colliders, so are the ground and (for buildings) the floor;
  * every scenario is simulated at 30 frames a second until everything rests: gravity, chunk against chunk, chunk
    against the ground; chunks near the blast get a push away from it;
  * client/frac/<id>.lua gets the tracks (time, position, rotation; keys only where the motion bends) and
    shared/frac/<id>_bake.lua what the server needs to pick a scenario.
bake kinds:
  zones    a bridge deck: "zones" = [[s0, s1], ...] along frac.axis; a device drops the zone(s) it is in, the rest stays
  collapse a building: "dirs" = which way it may go (c = straight down, +x -x +y -y); the ground floor on that side is
           blown out, everything else is held together by joints that break under load, so it gives way and tips
  tip      a tower: "dirs" = number of directions; its legs on that side are blown out and it falls over"""
import json
import math
import os
import re
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector as MV
from szio.gta5 import AssetBoundComposite, AssetBoundGeometry, try_load_asset

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import structbuild as SB  # noqa: E402
import structlib as S  # noqa: E402

RES = SB.RES
FPS = 30


def read_chunks(sid):
    txt = (RES / "shared" / "frac" / ("%s.lua" % sid)).read_text()
    ch = []
    # { `model`, vec3(centre), mass, flags, radius[, zone[, { `extra models` }]] }
    for m in re.finditer(r"\{ `(\w+)`, vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\), (\d+), (\d+), ([\d.]+)(?:, (\d+))?(?:, \{[^}]*\})? \}", txt):
        ch.append(dict(name=m.group(1), c=np.array([float(m.group(i)) for i in (2, 3, 4)]), m=float(m.group(5)),
                       flags=int(m.group(6)), r=float(m.group(7)), zone=None if m.group(8) is None else int(m.group(8))))
    contacts = [(int(a) - 1, int(b) - 1, float(c)) for a, b, c in re.findall(r"\{ (\d+), (\d+), ([\d.]+) \}", txt)]
    return ch, contacts


def chunk_points(name):
    d = try_load_asset(str(RES / "stream" / "frac" / (name + ".ydr")))
    pts = []
    for m in d.models[min(d.models.keys(), key=int)]:
        for g in m.geometries:
            pts.append(np.asarray(g.vertex_buffer["Position"], dtype=np.float64))
    if d.bounds:
        for k in d.bounds.children:
            pts.append(np.array([tuple(v.co) for v in k.geometry_vertices]))
    return np.concatenate(pts) if pts else np.zeros((0, 3))


def ground_tris(st, cache, M0inv, lo, hi, pad=25.0):
    """Static collision triangles of the map around the structure, in its local space."""
    index = SB.bound_files_index(cache)
    M0 = np.array(M0inv.inverted())
    corners = np.array([[x, y, z, 1.0] for x in (lo[0] - pad, hi[0] + pad) for y in (lo[1] - pad, hi[1] + pad) for z in (lo[2] - 30, hi[2] + 5)])
    W = (corners @ M0.T)[:, :3]
    wlo, whi = W.min(0), W.max(0)
    trimmed = {p.name: p for p in (RES / "stream" / "struct").glob("*.ybn")}
    Minv = np.array(M0inv)
    out = []
    for f in SB.files_near(index, wlo, whi):
        path = str(trimmed.get(os.path.basename(f), f))
        a = try_load_asset(path)
        kids = a.children if isinstance(a, AssetBoundComposite) else [a]
        for k in kids:
            if not isinstance(k, AssetBoundGeometry):
                continue
            V = S.child_world(k)
            for pr in k.geometry_primitives:
                if len(pr.vertices) != 3:
                    continue
                T = V[list(pr.vertices)]
                c = T.mean(0)
                if np.all(c >= wlo) and np.all(c <= whi):
                    out.append((np.c_[T, np.ones(3)] @ Minv.T)[:, :3])
    print("  ground: %d triangles" % len(out))
    return np.array(out)


def clip_below(bm, z):
    """Cut a convex hull (bmesh) flat at height z: what lies below is cut away and the cut is closed.
    (Raising the low corners to z instead can move them outside the piece, into its neighbour: the Sandy house
    pieces started inside each other and were thrown out at 25 m/s.)"""
    zs = [v.co.z for v in bm.verts]
    if not zs or min(zs) >= z:
        return
    if max(zs) < z + 0.1:                             # (almost) all of it below: keep a thin slab at the top
        z = max(zs) - 0.1
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-5,
                           plane_co=MV((0.0, 0.0, z)), plane_no=MV((0.0, 0.0, 1.0)), clear_inner=True)
    pts = [v.co.copy() for v in bm.verts]
    bm.clear()
    for p in pts:
        bm.verts.new(p)
    bmesh.ops.convex_hull(bm, input=list(bm.verts))
    for v in [v for v in bm.verts if not v.link_faces]:
        bm.verts.remove(v)


def clip_mesh(me, z):
    bm = bmesh.new()
    bm.from_mesh(me)
    clip_below(bm, z)
    bm.to_mesh(me)
    bm.free()
    me.update()


def hull_mesh(name, pts, shrink, zmin=None):
    bm = bmesh.new()
    cen = pts.mean(0)
    for p in pts:
        bm.verts.new(MV(tuple(cen + (p - cen) * shrink)))
    bmesh.ops.convex_hull(bm, input=list(bm.verts))
    for v in [v for v in bm.verts if not v.link_faces]:
        bm.verts.remove(v)
    if zmin is not None:
        clip_below(bm, zmin)                          # foundations below the ground: the chunk sits on the floor
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def tri_mesh(name, T):
    V = T.reshape(-1, 3)
    F = [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(T))]
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in V], [], F)
    me.validate()
    return me


def rb_add(objs, kind):
    sc = bpy.context.scene
    for o in objs:
        with bpy.context.temp_override(scene=sc, object=o, active_object=o, selected_objects=[o], view_layer=bpy.context.view_layer):
            bpy.ops.rigidbody.object_add(type=kind)


def frame_dir(spec):
    a = np.array([spec["axis"][0], spec["axis"][1], 0.0]) if "axis" in spec else np.array([1.0, 0.0, 0.0])
    return a / np.linalg.norm(a)


def hull_planes(me):
    """Outward planes (normals N, offsets D) of a convex hull mesh, whatever way its faces are wound."""
    V = np.array([v.co for v in me.vertices])
    m = V.mean(0)
    # sliver faces (zero area) have a meaningless normal: their plane cut through the hull and a ground triangle
    # inside a Sandy house wall counted as outside (it stayed in the ground and threw the wall out at 10 m/s)
    good = [p for p in me.polygons if p.area > 1e-4] or list(me.polygons)
    N = np.array([p.normal for p in good])
    C = np.array([p.center for p in good])
    sgn = np.where(np.einsum("ij,ij->i", N, C - m) < 0, -1.0, 1.0)
    N = N * sgn[:, None]
    return N, np.einsum("ij,ij->i", N, C)


def simulate(chunks, hulls, ground, active, blast, opts):
    """Run one scenario. active: chunk indices that move; blast: (point, radius, speed) or None.
    Returns {chunk index: [(t, pos, quat_wxyz), ...]}, duration, impacts."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    n_frames = int(opts.get("seconds", 12) * FPS)
    with bpy.context.temp_override(scene=sc):
        bpy.ops.rigidbody.world_add()
    rw = sc.rigidbody_world
    rw.substeps_per_frame = opts.get("substeps", 12)
    rw.solver_iterations = opts.get("iterations", 20)
    rw.point_cache.frame_start = 1
    rw.point_cache.frame_end = n_frames
    col = sc.collection
    hulls = hulls()                   # meshes made after the scene reset (it wipes them)
    from mathutils.bvhtree import BVHTree

    def hull_bvh(i):
        me = hulls[i]
        V = [tuple(np.array(v.co) + chunks[i]["c"]) for v in me.vertices]
        return BVHTree.FromPolygons(V, [tuple(p.vertices) for p in me.polygons])
    # fixed chunks with mass 0 are the rest of a clipped road model: no collision of their own (the map has it)
    part = [i for i, c in enumerate(chunks) if i in active or ((c["flags"] & 1) and c["m"] > 0)]
    bv = {i: hull_bvh(i) for i in part}
    # ground triangles a moving chunk already overlaps at rest (where it sits on a bank or a wall) would throw it
    # away at the first step: they are left out, and a floor at the lowest ground catches anything below them
    gbvh = BVHTree.FromPolygons([tuple(v) for v in ground.reshape(-1, 3)], [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(len(ground))])
    # a building stands on sloping ground: its lowest pieces reach under the terrain on the uphill side, and a piece
    # that starts inside the ground is thrown out at 40 m/s (seen in the taco shop bake). The underside of such a
    # piece's physics hull is cut flat at the ground under it (the visible chunk is unchanged).
    # a piece whose centre is below the ground under it (the church's entrance steps) is part of that ground: it
    # stays where it is, solid for the others. Simulated, it fell into the gap its own ground left and was wedged out
    # at 25 m/s.
    embedded = set()
    if True:                          # buildings cut their hulls flat; any piece lying in the ground stays
        cut = 0
        for i in sorted(active):
            if not bv[i].overlap(gbvh):
                continue
            me, c = hulls[i], chunks[i]["c"]
            gz = []
            for v in me.vertices:
                hit = gbvh.ray_cast(MV((v.co.x + c[0], v.co.y + c[1], c[2])), MV((0.0, 0.0, -1.0)), 80.0)
                if hit[0] is not None:
                    gz.append(hit[0].z)
            if not gz:
                continue
            # clear of the ground by more than the two collision margins (0.02 + 0.01): a piece starting within them
            # is pushed out by the solver at several m/s (a Sandy house wall at 7 m/s, which threw its neighbours)
            zc = max(gz) + 0.08
            if zc >= c[2] - 0.15:
                embedded.add(i)
            elif opts.get("keep_ground"):
                clip_mesh(me, zc - c[2])
                bv[i] = hull_bvh(i)
                cut += 1
        active = set(active) - embedded
        print("    %d hulls cut flat at the ground, %d pieces stay (part of the ground)" % (cut, len(embedded)))
    drop = set()
    for i in active:
        for _, gi in bv[i].overlap(gbvh):
            drop.add(gi)
    # ground triangles lying wholly inside a hull cross none of its faces, so the overlap test misses them; the
    # physics does not (a kerb inside the bottom piece of a wall)
    gc = ground.mean(1)
    for i in active:
        me, c = hulls[i], chunks[i]["c"]
        near = np.where(np.linalg.norm(gc - c, axis=1) < chunks[i]["r"] + 3.0)[0]
        if len(near) == 0 or len(me.polygons) == 0:
            continue
        N, D = hull_planes(me)
        P = ground[near].reshape(-1, 3) - c                    # corners, relative to the chunk centre
        inside = np.all(P @ N.T - D < -0.01, axis=1).reshape(-1, 3).any(1)
        drop.update(int(k) for k in near[inside])
    keep = np.array([k for k in range(len(ground)) if k not in drop], dtype=np.int64)
    gl = ground[keep]
    # the catch floor goes under the lowest ground and under the structure's own lowest point (a foundation below
    # the street started inside it and was thrown out)
    zmin = float(ground[:, :, 2].min())
    for i in part:
        if hulls[i].vertices:
            zmin = min(zmin, min(v.co.z for v in hulls[i].vertices) + float(chunks[i]["c"][2]) - 0.05)
    c0 = ground.reshape(-1, 3).mean(0)
    big = 400.0
    floor = np.array([[[c0[0] - big, c0[1] - big, zmin], [c0[0] + big, c0[1] - big, zmin], [c0[0] + big, c0[1] + big, zmin]],
                      [[c0[0] - big, c0[1] - big, zmin], [c0[0] + big, c0[1] + big, zmin], [c0[0] - big, c0[1] + big, zmin]]])
    ground = np.concatenate([gl, floor])
    def hull_inside(a, b):
        """Is a corner of hull a inside hull b? (one hull within another crosses none of its faces)"""
        mb = hulls[b]
        if not mb.polygons or not hulls[a].vertices:
            return False
        N, D = hull_planes(mb)
        P = np.array([v.co for v in hulls[a].vertices]) + chunks[a]["c"] - chunks[b]["c"]
        return bool(np.any(np.all(P @ N.T - D < -0.01, axis=1)))

    # pairs of chunks whose (shrunk) hulls overlap at rest ignore each other (a joint without limits)
    overl = set()
    for a in part:
        for b in part:
            if a < b and (a in active or b in active) and np.linalg.norm(chunks[a]["c"] - chunks[b]["c"]) < chunks[a]["r"] + chunks[b]["r"]:
                if bv[a].overlap(bv[b]) or hull_inside(a, b) or hull_inside(b, a):
                    overl.add((a, b))
    print("    %d ground triangles left out, %d overlapping chunk pairs" % (len(drop), len(overl)))
    if opts.get("debug_pairs"):
        print("    DBG embedded", sorted(i + 1 for i in embedded), "pairs", sorted((a + 1, b + 1) for a, b in overl))
    gme = tri_mesh("ground", ground)
    g = bpy.data.objects.new("ground", gme)
    col.objects.link(g)
    rb_add([g], "PASSIVE")
    g.rigid_body.collision_shape = "MESH"
    g.rigid_body.friction = 1.0
    g.rigid_body.restitution = 0.05
    g.rigid_body.use_margin = True
    g.rigid_body.collision_margin = 0.01         # (default 0.04: pieces resting near the ground started inside it)
    objs = {}
    rng = np.random.default_rng(7)
    # the blast is a force: the same push throws light pieces (a house wall: 3 t) ten times faster than the deck of
    # the canal bridge (42 t) it was tuned on. It is scaled by the typical mass of what moves, and slivers get a
    # minimum mass so a small piece next to the device is not shot away.
    mov = [chunks[i]["m"] for i in active if chunks[i]["m"] > 0]
    m_med = float(np.median(mov)) if mov else 42000.0
    m_min = max(50.0, 0.5 * m_med)
    for i, c in enumerate(chunks):
        moving = i in active
        if not moving and i not in embedded and (not (c["flags"] & 1) or c["m"] <= 0) and not opts.get("static_others", False):
            continue
        o = bpy.data.objects.new(c["name"], hulls[i])
        o.location = MV(tuple(c["c"]))
        o.rotation_mode = "QUATERNION"
        col.objects.link(o)
        rb_add([o], "ACTIVE" if moving else "PASSIVE")
        rb = o.rigid_body
        rb.collision_shape = "CONVEX_HULL"
        rb.mass = max(m_min, c["m"]) if moving else max(50.0, c["m"])
        rb.friction = 0.9
        rb.restitution = 0.08
        rb.linear_damping = 0.1
        rb.angular_damping = 0.3
        rb.use_margin = True
        rb.collision_margin = 0.02
        objs[i] = o
    # the blast: a short radial push from the device (a force field for the first frames)
    if blast is not None:
        bp, br, bs = blast
        with bpy.context.temp_override(scene=sc, view_layer=bpy.context.view_layer, collection=col):
            bpy.ops.object.effector_add(type="FORCE", location=tuple(bp))
        fe = bpy.context.view_layer.objects.active or [o for o in sc.objects if o.field and o.field.type == "FORCE"][-1]
        fe.field.shape = "POINT"
        fe.field.falloff_type = "SPHERE"
        fe.field.use_max_distance = True
        fe.field.distance_max = br
        fe.field.falloff_power = 0.0         # the same push everywhere inside the radius (no spike at the device)
        fe.field.flow = 0.0
        # measured in Blender (source/tools: a 1 t block, uniform field): speed = strength / (mass * 300), whatever the
        # distance. bs is the speed (m/s) a piece of typical mass inside the radius gets; heavier ones less.
        strength = bs * m_med * 300.0
        print("    blast %.2g: %.1f m/s for %.0f kg within %.1f m" % (strength, bs, m_med, br))
        for fr, val in ((1, strength), (opts.get("blast_frames", 4), strength), (opts.get("blast_frames", 4) + 1, 0.0)):
            fe.field.strength = val
            fe.field.keyframe_insert("strength", frame=fr)
    # pieces hanging from a broken edge: held on a hinge at the top of the face they broke along (the rebar there),
    # they swing down until the limit (how far the bent steel lets them) instead of falling
    for i, h in (opts.get("hinges") or {}).items():
        if i not in objs:
            continue
        piv = MV(tuple(np.array(h["pivot"]) + np.array(h["out"]) * 0.12 - np.array([0.0, 0.0, 0.08])))
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=0.1)
        ame = bpy.data.meshes.new("anchor%d" % i)
        bm.to_mesh(ame)
        bm.free()
        anc = bpy.data.objects.new("anchor%d" % i, ame)
        anc.location = piv
        col.objects.link(anc)
        rb_add([anc], "PASSIVE")
        anc.rigid_body.collision_collections = [k == 19 for k in range(20)]   # touches nothing
        e = bpy.data.objects.new("h%d" % i, None)
        e.location = piv
        e.rotation_mode = "QUATERNION"
        e.rotation_quaternion = MV(tuple(h["axis"])).to_track_quat("Z", "Y")
        col.objects.link(e)
        with bpy.context.temp_override(scene=sc, object=e, active_object=e, selected_objects=[e], view_layer=bpy.context.view_layer):
            bpy.ops.rigidbody.constraint_add(type="HINGE")
        rc = e.rigid_body_constraint
        rc.object1, rc.object2 = objs[i], anc
        rc.use_limit_ang_z = True
        lim = math.radians(h.get("max", 60.0))
        rc.limit_ang_z_lower, rc.limit_ang_z_upper = -lim, lim
        rc.disable_collisions = True
        objs[i].rigid_body.angular_damping = 0.7
        # its lower edge turns into the edge it hangs from (crushed concrete): they ignore each other
        for j in list(objs):
            if j != i and j not in active and np.linalg.norm(chunks[i]["c"] - chunks[j]["c"]) < chunks[i]["r"] + chunks[j]["r"] + 0.5:
                overl.add((min(i, j), max(i, j)))
    for a, b in overl:
        if a not in objs or b not in objs:
            continue
        e = bpy.data.objects.new("n%d_%d" % (a, b), None)
        col.objects.link(e)
        with bpy.context.temp_override(scene=sc, object=e, active_object=e, selected_objects=[e], view_layer=bpy.context.view_layer):
            bpy.ops.rigidbody.constraint_add(type="GENERIC")
        rc = e.rigid_body_constraint
        rc.object1, rc.object2 = objs[a], objs[b]
        rc.disable_collisions = True
    # joints that break under load (buildings: the structure holds together until it is overloaded)
    for a, b, area in opts.get("joints", []):
        if a not in objs or b not in objs:
            continue
        e = bpy.data.objects.new("j%d_%d" % (a, b), None)
        e.location = (objs[a].location + objs[b].location) / 2
        col.objects.link(e)
        with bpy.context.temp_override(scene=sc, object=e, active_object=e, selected_objects=[e], view_layer=bpy.context.view_layer):
            bpy.ops.rigidbody.constraint_add(type="FIXED")
        rc = e.rigid_body_constraint
        rc.object1, rc.object2 = objs[a], objs[b]
        rc.use_breaking = True
        rc.breaking_threshold = opts.get("joint_strength", 4000.0) * area
        rc.disable_collisions = True
    dg = bpy.context.evaluated_depsgraph_get()
    rec = {i: [] for i in active if i in objs}
    still = 0
    last = {}
    impacts, vz_prev, hit = [], {}, set()
    frames = 0
    for f in range(1, n_frames + 1):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        moved = 0.0
        for i in rec:
            mw = objs[i].evaluated_get(dg).matrix_world
            p = np.array(mw.translation)
            q = mw.to_quaternion()
            rec[i].append((f / FPS, p, np.array([q.w, q.x, q.y, q.z])))
            if i in last:
                dv = p - last[i]
                moved = max(moved, float(np.linalg.norm(dv)))
                vz = dv[2] * FPS
                if i not in hit and i in vz_prev and vz_prev[i] < -3.0 and vz > vz_prev[i] + 2.5:
                    hit.add(i)
                    impacts.append((f / FPS, p.copy()))
                vz_prev[i] = vz
            last[i] = p
        frames = f
        if f == 6 and opts.get("debug", True):
            sp = [float(np.linalg.norm(rec[i][-1][1] - rec[i][-2][1]) * FPS) for i in rec if len(rec[i]) > 1]
            print("    speeds at 0.2 s: %s" % " ".join("%.1f" % v for v in sorted(sp, reverse=True)[:10]))
        if f > 45:
            still = still + 1 if moved < 0.004 else 0
            if still >= FPS:
                break
    dur = frames / FPS
    print("    %d moving chunks, rests after %.1f s, %d impacts" % (len(rec), dur, len(impacts)))
    return rec, dur, impacts


def decimate(track, tol_p=0.025, tol_deg=1.2):
    """Keep only the keys needed to follow the motion (linear position / spherical rotation in between)."""
    keys = [0]
    n = len(track)
    i = 0
    while i < n - 1:
        j = i + 2
        while j < n:
            t0, p0, q0 = track[i]
            t1, p1, q1 = track[j]
            ok = True
            for k in range(i + 1, j):
                tk, pk, qk = track[k]
                u = (tk - t0) / (t1 - t0)
                if np.linalg.norm(p0 + (p1 - p0) * u - pk) > tol_p:
                    ok = False
                    break
                qi = Quaternion(q0).slerp(Quaternion(q1), u)
                if math.degrees(qi.rotation_difference(Quaternion(qk)).angle) > tol_deg:
                    ok = False
                    break
            if not ok:
                break
            j += 1
        i = j - 1
        keys.append(i)
    return [track[k] for k in sorted(set(keys))]


def lua_track(track, rest):
    # the first key is the rest pose at time 0 (the chunk is still there when the scenario starts)
    vals = ["0", "%.3f" % rest[0], "%.3f" % rest[1], "%.3f" % rest[2], "0", "0", "0", "1"]
    for t, p, q in track:
        vals += ["%.3f" % t, "%.3f" % p[0], "%.3f" % p[1], "%.3f" % p[2], "%.4f" % q[1], "%.4f" % q[2], "%.4f" % q[3], "%.4f" % q[0]]
    return "{ " + ", ".join(vals) + " }"


def bake_structure(st, ents, cache):
    sid, fs = st["id"], st["frac"]
    bk = fs["bake"]
    chunks, contacts = read_chunks(sid)
    pts = [chunk_points(c["name"]) for c in chunks]
    shrink = bk.get("shrink", 0.9)
    allp = np.concatenate([p + c["c"] for p, c in zip(pts, chunks)])
    lo, hi = allp.min(0), allp.max(0)
    parts, main_e, M0inv, base_z = None, None, None, None
    e = S.find_entity(ents, st["parts"][0]["name"], st["parts"][0].get("near") or st.get("near"))
    M0 = Quaternion(e["q"]).to_matrix().to_4x4()
    M0.translation = MV(e["pos"])
    ground = ground_tris(st, cache, M0.inverted(), lo, hi)
    hull_cache = {}

    base_local = None
    if bk["kind"] in ("collapse", "tip"):
        # the floor of a building stays in the map: chunks start on it, not in it
        txt = (RES / "shared" / "structures.lua").read_text()
        m = re.search(r"    %s = \{\s*origin = vec3\(([-\d.]+), ([-\d.]+), ([-\d.]+)\).*?base = ([-\d.]+)" % sid, txt, re.S)
        if m:
            base_local = float(m.group(4)) - float(m.group(3)) + bk.get("floor_lift", 0.08)

    def hulls():
        # meshes are wiped with each new scene: rebuild them (cheap)
        return [hull_mesh(c["name"], p, shrink, None if base_local is None else base_local - c["c"][2]) for c, p in zip(chunks, pts)]

    axis = frame_dir(fs)
    scen = []                                         # (name, active set, blast, extra opts, meta)
    kind = bk["kind"]
    hinges = {}
    if kind == "zones":
        # pieces that hang from a broken edge (fracbuild.py: "break" settings) and where they are held
        hp = Path(cache.root) / ("frac_hinges_%s.json" % sid)
        hmeta = json.loads(hp.read_text()) if hp.exists() else {}
        hrng = np.random.default_rng(5)
        for i, c in enumerate(chunks):
            if c["name"] in hmeta and (c["flags"] & 4):
                hinges[i] = dict(hmeta[c["name"]], max=float(35 + 50 * hrng.random()))
        for zi, (s0, s1) in enumerate(bk["zones"]):
            if any(c["zone"] is not None for c in chunks):
                # the chunks name the zone they fall with (a ragged edge: not just the centre's side of the line)
                act = {i for i, c in enumerate(chunks) if not (c["flags"] & 1) and c["zone"] == zi + 1}
            else:
                act = {i for i, c in enumerate(chunks) if not (c["flags"] & 1) and s0 <= float(np.dot(c["c"], axis)) < s1}
            mid = (s0 + s1) / 2
            # blast at the deck top in the middle of the zone
            near = [c["c"] for i, c in enumerate(chunks) if i in act]
            top = max(p[2] for p in near) if near else hi[2]
            ctr = np.mean(near, 0) if near else axis * mid
            bp = np.array([ctr[0], ctr[1], top])
            scen.append(("z%d" % (zi + 1), act, (bp, bk.get("blast_radius", 6.0), bk.get("blast_speed", 7.0)),
                         dict(hinges={i: h for i, h in hinges.items() if i in act}), dict(s0=s0, s1=s1)))
    elif kind in ("collapse", "tip"):
        dirs = bk.get("dirs", ["c", "+x", "-x", "+y", "-y"])
        if kind == "tip" and isinstance(dirs, int):
            dirs = ["a%d" % int(a) for a in np.arange(dirs) * 360.0 / dirs]
        joints = contacts
        cen = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        for dname in dirs:
            if dname == "c":
                dv = np.zeros(3)
            elif dname.startswith("a"):
                a = math.radians(float(dname[1:]))
                dv = np.array([math.cos(a), math.sin(a), 0.0])
            else:
                dv = np.array({"x": [1, 0, 0], "y": [0, 1, 0]}[dname[1]], float) * (1 if dname[0] == "+" else -1)
            act = {i for i, c in enumerate(chunks) if not (c["flags"] & 1)}
            ext = (hi - lo) / 2
            bp = cen + dv * np.array([ext[0], ext[1], 0.0]) * 0.9 + np.array([0, 0, bk.get("blast_height", 1.0)])
            # ground-floor joints on the blast side are gone: drop the joints of chunks within the blast
            br = bk.get("blast_radius", max(ext[0], ext[1]) * (1.2 if dname == "c" else 0.8))
            near = {i for i in act if np.linalg.norm((chunks[i]["c"] - bp)[:2]) < br and chunks[i]["c"][2] < lo[2] + bk.get("floor", 4.0)}
            if bk.get("foot_side") and dname != "c":
                # a lattice tower: the whole foot on the blast side gives way (one blown leg alone left it standing
                # on the others, held by its joints)
                near = {i for i in act if chunks[i]["c"][2] < lo[2] + bk.get("floor", 4.0) and float(np.dot((chunks[i]["c"] - cen)[:2], dv[:2])) > 0}
            js = [(a, b, ar) for a, b, ar in joints if a not in near and b not in near]
            # the push itself only reaches the pieces next to the device (a chunk centre is up to half a cell away);
            # the rest of the building comes down by its own weight once the joints at its foot are gone
            field = bk.get("blast_field", max(4.5, 0.7 * max(fs["cell"])))
            scen.append((dname, act, (bp, field, bk.get("blast_speed", 5.0)), dict(joints=js, joint_strength=bk.get("joint_strength", 4000.0)),
                         dict(dir=[float(dv[0]), float(dv[1])])))
    out_tracks, meta = [], []
    for name, act, blast, extra, info in scen:
        print("  scenario %s: %d chunks" % (name, len(act)))
        opts = dict(bk)
        opts.update(extra)
        rec, dur, impacts = simulate(chunks, hulls, ground, act, blast, opts)
        # a piece squeezed between others can be shot out and fall through the ground (the church: 63 m/s, then
        # 400 m down). Such a run is done again with finer physics steps.
        gmin = float(ground[:, :, 2].min())
        vlim = max(40.0, math.sqrt(2 * 9.81 * float(hi[2] - lo[2])) + 10.0)     # faster than a free fall from the top
        for attempt in range(2):
            bad = [i for i, tr in rec.items() if min(p[2] for _, p, _ in tr) < gmin - 3.0
                   or max(np.linalg.norm(b[1] - a[1]) * FPS for a, b in zip(tr, tr[1:])) > vlim]
            if not bad:
                break
            print("    %d pieces thrown out or through the ground (%s): again with finer steps" % (len(bad), " ".join(str(i + 1) for i in bad[:6])))
            opts["substeps"] = opts.get("substeps", 12) * 2
            opts["iterations"] = opts.get("iterations", 20) + 10
            rec, dur, impacts = simulate(chunks, hulls, ground, act, blast, opts)
        lines = ["    ['%s'] = {" % name, "        dur = %.2f," % dur]
        imp = sorted(impacts, key=lambda x: x[0])
        pick = []
        for t, p in imp:                       # a few impact points spread out (dust, splash)
            if all(np.linalg.norm(p - q) > 4.0 for _, q in pick):
                pick.append((t, p))
            if len(pick) >= 8:
                break
        lines.append("        impacts = { " + " ".join("{ %.2f, %.2f, %.2f, %.2f }," % (t, p[0], p[1], p[2]) for t, p in pick) + " },")
        nkeys = 0
        for i, tr in sorted(rec.items()):
            # drop the still frames at the start (a chunk held by joints, or the scene settling) - keep the first
            d = decimate(tr)
            nkeys += len(d)
            lines.append("        [%d] = %s," % (i + 1, lua_track(d, chunks[i]["c"])))
        lines.append("    },")
        out_tracks.append("\n".join(lines))
        meta.append((name, dur, info, sorted(i + 1 for i in rec)))
        print("    %d keys" % nkeys)
    (RES / "client" / "frac").mkdir(parents=True, exist_ok=True)
    head = ("-- generated by source/tools/fracbake.py (Blender rigid body physics) - do not edit by hand.\n"
            "-- Baked falls of %s: per scenario its length (s), first impacts { t, x, y, z } and per chunk number the keys\n"
            "-- { t, x, y, z, qx, qy, qz, qw, ... } local to the structure (position of the chunk's centre, rotation).\n" % sid)
    (RES / "client" / "frac" / ("%s.lua" % sid)).write_text(
        head + "ABG_FRAC_TRACKS = ABG_FRAC_TRACKS or {}\nABG_FRAC_TRACKS.%s = {\n%s\n}\n" % (sid, "\n".join(out_tracks)), encoding="utf-8")
    L = ["-- generated by source/tools/fracbake.py - what the server needs to choose a baked fall of %s." % sid,
         "ABG_FRAC_BAKE = ABG_FRAC_BAKE or {}",
         "ABG_FRAC_BAKE.%s = {" % sid,
         "    kind = '%s', axis = vec3(%.4f, %.4f, 0.0)," % (kind, axis[0], axis[1]),
         "    scenarios = {"]
    for name, dur, info, ids in meta:
        extra = ""
        if "s0" in info:
            extra = " s0 = %.2f, s1 = %.2f," % (info["s0"], info["s1"])
        if "dir" in info:
            extra = " dir = vec3(%.3f, %.3f, 0.0)," % (info["dir"][0], info["dir"][1])
        L.append("        { name = '%s', dur = %.2f,%s chunks = { %s } }," % (name, dur, extra, ", ".join(map(str, ids))))
    L += ["    },", "}"]
    (RES / "shared" / "frac" / ("%s_bake.lua" % sid)).write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0]))
    only = set(argv[2:])
    cache = S.Cache(argv[1], spec.get("sources", [["x64t.rpf", "country_04"]]), spec.get("game_dlc"))
    ents = S.load_entities(cache)
    for st in spec["structures"]:
        if "frac" in st and "bake" in st["frac"] and (not only or st["id"] in only):
            print("BAKE", st["id"])
            bake_structure(st, ents, cache)
    print("DONE")


if __name__ == "__main__":
    main()
