"""abg_prop game prop - art-quality model (stylized game art: shapes, sizes, colours).

build() creates the Blender objects. Each object carries:
    obj["shade"]  material recipe (see prop_shade.py)      obj["group"]  game model it belongs to
    obj["smooth"] auto-smooth angle                        UV layer "src" where a painted image is projected
Thin parts (cables, ribbon, straps, tabs) are laid ON the surfaces below them with a ray cast, so nothing passes through
anything else: each new part rests on everything built before it, with a small gap.
Axes: X = width, Y = length (display end = +Y), Z = thickness. Origin on the back face (z = 0).
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise
from mathutils.bvhtree import BVHTree

import prop_mats as D

S = None
BT, CR, CL, CX, CZ = D.BT, D.CR, D.CL, D.CX, D.CZ
PX, PY, PW, PL, PZ, DY = D.PX, D.PY, D.PW, D.PL, D.PZ, D.DY
Z0 = 0.003                      # underside of the body blocks (the straps pass below them)
BX = 0.1432                     # outer x of the body blocks (1.8 mm short of the side tubes)
BITE = 0.0045                   # how far the straps press into the cloth
CABLE_R = 0.0022
STEP_S = 0.006                  # strap sampling step
CLAMP_Y = -0.105
CABLES = ("red", "white", "yellow", "blue")
LAYOUT = {}
LIGHTS = []                     # dict(group, pos, rgb, intensity, falloff)
SURF = []                       # BVH trees of everything built so far


def _tag(o, name, shade, group, smooth=40.0):
    o.name = name
    o["shade"], o["group"], o["smooth"] = shade, group, smooth
    return o


def box(name, shade, c, size, bevel=0.001, seg=2, rot=(0, 0, 0), group="body", smooth=40.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=c, rotation=rot)
    o = bpy.context.object
    o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        b = o.modifiers.new("bevel", "BEVEL")
        b.width, b.segments, b.limit_method = min(bevel, min(size) * 0.45), seg, "ANGLE"
    return _tag(o, name, shade, group, smooth)


def cyl(name, shade, c, r, length, axis="Y", verts=24, bevel=0.0008, group="body", direction=None):
    rot = {"Y": (math.pi / 2, 0, 0), "X": (0, math.pi / 2, 0), "Z": (0, 0, 0)}[axis]
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=length, location=c, rotation=rot)
    o = bpy.context.object
    if direction is not None:
        o.rotation_euler = Vector((0, 0, 1)).rotation_difference(Vector(direction).normalized()).to_euler()
    if bevel:
        b = o.modifiers.new("bevel", "BEVEL")
        b.width, b.segments, b.limit_method = min(bevel, r * 0.45, length * 0.45), 2, "ANGLE"
    return _tag(o, name, shade, group, 50.0)


def ball(name, shade, c, r, group="body", scale=(1, 1, 1)):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=c, segments=20, ring_count=12)
    o = bpy.context.object
    o.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return _tag(o, name, shade, group, 80.0)


def mesh(name, shade, verts, faces, group="body", smooth=40.0, src=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    if src:
        lay = me.uv_layers.new(name="src")
        for poly in me.polygons:
            for li, vi in zip(poly.loop_indices, poly.vertices):
                lay.data[li].uv = src[vi]
    me.update()
    o = bpy.data.objects.new(name, me)
    S.collection.objects.link(o)
    return _tag(o, name, shade, group, smooth)


def realize(o):
    """Apply the modifiers so the vertices can be edited."""
    bpy.context.view_layer.update()
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = bpy.data.meshes.new_from_object(ev)
    o.modifiers.clear()
    o.data = me
    return o


def tris_of(o):
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    me.calc_loop_triangles()
    mw = o.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    tris = [tuple(t.vertices) for t in me.loop_triangles]
    ev.to_mesh_clear()
    return verts, tris


def solid(*objs):
    """Add objects to the surface that later thin parts rest on."""
    bpy.context.view_layer.update()
    for o in objs:
        v, t = tris_of(o)
        if t:
            SURF.append(BVHTree.FromPolygons(v, t, all_triangles=True))


def snapshot(skip=()):
    bpy.context.view_layer.update()
    SURF.clear()
    for o in S.objects:
        if "group" in o.keys() and not o.name.startswith(skip) and not o.get("ghost"):
            solid(o)


def surf(x, y, rad=0.0):
    """Highest surface under (x, y); with rad also under four points around it."""
    best = 0.0
    pts = [(x, y)] if rad <= 0 else [(x, y)] + [(x + rad * f * cx_, y + rad * f * cy_) for f in (0.5, 1.0) for cx_, cy_ in ((1, 0), (-1, 0), (0, 1), (0, -1), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7))]
    down = Vector((0, 0, -1))
    for px, py in pts:
        o = Vector((px, py, 0.6))
        for b in SURF:
            hit = b.ray_cast(o, down)
            if hit[0] is not None and hit[0].z > best:
                best = hit[0].z
    return best


def sstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def resample(pts, step):
    pts = [Vector(p) for p in pts]
    out, carry = [pts[0].copy()], 0.0
    for a, b in zip(pts[:-1], pts[1:]):
        ln = (b - a).length
        if ln < 1e-9:
            continue
        t = step - carry
        while t < ln:
            out.append(a.lerp(b, t / ln))
            t += step
        carry = ln - (t - step)
    if (out[-1] - pts[-1]).length > step * 0.3:
        out.append(pts[-1].copy())
    else:
        out[-1] = pts[-1].copy()
    return out


def hermite(ctrl, da, db, sub=16):
    """Smooth curve through the control points: leaves the first socket along da and enters the last one against db."""
    n = len(ctrl)
    tan = []
    for i in range(n):
        if i == 0 or i == 1:
            t = da * (ctrl[min(i + 1, n - 1)] - ctrl[i]).length if i == 0 else da * 0.5 * ((ctrl[2] - ctrl[1]).length + (ctrl[1] - ctrl[0]).length)
        elif i >= n - 2:
            ln = (ctrl[n - 1] - ctrl[n - 2]).length if i == n - 1 else 0.5 * ((ctrl[n - 1] - ctrl[n - 2]).length + (ctrl[n - 2] - ctrl[n - 3]).length)
            t = -db * ln
        else:
            d0, d1 = (ctrl[i] - ctrl[i - 1]).length, (ctrl[i + 1] - ctrl[i]).length
            t = ((ctrl[i + 1] - ctrl[i]) / max(d1, 1e-6) * d0 + (ctrl[i] - ctrl[i - 1]) / max(d0, 1e-6) * d1) / max(d0 + d1, 1e-6) * min(d0, d1) * 1.2
        tan.append(t)
    out = []
    for i in range(n - 1):
        p0, p1, m0, m1 = ctrl[i], ctrl[i + 1], tan[i], tan[i + 1]
        seg = (p1 - p0).length
        m0 = m0.normalized() * min(m0.length, seg * 1.2) if m0.length > 1e-9 else m0
        m1 = m1.normalized() * min(m1.length, seg * 1.2) if m1.length > 1e-9 else m1
        for k in range(sub):
            t = k / float(sub)
            h00, h10, h01, h11 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t, -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
            out.append(p0 * h00 + m0 * h10 + p1 * h01 + m1 * h11)
    out.append(ctrl[-1].copy())
    return out


def route(a, da, ways, b, db, r, rad=None, lead=0.014, step=0.005):
    """Smooth path from socket a (leaving along da) over the waypoints (x, y, extra lift) to socket b (arriving against db).
    Everything between the two leads rests on the surface below with a 1.2 mm gap."""
    rad = r if rad is None else rad
    a, b, da, db = Vector(a), Vector(b), Vector(da).normalized(), Vector(db).normalized()
    nw_ = len(ways)
    ctrl = [a, a + da * lead] + [Vector((x, y, a.z + (b.z - a.z) * (i + 1) / (nw_ + 1.0))) for i, (x, y, _) in enumerate(ways)] + [b + db * lead, b]
    lifts = [0.0, 0.0] + [l for _, _, l in ways] + [0.0, 0.0]
    acc = [0.0]
    for p, q in zip(ctrl[:-1], ctrl[1:]):
        acc.append(acc[-1] + (q - p).length + 1e-6)
    pts = resample(hermite(ctrl, da, db), step)
    n = len(pts)
    run = [0.0]
    for p, q in zip(pts[:-1], pts[1:]):
        run.append(run[-1] + (q - p).length)
    total = run[-1]
    nlead = max(2, int(round(lead / step)))               # points of the straight lead at each end stay where they are
    for _ in range(4):                                    # smooth the plan view
        new = [p.copy() for p in pts]
        for i in range(nlead + 1, n - nlead - 1):
            new[i].xy = (pts[i - 1].xy + pts[i].xy * 2 + pts[i + 1].xy) / 4
        pts = new

    def lift_at(s):
        s = s / total * acc[-1]
        for i in range(len(acc) - 1):
            if acc[i] <= s <= acc[i + 1]:
                t = (s - acc[i]) / (acc[i + 1] - acc[i])
                return lifts[i] + (lifts[i + 1] - lifts[i]) * sstep(t)
        return 0.0

    def rest_xy(x, y):
        return surf(x, y, rad) + r + 0.0012

    def rest(i):
        z = rest_xy(pts[i].x, pts[i].y)
        for j in (i - 1, i + 1):                          # also half way to the neighbours, so a narrow crossing is not missed
            if 0 <= j < n:
                z = max(z, rest_xy((pts[i].x + pts[j].x) / 2, (pts[i].y + pts[j].y) / 2))
        return z

    free = 0.030
    za = [a.z + da.z * min(run[i], lead) for i in range(n)]
    zb = [b.z + db.z * min(total - run[i], lead) for i in range(n)]
    for i in range(nlead + 1, n - nlead - 1):
        s, e = run[i], total - run[i]
        line = za[i] if s < e else zb[i]
        w = sstep((min(s, e) - lead) / free)
        pts[i].z = line * (1 - w) + (rest(i) + lift_at(run[i])) * w
    lo_i, hi_i = nlead + 1, n - nlead - 1
    slope = 0.45                                          # a cable cannot follow a step: limit how steeply it climbs or drops

    def tent():
        for i in range(1, n):
            if lo_i <= i < hi_i:
                pts[i].z = max(pts[i].z, pts[i - 1].z - slope * (run[i] - run[i - 1]))
        for i in range(n - 2, -1, -1):
            if lo_i <= i < hi_i:
                pts[i].z = max(pts[i].z, pts[i + 1].z - slope * (run[i + 1] - run[i]))

    need = {i: rest(i) for i in range(lo_i, hi_i)}
    for it in range(8):
        tent()
        for _ in range(3):
            new = [p.copy() for p in pts]
            for i in range(lo_i, hi_i):
                new[i].z = (pts[i - 1].z + pts[i].z * 2 + pts[i + 1].z) / 4
            pts = new
        for i in range(lo_i, hi_i):
            pts[i].z = max(pts[i].z, need[i])
    tent()
    return pts


def tube(name, shade, pts, r, group="body", sides=10, ghost=False):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", r, max(0, sides // 2 - 2), True
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for p, co in zip(sp.points, pts):
        p.co = (co[0], co[1], co[2], 1)
    o = bpy.data.objects.new(name, cu)
    S.collection.objects.link(o)
    _tag(o, name, shade, group, 70.0)
    if ghost:
        o["ghost"] = 1
    return o


def socket(name, at, direction, r=0.0042, length=0.007, shade="steel"):
    at, d = Vector(at), Vector(direction).normalized()
    cyl(name, shade, at + d * (length / 2 - 0.0025), r, length, verts=14, bevel=0.0006, direction=d)
    cyl(name + "_collar", "black", at + d * (length - 0.0025), r * 0.82, 0.0016, verts=14, bevel=0.0004, direction=d)


def hull(points):
    pts = sorted(set(points))

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out
    lo, up = half(pts), half(reversed(pts))
    return lo[:-1] + up[:-1]           # counter-clockwise in the XZ plane


def strap(name, y, width, start_x, seed):
    """Cloth tape, 2 mm thick, wrapped tightly once around the whole pack with a 5 cm overlap on top."""
    top = BT - BITE + 0.0006
    ideal = [(-BX, top), (BX, top), (-BX, Z0), (BX, Z0)]
    for sx in (-1, 1):
        for k in range(48):
            a = math.radians(k * 7.5)
            ideal.append((sx * CX + (CR + 0.0005) * math.cos(a), CZ + (CR + 0.0005) * math.sin(a)))
    h = hull(ideal)                                        # CCW: +x along the bottom, back along the top
    loop = [Vector((x, 0.0, z)) for x, z in h]
    # start on the top, at start_x, walking in -x (the CCW direction on the top side)
    k0 = max(range(len(loop)), key=lambda i: (loop[i].z > top - 1e-6, -abs(loop[i].x - BX)))
    loop = loop[k0:] + loop[:k0]
    closed = resample(loop + [loop[0]], STEP_S)
    # rotate so that the walk starts at start_x on the top side
    k1 = min(range(len(closed) - 1), key=lambda i: abs(closed[i].x - start_x) + (0 if closed[i].z > top - 1e-4 else 9))
    ring = closed[k1:-1] + closed[:k1]
    per = len(ring)
    tail = int(0.05 / STEP_S)
    ramp = int(0.018 / STEP_S)
    rnd = np.random.default_rng(seed)
    nw = 5
    verts, faces, uvs = [], [], []
    for i in range(per + tail + 1):
        p, q, pr = ring[i % per], ring[(i + 1) % per], ring[(i - 1) % per]
        t = (q - pr).normalized()
        nrm = Vector((t.z, 0.0, -t.x))                      # outward for a CCW loop
        off = 0.0004 + 0.0024 * sstep((i - (per - ramp)) / float(ramp))
        base = p + nrm * off
        for j in range(nw):
            u = j / (nw - 1.0)
            edge = float(np.clip(0.0005 * rnd.standard_normal(), -0.001, 0.001)) if j in (0, nw - 1) else 0.0
            verts.append((base.x, y - width / 2 + u * width + edge, base.z))
            uvs.append((i * STEP_S / 0.05, u))
    for i in range(per + tail):
        for j in range(nw - 1):
            a = i * nw + j
            faces.append((a, a + 1, a + nw + 1, a + nw))
    o = mesh(name, "tape", verts, faces, smooth=60.0)
    sol = o.modifiers.new("thick", "SOLIDIFY")
    sol.thickness, sol.offset = 0.002, 1
    bv = o.modifiers.new("bevel", "BEVEL")
    bv.width, bv.segments, bv.limit_method = 0.0005, 2, "ANGLE"
    return o


def strip_mesh(name, shade, pts, width, thick, group="body", ridges=10):
    """Flat band along a path (ribbon, tabs): lies flat, with a src UV across its width."""
    verts, faces, uvs = [], [], []
    up = Vector((0, 0, 1))
    nw = 5
    run = 0.0
    for i, p in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = t.cross(up)
        side = side.normalized() if side.length > 1e-6 else Vector((1, 0, 0))
        if i:
            run += (pts[i] - pts[i - 1]).length
        for j in range(nw):
            u = j / (nw - 1.0)
            q = p + side * ((u - 0.5) * width)
            verts.append((q.x, q.y, q.z))
            uvs.append((u * ridges, run / width))
    for i in range(len(pts) - 1):
        for j in range(nw - 1):
            a = i * nw + j
            faces.append((a, a + 1, a + nw + 1, a + nw))
    o = mesh(name, shade, verts, faces, group=group, smooth=60.0, src=uvs)
    sol = o.modifiers.new("thick", "SOLIDIFY")
    sol.thickness, sol.offset = thick, 1
    bv = o.modifiers.new("bevel", "BEVEL")
    bv.width, bv.segments, bv.limit_method = min(0.0004, thick * 0.4), 1, "ANGLE"
    return o


def covered(x, y, margin=0.004):
    """True where a strap, the control unit or another seated part covers the cloth."""
    for ys, w in D.STRAPS:
        if abs(y - ys) < w / 2 + margin:
            return True
    if abs(x - PX) < PW / 2 + margin + 0.003 and y > PY - PL / 2 - margin:
        return True
    if abs(x - 0.004) < 0.025 + margin and y < -0.144:          # tape tab
        return True
    return False


def build():
    global S
    bpy.ops.wm.read_factory_settings(use_empty=True)
    S = bpy.context.scene
    SURF.clear()
    LIGHTS.clear()
    LAYOUT.clear()

    # ---------------------------------------------------------------- body blocks: 2 x 2, olive canvas with soft folds
    half_x, half_y, yc = BX / 2, 0.1082, -0.004
    for ix, sx in enumerate((-1, 1)):
        for iy, sy in enumerate((-1, 1)):
            c = Vector((sx * (half_x + 0.0004), yc + sy * (half_y + 0.0004), (BT + Z0) / 2))
            o = box(f"body_block_{ix}{iy}", "canvas", c, (BX - 0.0008, 2 * half_y - 0.0008, BT - Z0), bevel=0.022, seg=4, smooth=80.0)
            sub = o.modifiers.new("sub", "SUBSURF")
            sub.levels = sub.render_levels = 2
            realize(o)
            me = o.data
            for v in me.vertices:
                p = c + v.co
                k = sstep((p.z - 0.004) / 0.026)
                d = (noise.fractal(p * 14.0, 1.0, 2.0, 3) * 0.0035 + noise.noise(p * 45.0) * 0.0010) * k
                p = p + v.normal * d
                # stay inside the cell: clear of the neighbours, the side tubes and the mounting plane
                p.x = sx * min(max(abs(p.x), 0.0008), BX)
                p.y = yc + sy * min(max((p.y - yc) * sy, 0.0008), 2 * half_y + 0.0002)
                cap = BT + 0.0065
                for ys, w in D.STRAPS:                         # the straps press the cloth down
                    e = abs(p.y - ys) - (w / 2 + 0.011)
                    cap = min(cap, BT - BITE + 0.011 * sstep(e / 0.022))
                if abs(p.x - PX) < PW / 2 + 0.006 and p.y > PY - PL / 2 - 0.006:
                    cap = min(cap, PZ - 0.0015)                # under the control unit
                p.z = min(max(p.z, Z0), cap)
                v.co = p - c
            me.update()
    blocks = [o for o in S.objects if o.name.startswith("body_block")]

    # ---------------------------------------------------------------- side tubes: brushed metal, necks, caps, rings, loops, labels
    for sx in (-1, 1):
        n = "L" if sx < 0 else "R"
        cyl(f"side_tube_{n}", "steel", (sx * CX, -0.01, CZ), CR, CL, verts=40, bevel=0.003)
        for sy in (-1, 1):
            cyl(f"side_tube_{n}_neck{sy}", "steel", (sx * CX, -0.01 + sy * (CL / 2 + 0.008), CZ), CR * 0.74, 0.018, verts=32, bevel=0.003)
            cyl(f"side_tube_{n}_cap{sy}", "black", (sx * CX, -0.01 + sy * (CL / 2 + 0.019), CZ), CR * 0.42, 0.008, verts=6, bevel=0.0012)
            for k in (0.012, 0.022):
                cyl(f"side_tube_{n}_ring{sy}{k}", "black", (sx * CX, -0.01 + sy * (CL / 2 - k), CZ), CR * 1.035, 0.005, verts=40, bevel=0.0008)
        u0, v0, u1, v1 = D.uv_rect("label")
        verts, uvs, faces = [], [], []
        a0, a1, segs = (62, 112, 8) if sx < 0 else (68, 118, 8)
        for i in range(segs + 1):
            a = math.radians(a0 + (a1 - a0) * i / segs)
            t = i / segs
            for yy, vv in ((-0.040, v0), (0.050, v1)):
                verts.append((sx * CX + (CR + 0.0004) * math.cos(a), yy, CZ + (CR + 0.0004) * math.sin(a)))
                uvs.append((u1 - t * (u1 - u0), vv))
        for i in range(segs):
            faces.append((2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1))
        mesh(f"label_{n}", "label", verts, faces, smooth=80.0, src=uvs)
        box(f"clamp_{n}", "black", (sx * CX, CLAMP_Y, CZ + CR + 0.003), (0.040, 0.034, 0.020), bevel=0.002)

    # ---------------------------------------------------------------- tape straps (tight wrap, clear overlap)
    strap("strap_top", D.STRAPS[0][0], D.STRAPS[0][1], 0.060, 1)
    strap("strap_bottom", D.STRAPS[1][0], D.STRAPS[1][1], 0.090, 2)

    # ---------------------------------------------------------------- control unit: plate, display, board
    box("unit_plate", "paint", (PX, PY, PZ + 0.006), (PW, PL, 0.012), bevel=0.002)
    for sx in (-1, 1):
        for k, yy in enumerate((PY - PL / 2 + 0.007, DY - 0.0795)):
            cyl(f"unit_screw_{sx}_{k}", "steel", (PX + sx * (PW / 2 - 0.006), yy, PZ + 0.0126), 0.0028, 0.0016, axis="Z", verts=12, bevel=0.0005)
    box("display_frame", "paint", (PX, DY, PZ + 0.0215), (PW + 0.006, 0.090, 0.019), bevel=0.0025)
    box("display_bezel", "steel", (PX, DY, PZ + 0.0313), (D.SCREEN_W + 0.008, D.SCREEN_H + 0.008, 0.0006), bevel=0.0002)
    sw, sh = D.SCREEN_W, D.SCREEN_H
    quad = [(PX - sw / 2, DY - sh / 2), (PX + sw / 2, DY - sh / 2), (PX + sw / 2, DY + sh / 2), (PX - sw / 2, DY + sh / 2)]
    full = [(0, 0), (1, 0), (1, 1), (0, 1)]
    mesh("display_screen", "screen_off", [(x, y, D.SCREEN_Z) for x, y in quad], [(0, 1, 2, 3)], src=full)
    mesh("display_screen_on", "screen_on", [(x, y, D.SCREEN_Z + 0.00015) for x, y in quad], [(0, 1, 2, 3)], group="screen_on", src=full)
    LIGHTS.append(dict(group="screen_on", pos=(PX, DY, D.SCREEN_Z + 0.03), rgb=(255, 150, 40), intensity=1.2, falloff=0.28))
    bw, by_ = PW - 0.008, DY - 0.060
    box("board_base", "black", (PX, by_, PZ + 0.0135), (bw, 0.026, 0.003), bevel=0.0006)
    u0, v0, u1, v1 = D.uv_rect("board")
    zb = PZ + 0.0152
    mesh("board", "board", [(PX - bw / 2 + 0.001, by_ - 0.012, zb), (PX + bw / 2 - 0.001, by_ - 0.012, zb), (PX + bw / 2 - 0.001, by_ + 0.012, zb),
                            (PX - bw / 2 + 0.001, by_ + 0.012, zb)], [(0, 1, 2, 3)], src=[(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    rnd = np.random.default_rng(5)
    for i, cxp in enumerate((-0.060, -0.022, 0.050)):                     # chips with legs
        w = (0.022, 0.018, 0.024)[i]
        box(f"chip_{i}", "black", (PX + cxp, by_, zb + 0.0017), (w, 0.009, 0.003), bevel=0.0005)
        for j in range(int(w / 0.004)):
            for s2 in (-1, 1):
                box(f"chip_{i}_leg{j}{s2}", "steel", (PX + cxp - w / 2 + 0.003 + j * 0.004, by_ + s2 * 0.0052, zb + 0.0007), (0.0014, 0.0016, 0.0012), bevel=0.0002)
    for i in range(5):                                                    # small round parts
        cxp = (-0.080, -0.040, 0.030, 0.068, 0.078)[i]
        cyl(f"board_can_{i}", ("steel", "black", "copper", "black", "steel")[i], (PX + cxp, by_ + (0.006, -0.006, 0.005, -0.005, 0.006)[i], zb + 0.0022),
            0.0024, 0.0042, axis="Z", verts=12, bevel=0.0005)
    ix_, iz = PX + 0.012, zb
    cyl("indicator_base", "steel", (ix_, by_, iz + 0.0008), 0.0046, 0.0016, axis="Z", verts=16, bevel=0.0004)
    ball("indicator_off", "lens_red", (ix_, by_, iz + 0.0030), 0.0036)
    ball("indicator_on", "glow_red", (ix_, by_, iz + 0.0030), 0.0038, group="indicator_on")
    LIGHTS.append(dict(group="indicator_on", pos=(ix_, by_, iz + 0.012), rgb=D.LAMP_RGB["red"], intensity=1.0, falloff=0.16))

    # ---------------------------------------------------------------- display digits (game models at the origin; LAYOUT gives the offsets)
    box("seg_h", "ink", (0, 0, 0.0003), (D.DIGIT_W * 0.82, D.DIGIT_T * 0.9, 0.0006), bevel=0.0, group="seg_h")
    box("seg_v", "ink", (0, 0, 0.0003), (D.DIGIT_T * 0.9, D.DIGIT_H / 2 * 0.82, 0.0006), bevel=0.0, group="seg_v")
    for k, dy in enumerate((0.010, -0.010)):
        box(f"colon_{k}", "ink", (0, dy, 0.0003), (D.DIGIT_T, D.DIGIT_T, 0.0006), bevel=0.0, group="colon")
    zd = D.SCREEN_Z + 0.0003
    LAYOUT["digits"] = [(PX + dx, DY + D.DIGIT_DY, zd) for dx in D.DIGIT_DX]
    LAYOUT["colon"] = (PX, DY + D.DIGIT_DY, zd)

    # ---------------------------------------------------------------- keypad: 4 x 5, dished tops, legends projected from above
    KW, KT = 0.036, 0.014
    KZ = PZ + 0.012 + KT / 2
    kx0, ky0 = PX - PW / 2 + 0.026, DY - 0.100
    px_, py_ = 0.0415, 0.0425
    LAYOUT["buttons"] = {}
    krnd = np.random.default_rng(11)

    def key(name, label, cx, cy_, w, h, group="body"):
        o = box(name, "key", (cx, cy_, KZ), (w, h, KT), bevel=0.0035, seg=3, group=group, smooth=50.0)
        sub = o.modifiers.new("sub", "SUBSURF")
        sub.levels = sub.render_levels = 1
        o.modifiers["bevel"].segments = 2
        realize(o)
        me = o.data
        u0, v0, u1, v1 = D.uv_rect(label)
        m = 0.004
        lay = me.uv_layers.new(name="src")
        for v in me.vertices:
            if v.co.z > 0:                                   # shallow dish
                rx, ry = v.co.x / (w / 2), v.co.y / (h / 2)
                v.co.z -= 0.0011 * max(0.0, 1.0 - (rx * rx + ry * ry) * 0.9)
        for poly in me.polygons:
            for li, vi in zip(poly.loop_indices, poly.vertices):
                co = me.vertices[vi].co
                fu = min(1.0, max(0.0, (co.x + w / 2 - m) / (w - 2 * m)))
                fv = min(1.0, max(0.0, (co.y + h / 2 - m) / (h - 2 * m)))
                lay.data[li].uv = (u0 + fu * (u1 - u0), v0 + fv * (v1 - v0))
        o.rotation_euler = (krnd.normal() * 0.006, krnd.normal() * 0.006, 0)
        o.location.z += abs(krnd.normal()) * 0.0002
        return o

    rows = [["LOCK", "*", "#", "ON/OFF"], ["1", "2", "3", None], ["4", "5", "6", None], ["7", "8", "9", None]]
    for r, row in enumerate(rows):
        for c, lab in enumerate(row):
            if lab:
                key("key_" + lab.replace("/", "_").replace("*", "star").replace("#", "hash"), lab, kx0 + c * px_, ky0 - r * py_, KW, KW)
    key("key_0", "0", kx0 + 0.5 * px_, ky0 - 4 * py_, KW + px_, KW)
    key("key_slash", "/", kx0 + 2 * px_, ky0 - 4 * py_, KW, KW)
    for nm, lab, rr in (("btn_cancel", "CANCEL", 1.5), ("btn_confirm", "CONFIRM", 3.5)):
        key(nm, lab, kx0 + 3 * px_, ky0 - rr * py_, KW, KW + py_, group=nm)
        LAYOUT["buttons"][nm] = (kx0 + 3 * px_, ky0 - rr * py_, KZ + KT / 2)

    # ---------------------------------------------------------------- five small lights on a strip behind the display, small cell below
    sy0 = DY + 0.045
    lz = PZ + 0.0215
    box("light_strip", "paint", (PX + 0.004, sy0 + 0.0082, lz), (0.116, 0.016, 0.019), bevel=0.002)
    LAYOUT["lamps"] = []
    for i, colname in enumerate(D.LAMPS):
        lx = PX + 0.004 - 0.040 + i * 0.020
        cyl(f"lamp_{i}_base", "steel", (lx, sy0 + 0.0185, lz), 0.0074, 0.005, axis="Y", verts=6, bevel=0.0008)
        cyl(f"lamp_{i}_collar", "steel", (lx, sy0 + 0.0225, lz), 0.0064, 0.003, axis="Y", verts=20, bevel=0.0006)
        ball(f"lamp_{i}_off", "lens_" + colname, (lx, sy0 + 0.0262, lz), 0.0060, scale=(1, 1.3, 1))
        ball(f"lamp_{i}_on", "glow_" + colname, (lx, sy0 + 0.0262, lz), 0.0062, scale=(1, 1.3, 1), group=f"lamp_{i}_on")
        LIGHTS.append(dict(group=f"lamp_{i}_on", pos=(lx, sy0 + 0.033, lz + 0.002), rgb=D.LAMP_RGB[colname], intensity=0.5, falloff=0.12))
        LAYOUT["lamps"].append(colname)
    box("cell_clip", "black", (PX + 0.004, sy0 + 0.0125, PZ + 0.0085), (0.040, 0.007, 0.007), bevel=0.001)
    cyl("cell", "steel", (PX + 0.004, sy0 + 0.0225, PZ + 0.0045), 0.0062, 0.050, axis="X", verts=18, bevel=0.0012)
    cyl("cell_wrap", "rubber_blue", (PX + 0.000, sy0 + 0.0225, PZ + 0.0045), 0.0065, 0.034, axis="X", verts=18, bevel=0.0004)
    cyl("cell_tip", "copper", (PX + 0.0305, sy0 + 0.0225, PZ + 0.0045), 0.0026, 0.005, axis="X", verts=12, bevel=0.0006)

    # ---------------------------------------------------------------- switch with red flip cover, seated on the left tube beyond the strap
    swx, swy, swz = -CX - 0.001, 0.194, CZ + CR
    box("switch_base", "paint", (swx, swy, swz + 0.013), (0.054, 0.064, 0.026), bevel=0.0025)
    box("switch_plate", "steel", (swx, swy, swz + 0.0268), (0.046, 0.056, 0.0016), bevel=0.0005)
    for k, (dx, dy) in enumerate(((-0.019, -0.024), (0.019, -0.024), (-0.019, 0.024), (0.019, 0.024))):
        cyl(f"switch_screw_{k}", "steel", (swx + dx, swy + dy, swz + 0.0282), 0.002, 0.0012, axis="Z", verts=10, bevel=0.0004)
    cyl("switch_lever", "steel", (swx, swy - 0.004, swz + 0.0345), 0.0026, 0.014, axis="Z", verts=12, bevel=0.0008)
    box("switch_cover", "cover", (swx, swy + 0.004, swz + 0.047), (0.040, 0.046, 0.006), bevel=0.0025, seg=3, rot=(-0.38, 0, 0))
    for sx in (-1, 1):
        box(f"switch_cover_side{sx}", "cover", (swx + sx * 0.0185, swy + 0.006, swz + 0.039), (0.003, 0.040, 0.014), bevel=0.0012, rot=(-0.38, 0, 0))
    cyl("switch_hinge", "steel", (swx, swy + 0.0262, swz + 0.031), 0.0024, 0.044, axis="X", verts=12, bevel=0.0006)

    # ---------------------------------------------------------------- everything solid so far is the ground for the thin parts
    snapshot()

    # stitching and a raised seam around the top of every block (hidden parts under straps / unit are skipped)
    sv, sf = [], []
    for o in blocks:
        cx, cy = o.location.x, o.location.y
        for inset, kind in ((0.011, "seam"), (0.017, "stitch")):
            hx, hy, rr = BX / 2 - inset, half_y - inset, 0.016
            loop = []
            for qi, (ax, ay) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
                for k in range(7):
                    a = math.radians(qi * 90 + k * 15)
                    loop.append(Vector((cx + ax * (hx - rr) + rr * math.cos(a), cy + ay * (hy - rr) + rr * math.sin(a), 0.0)))
            pts = resample(loop + [loop[0]], 0.006)
            runs, cur = [], []
            for p in pts:
                if covered(p.x, p.y):
                    if len(cur) > 2:
                        runs.append(cur)
                    cur = []
                else:
                    cur.append(Vector((p.x, p.y, surf(p.x, p.y))))
            if len(cur) > 2:
                runs.append(cur)
            for ri, run in enumerate(runs):
                if kind == "seam":
                    tube(f"seam_{o.name}_{ri}", "canvas", [p + Vector((0, 0, 0.0004)) for p in run], 0.0011, sides=6)
                else:
                    for a, b in zip(run[:-1:2], run[1::2]):
                        t = (b - a)
                        t.z = 0
                        if t.length < 1e-6:
                            continue
                        t.normalize()
                        s = Vector((-t.y, t.x, 0)) * 0.00035
                        m = (a + b) / 2
                        e = t * 0.0017
                        base = len(sv)
                        for dz in (0.0, 0.0006):
                            for q in (m - e - s, m + e - s, m + e + s, m - e + s):
                                sv.append((q.x, q.y, q.z + dz + 0.0001))
                        sf += [(base + 4, base + 5, base + 6, base + 7), (base, base + 1, base + 5, base + 4), (base + 1, base + 2, base + 6, base + 5),
                               (base + 2, base + 3, base + 7, base + 6), (base + 3, base, base + 4, base + 7)]
    mesh("stitches", "thread", sv, sf, smooth=30.0)
    snapshot()

    # tape tab over the lower strap, small plug on it
    tab = [Vector((0.004, y, surf(0.004, y, 0.02) + 0.0004)) for y in np.arange(-0.166, -0.2081, -0.005)]
    solid(strip_mesh("strap_tab", "tape", tab, 0.050, 0.002, ridges=1))
    tz = surf(0.0, -0.186, 0.004) + 0.0064
    cyl("plug", "rubber_blue", (-0.004, -0.186, tz), 0.006, 0.036, axis="X", verts=18, bevel=0.0012)
    cyl("plug_tip", "steel", (-0.025, -0.186, tz), 0.0042, 0.008, axis="X", verts=14, bevel=0.0008)
    solid(bpy.data.objects["plug"], bpy.data.objects["plug_tip"])

    # ---------------------------------------------------------------- sockets (clear start and end of every cable)
    zs = PZ + 0.006                         # mid height of the unit plate edge
    cz_ = CZ + CR + 0.006                   # mid height of the tube clamps
    A = {
        "red":    ((PX - 0.016, sy0 + 0.0082, lz + 0.0095), (0, 0, 1), (PX + PW / 2, -0.095, zs), (1, 0, 0)),
        "yellow": ((PX + 0.034, sy0 + 0.0082, lz + 0.0095), (0, 0, 1), (CX - 0.008, CLAMP_Y + 0.017, cz_), (0, 1, 0)),
        "blue":   ((PX + PW / 2, 0.060, zs), (1, 0, 0), (CX + 0.008, CLAMP_Y + 0.017, cz_), (0, 1, 0)),
        "white":  ((swx + 0.006, swy - 0.032, swz + 0.012), (0, -1, 0), (PX - PW / 2, -0.100, zs), (-1, 0, 0)),
        "green_a": ((PX + 0.050, PY - PL / 2, zs), (0, -1, 0), (CX - 0.008, CLAMP_Y - 0.017, cz_), (0, -1, 0)),
        "green_b": ((PX - 0.040, PY - PL / 2, zs), (0, -1, 0), (-CX + 0.006, CLAMP_Y + 0.017, cz_), (0, 1, 0)),
        "plug":   ((0.014, -0.186, tz), (1, 0, 0), (CX + 0.008, CLAMP_Y - 0.017, cz_), (0, -1, 0)),
    }
    W = {
        "red":    [(0.030, 0.200, 0.036), (0.086, 0.182, 0.016), (0.104, 0.130, 0.0), (0.104, 0.040, 0.0), (0.104, -0.040, 0.0), (0.114, -0.080, 0.0)],
        "yellow": [(0.078, 0.204, 0.022), (0.124, 0.184, 0.008), (0.141, 0.130, 0.0), (0.144, 0.050, 0.0), (0.152, -0.030, 0.0)],
        "blue":   [(0.126, 0.040, 0.0), (0.128, -0.010, 0.0), (0.150, -0.040, 0.0)],
        "white":  [(-0.150, 0.110, 0.0), (-0.146, 0.030, 0.0), (-0.146, -0.060, 0.0), (-0.130, -0.094, 0.0)],
        "green_a": [(0.060, -0.176, 0.0), (0.118, -0.182, 0.0), (0.164, -0.158, 0.0)],
        "green_b": [(-0.046, -0.172, 0.0), (-0.100, -0.176, 0.0), (-0.146, -0.130, 0.0), (-0.160, -0.060, 0.0)],
        "plug":   [(0.060, -0.196, 0.0), (0.126, -0.198, 0.0), (0.180, -0.166, 0.0)],
    }
    for k, (a, da, b, db) in A.items():
        socket(f"socket_{k}_a", a, da)
        socket(f"socket_{k}_b", b, db)
    solid(*[o for o in S.objects if o.name.startswith("socket_")])

    # ---------------------------------------------------------------- flat ribbon: board (left end) -> lower left edge of the unit
    ra, rb = (PX - PW / 2, by_, PZ + 0.0085), (PX - PW / 2, DY - 0.235, PZ + 0.0085)
    for nm, p in (("ribbon_plug_a", ra), ("ribbon_plug_b", rb)):
        box(nm, "black", (p[0] - 0.0031, p[1], p[2]), (0.006, 0.026, 0.006), bevel=0.001)
    solid(bpy.data.objects["ribbon_plug_a"], bpy.data.objects["ribbon_plug_b"])
    rpts = route((ra[0] - 0.0062, ra[1], ra[2]), (-1, 0, 0), [(-0.118, DY - 0.090, 0.0), (-0.114, DY - 0.150, 0.0), (-0.118, DY - 0.205, 0.0)],
                 (rb[0] - 0.0062, rb[1], rb[2]), (-1, 0, 0), 0.0006, rad=0.011, lead=0.010)
    solid(strip_mesh("ribbon", "ribbon", rpts, 0.022, 0.0012))

    # ---------------------------------------------------------------- cables: each rests on the body and on the cables laid before it
    LAYOUT["cables"] = {}
    order = ("blue", "yellow", "red", "white", "green_a", "green_b", "plug")
    for k in order:
        a, da, b, db = A[k]
        game = k in CABLES
        r = CABLE_R if game else 0.0017
        shade = {"green_a": "rubber_green", "green_b": "rubber_green", "plug": "rubber_dark"}.get(k, "rubber_" + k)
        pts = route(a, da, W[k], b, db, r)
        o = tube(f"cable_{k}", shade, pts, r, group=f"cable_{k}_intact" if game else "body")
        solid(o)
        if not game:
            continue
        # split variant: same path, 16 mm removed in the middle, the two loose ends lifted, short metal tips
        n = len(pts)
        mid = n // 2
        g = f"cable_{k}_split"
        for side, seg in (("a", pts[:mid - 2]), ("b", pts[mid + 2:][::-1])):
            seg = [p.copy() for p in seg]
            m = len(seg)
            for i in range(m):
                t = sstep((i - (m - 7)) / 6.0)
                seg[i].z += 0.011 * t
            tube(f"cable_{k}_split_{side}", shade, seg, r, group=g, ghost=True)
            d = (seg[-1] - seg[-2]).normalized()
            tube(f"cable_{k}_split_{side}_tip", "copper", [seg[-1] - d * 0.0005, seg[-1] + d * 0.005], 0.0009, group=g, sides=8, ghost=True)
        LAYOUT["cables"][k] = tuple(pts[mid])
        # points along the whole cable, for picking it in game (source/tools/cable_paths.py -> shared/cable_paths.lua)
        stride = max(1, n // 14)
        LAYOUT.setdefault("cable_paths", {})[k] = [tuple(p) for p in pts[::stride]] + [tuple(pts[-1])]
    bpy.context.view_layer.update()
    return LAYOUT


def to_meshes():
    """Turn every curve into a mesh object (needed for UV unwrapping and baking)."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    for o in list(S.objects):
        if o.type == "CURVE" and "group" in o.keys():
            me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
            n = bpy.data.objects.new(o.name + "_m", me)
            for k in ("shade", "group", "smooth", "ghost"):
                if k in o.keys():
                    n[k] = o[k]
            S.collection.objects.link(n)
            name = o.name
            bpy.data.objects.remove(o)
            n.name = name
    for o in S.objects:                       # apply remaining modifiers and transforms so every mesh is final, in prop space
        if o.type == "MESH" and "group" in o.keys():
            if o.modifiers:
                realize(o)
            o.data.transform(o.matrix_world)
            o.matrix_world.identity()
    bpy.context.view_layer.update()
