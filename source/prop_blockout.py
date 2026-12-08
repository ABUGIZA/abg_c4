"""abg_prop hero prop - BLOCKOUT (shapes and proportions only, no final textures).
Run:  blender -b --python prop_blockout.py -- <out_dir>
Axes: X = width, Y = length (display end = +Y), Z = thickness. Origin on the back face (z = 0).
Every gameplay part is its own object: cable_<colour>_intact / cable_<colour>_split, btn_confirm, btn_cancel, indicator_light, display_digits.
"""
import bpy, sys, math
from mathutils import Vector

OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "."
bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene

# ---------------------------------------------------------------- overall size (metres)
W, L, T = 0.38, 0.45, 0.15


def mat(name, rgb, rough=0.6, metal=0.0, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit:
        b.inputs["Emission Color"].default_value = (*rgb, 1)
        b.inputs["Emission Strength"].default_value = emit
    return m


M = dict(
    canvas=mat("canvas", (0.17, 0.18, 0.07), 0.9), steel=mat("steel", (0.23, 0.24, 0.26), 0.35, 1.0),
    tape=mat("tape", (0.33, 0.33, 0.34), 0.5), black=mat("black", (0.03, 0.03, 0.03), 0.5),
    key=mat("key", (0.78, 0.74, 0.62), 0.5), screen=mat("screen", (1.0, 0.50, 0.06), 0.3, 0, 1.0),
    seg_on=mat("seg_on", (0.05, 0.02, 0.0), 0.4), pcb=mat("pcb", (0.05, 0.14, 0.07), 0.5),
    cover=mat("cover", (0.55, 0.10, 0.07), 0.45), label=mat("label", (0.85, 0.68, 0.10), 0.6),
    ribbon=mat("ribbon", (0.62, 0.62, 0.60), 0.6), red=mat("w_red", (0.75, 0.05, 0.04), 0.45),
    white=mat("w_white", (0.88, 0.88, 0.85), 0.45), yellow=mat("w_yellow", (0.85, 0.65, 0.05), 0.45),
    blue=mat("w_blue", (0.05, 0.22, 0.70), 0.45), green=mat("w_green", (0.05, 0.50, 0.15), 0.45),
    copper=mat("copper", (0.72, 0.40, 0.18), 0.35, 1.0),
    led_r=mat("led_r", (1.0, 0.03, 0.02), 0.3, 0, 4.0), led_y=mat("led_y", (1.0, 0.75, 0.05), 0.3, 0, 2.0),
    led_g=mat("led_g", (0.1, 1.0, 0.15), 0.3, 0, 2.0), confirm=mat("btn_confirm", (0.70, 0.76, 0.60), 0.5),
    cancel=mat("btn_cancel", (0.80, 0.68, 0.58), 0.5),
)


def finish(o, name, m, bevel=0.0, seg=3, smooth=True):
    o.name = name
    o.data.materials.append(M[m])
    if bevel:
        b = o.modifiers.new("bevel", "BEVEL"); b.width = bevel; b.segments = seg; b.limit_method = "ANGLE"
    if smooth:
        for p in o.data.polygons: p.use_smooth = True
    return o


def box(name, m, c, size, bevel=0.002, seg=2, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=c, rotation=rot)
    o = bpy.context.object; o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return finish(o, name, m, bevel, seg)


def cyl(name, m, c, r, length, axis="Y", verts=24, bevel=0.0):
    rot = {"Y": (math.pi / 2, 0, 0), "X": (0, math.pi / 2, 0), "Z": (0, 0, 0)}[axis]
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=length, location=c, rotation=rot)
    return finish(bpy.context.object, name, m, bevel, 3)


def tube(name, m, pts, r=0.0022):
    cu = bpy.data.curves.new(name, "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = r; cu.bevel_resolution = 3; cu.resolution_u = 10
    sp = cu.splines.new("NURBS"); sp.points.add(len(pts) - 1)
    for p, co in zip(sp.points, pts): p.co = (*co, 1)
    sp.use_endpoint_u = True; sp.order_u = min(4, len(pts))
    o = bpy.data.objects.new(name, cu); S.collection.objects.link(o); o.data.materials.append(M[m])
    return o


# ---------------------------------------------------------------- body blocks: 2 x 2 canvas-wrapped
BW, BL, BT = 0.148, 0.214, 0.100
for ix, sx in enumerate((-1, 1)):
    for iy, sy in enumerate((-1, 1)):
        o = box(f"body_block_{ix}{iy}", "canvas", (sx * BW / 2, sy * BL / 2 - 0.004, BT / 2), (BW, BL, BT), bevel=0.034, seg=6)
        tex = bpy.data.textures.new(f"wr{ix}{iy}", "CLOUDS"); tex.noise_scale = 0.05
        d = o.modifiers.new("wrinkle", "DISPLACE"); d.texture = tex; d.strength = 0.006
        s = o.modifiers.new("sub", "SUBSURF"); s.levels = 1; s.render_levels = 1
        o.modifiers.move(2, 1)

# ---------------------------------------------------------------- side side_tubes with end caps and warning labels
CR, CL, CX, CZ = 0.027, 0.400, 0.172, 0.046
for sx in (-1, 1):
    n = "L" if sx < 0 else "R"
    cyl(f"side_tube_{n}", "steel", (sx * CX, -0.01, CZ), CR, CL, bevel=0.004)
    for sy in (-1, 1):
        cyl(f"side_tube_{n}_cap{sy}", "steel", (sx * CX, -0.01 + sy * (CL / 2 + 0.010), CZ), CR * 0.72, 0.022, bevel=0.006)
        cyl(f"side_tube_{n}_ring{sy}", "black", (sx * CX, -0.01 + sy * (CL / 2 - 0.035), CZ), CR * 1.06, 0.010)
    box(f"label_{n}", "label", (sx * (CX + 0.004), 0.02, CZ + CR * 0.94), (0.026, 0.075, 0.003), bevel=0.0)
    box(f"clight_{n}", "black", (sx * CX, -0.115, CZ + CR + 0.004), (0.040, 0.036, 0.022), bevel=0.003)

# ---------------------------------------------------------------- tape straps: continuous bands following the cross-section
def band(name, y, width, half_top=0.118):
    prof = []
    for k in range(0, 13):                                   # around the left tube: from underneath, over the outside, to the top
        a = math.radians(250 - k * 15)
        prof.append((-CX + (CR + 0.002) * math.cos(a), CZ + (CR + 0.002) * math.sin(a)))
    prof += [(-CX + 0.030, CZ + CR + 0.012), (-half_top - 0.012, BT - 0.010), (-half_top, BT + 0.0025), (-0.04, BT + 0.004), (0.0, BT + 0.0015)]
    prof = prof + [(-x, z) for x, z in reversed(prof[:-1])]
    verts, faces = [], []
    for x, z in prof: verts += [(x, y - width / 2, z), (x, y + width / 2, z)]
    for i in range(len(prof) - 1): faces.append((2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2))
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); me.update()
    o = bpy.data.objects.new(name, me); S.collection.objects.link(o)
    sol = o.modifiers.new("thick", "SOLIDIFY"); sol.thickness = 0.003; sol.offset = 1
    return finish(o, name, "tape")


band("strap_top", 0.128, 0.046)
band("strap_bottom", -0.150, 0.050)
box("strap_vertical", "tape", (0.004, -0.188, BT + 0.006), (0.050, 0.070, 0.004), bevel=0.001)

# ---------------------------------------------------------------- control unit: plate, display, board, keypad
PX, PY, PW, PL, PZ = 0.004, 0.040, 0.176, 0.320, BT + 0.008
box("unit_plate", "black", (PX, PY, PZ + 0.006), (PW, PL, 0.012), bevel=0.003)
DY = PY + PL / 2 - 0.046
box("display_frame", "black", (PX, DY, PZ + 0.020), (PW + 0.006, 0.090, 0.022), bevel=0.003)
box("display_screen", "screen", (PX, DY, PZ + 0.0315), (PW - 0.018, 0.066, 0.002), bevel=0.0)
box("board", "pcb", (PX, DY - 0.060, PZ + 0.013), (PW - 0.006, 0.026, 0.004), bevel=0.0)
for i in range(4):
    box(f"chip_{i}", "black", (PX - 0.060 + i * 0.040, DY - 0.060, PZ + 0.017), (0.022, 0.010, 0.004), bevel=0.0005)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0045, location=(PX + 0.012, DY - 0.060, PZ + 0.018), segments=16, ring_count=8)
finish(bpy.context.object, "indicator_light", "led_r")

# 7-segment timer "05:00" on the screen (each digit = 7 bars; lit bars dark on amber like the reference LCD)
SEG = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg"}
dw, dh, th = 0.020, 0.040, 0.0045
bars = {"a": (0, dh / 2, dw, th), "g": (0, 0, dw, th), "d": (0, -dh / 2, dw, th), "f": (-dw / 2, dh / 4, th, dh / 2), "b": (dw / 2, dh / 4, th, dh / 2),
        "e": (-dw / 2, -dh / 4, th, dh / 2), "c": (dw / 2, -dh / 4, th, dh / 2)}
parts = []
for i, ch in enumerate("0500"):
    cx = PX + (i - 1.5) * 0.034 + (0.006 if i > 1 else -0.006)
    for s in SEG[ch]:
        bx, by, bw, bh = bars[s]
        parts.append(box("seg", "seg_on", (cx + bx, DY + by - 0.004, PZ + 0.033), (bw * 0.85, bh * 0.85, 0.001), bevel=0.0))
for dy in (0.008, -0.012):
    parts.append(box("seg", "seg_on", (PX, DY + dy - 0.002, PZ + 0.033), (th, th, 0.001), bevel=0.0))
bpy.ops.object.select_all(action="DESELECT")
for p in parts: p.select_set(True)
bpy.context.view_layer.objects.active = parts[0]; bpy.ops.object.join(); parts[0].name = "display_digits"

# keypad: 4 columns x 5 rows. Right column tall keys are the two gameplay buttons (CANCEL above, CONFIRM below)
KW, KH, KZ = 0.036, 0.036, PZ + 0.019
kx0, ky0 = PX - PW / 2 + 0.026, DY - 0.100
pitch_x, pitch_y = 0.0415, 0.0425
labels = [["LOCK", "*", "#", "ONOFF"], ["1", "2", "3", None], ["4", "5", "6", None], ["7", "8", "9", None]]
for r, row in enumerate(labels):
    for c, lab in enumerate(row):
        if lab: box(f"key_{lab}", "key", (kx0 + c * pitch_x, ky0 - r * pitch_y, KZ), (KW, KH, 0.014), bevel=0.004, seg=3)
box("key_0", "key", (kx0 + 0.5 * pitch_x, ky0 - 4 * pitch_y, KZ), (KW + pitch_x, KH, 0.014), bevel=0.004, seg=3)
box("key_slash", "key", (kx0 + 2 * pitch_x, ky0 - 4 * pitch_y, KZ), (KW, KH, 0.014), bevel=0.004, seg=3)
box("btn_cancel", "cancel", (kx0 + 3 * pitch_x, ky0 - 1.5 * pitch_y, KZ), (KW, KH + pitch_y, 0.014), bevel=0.004, seg=3)
box("btn_confirm", "confirm", (kx0 + 3 * pitch_x, ky0 - 3.5 * pitch_y, KZ), (KW, KH + pitch_y, 0.014), bevel=0.004, seg=3)

# ---------------------------------------------------------------- top end: indicator lights, cell, plug
TY = L / 2 - 0.012
box("light_bar", "black", (PX + 0.004, 0.214, BT - 0.018), (0.112, 0.020, 0.034), bevel=0.002)
for i, m in enumerate(("led_g", "led_y", "led_y", "led_r", "led_r")):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0085, location=(PX - 0.036 + i * 0.020, 0.226, BT - 0.010), segments=16, ring_count=8)
    finish(bpy.context.object, f"light_{i}", m)
cyl("cell", "steel", (PX + 0.004, 0.226, BT - 0.030), 0.0065, 0.050, axis="X")
cyl("cell_tip", "copper", (PX + 0.032, 0.226, BT - 0.030), 0.003, 0.006, axis="X")
cyl("plug", "blue", (0.006, -L / 2 + 0.030, BT + 0.012), 0.006, 0.040, axis="Y")
tube("plug_lead", "black", [(0.006, -L / 2 + 0.05, BT + 0.012), (0.006, -L / 2 + 0.01, BT + 0.004), (0.06, -L / 2 - 0.006, 0.05), (0.15, -L / 2 + 0.01, 0.04), (CX, -L / 2 + 0.02, CZ)], 0.0028)

# ---------------------------------------------------------------- switch with red flip cover (top-left corner)
box("switch_base", "black", (-CX + 0.012, 0.165, BT + 0.004), (0.060, 0.070, 0.030), bevel=0.003)
box("switch_cover", "cover", (-CX + 0.020, 0.186, BT + 0.038), (0.046, 0.052, 0.032), bevel=0.008, seg=4, rot=(-0.35, 0, 0))

# ---------------------------------------------------------------- ribbon cable (board -> left edge of keypad)
rb = [(PX - 0.050, DY - 0.066, PZ + 0.018), (PX - 0.085, DY - 0.060, PZ + 0.030), (-0.118, DY - 0.085, BT + 0.012), (-0.110, DY - 0.150, BT + 0.008),
      (-0.122, DY - 0.200, BT + 0.008), (PX - PW / 2 - 0.004, DY - 0.235, PZ + 0.008)]
rib = tube("ribbon_cable", "ribbon", rb, 0.0); rib.data.bevel_depth = 0; rib.data.extrude = 0.011; rib.data.offset = 0
rib.data.twist_mode = "Z_UP"

# ---------------------------------------------------------------- the four gameplay wires (intact + cut), plus decorative green leads
zt = BT + 0.050
CABLES = {
    "red":    [(PX + 0.030, DY + 0.040, PZ + 0.024), (PX + 0.040, DY + 0.085, zt + 0.045), (0.105, DY + 0.030, zt + 0.020), (0.118, 0.050, BT + 0.020), (0.105, -0.030, BT + 0.012), (0.060, -0.165, BT + 0.012), (0.020, -0.185, BT + 0.010)],
    "yellow": [(PX - 0.020, DY + 0.040, PZ + 0.024), (PX - 0.010, DY + 0.095, zt + 0.050), (0.085, DY + 0.075, zt + 0.040), (0.140, 0.120, BT + 0.030), (0.150, 0.020, BT + 0.004), (CX - 0.010, -0.060, CZ + CR + 0.006)],
    "blue":   [(PX + PW / 2 - 0.004, 0.060, PZ + 0.006), (0.125, 0.075, BT + 0.022), (0.150, 0.030, BT + 0.012), (0.128, -0.020, BT + 0.016), (0.150, -0.070, BT + 0.004), (CX - 0.008, -0.105, CZ + CR + 0.012)],
    "white":  [(PX - PW / 2 + 0.004, -0.120, PZ + 0.006), (-0.118, -0.110, BT + 0.020), (-0.146, -0.060, BT + 0.012), (-0.150, 0.010, BT + 0.006), (-0.140, 0.080, BT + 0.014), (-CX + 0.020, 0.135, BT + 0.012)],
}


def split(pts):
    """Cut version: two stubs with a gap in the middle, loose ends lifted and bare copper tips."""
    k = len(pts) // 2
    a, b = Vector(pts[k - 1]), Vector(pts[k])
    mid = (a + b) / 2; d = (b - a).normalized()
    e1 = mid - d * 0.012 + Vector((0, 0, 0.022)); e2 = mid + d * 0.012 + Vector((0, 0, 0.016))
    return list(pts[:k]) + [tuple(e1)], [tuple(e2)] + list(pts[k:]), e1, e2


for col, pts in CABLES.items():
    tube(f"cable_{col}_intact", col, pts)
    p1, p2, e1, e2 = split(pts)
    a = tube(f"cable_{col}_split", col, p1); b = tube(f"cable_{col}_split_b", col, p2); b.parent = a
    for j, e in enumerate((e1, e2)):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0016, location=e, segments=8, ring_count=6)
        t = finish(bpy.context.object, f"cable_{col}_split_tip{j}", "copper"); t.parent = a
    for o in [a, b] + list(a.children): o.hide_render = True; o.hide_viewport = True
tube("lead_green_a", "green", [(PX + PW / 2 - 0.004, -0.040, PZ + 0.006), (0.115, -0.030, BT + 0.018), (0.135, -0.100, BT + 0.010), (0.070, -0.190, BT + 0.012), (0.030, -0.200, BT + 0.004)], 0.0018)
tube("lead_green_b", "green", [(PX - 0.040, -0.150, PZ + 0.004), (-0.050, -0.195, BT + 0.012), (-0.110, -0.170, BT + 0.012), (-0.150, -0.120, BT + 0.004)], 0.0018)

# ---------------------------------------------------------------- report + save
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
lo, hi = Vector((9, 9, 9)), Vector((-9, -9, -9))
for o in S.objects:
    if o.hide_render or o.type not in ("MESH", "CURVE"): continue
    ev = o.evaluated_get(dg); me = ev.to_mesh()
    for v in me.vertices:
        w = ev.matrix_world @ v.co
        lo = Vector(map(min, lo, w)); hi = Vector(map(max, hi, w))
    ev.to_mesh_clear()
print("BLOCKOUT size X %.3f  Y %.3f  Z %.3f  | min z %.4f | objects %d" % (hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, lo.z, len(S.objects)))

# ---------------------------------------------------------------- renders (three reference angles + cut-wire state)
w = bpy.data.worlds.new("w"); S.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.012, 0.012, 0.014, 1)
for nm, loc, e in (("key", (0.6, -0.5, 1.0), 14), ("fill", (-0.8, 0.3, 0.6), 4), ("rim", (0.1, 0.9, 0.5), 8)):
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = e; ld.size = 0.8
    lo_ = bpy.data.objects.new(nm, ld); lo_.location = loc; S.collection.objects.link(lo_)
    lo_.rotation_euler = (Vector((0, 0, 0.05)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); S.collection.objects.link(cam); S.camera = cam; cam.data.lens = 70
for eng in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
    try: S.render.engine = eng; break
    except Exception: pass
S.render.resolution_x, S.render.resolution_y = 1400, 1100
S.view_settings.view_transform = "Standard"


def shot(name, pos):
    cam.location = pos
    cam.rotation_euler = (Vector((0, 0, 0.06)) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
    S.render.filepath = f"{OUT}/{name}.png"; bpy.ops.render.render(write_still=True)


shot("abg_prop_top", (0.0, -0.02, 1.25))
shot("abg_prop_threequarter", (0.62, -0.75, 0.80))
shot("abg_prop_low_back", (-0.55, 0.95, 0.42))
for col in CABLES:      # cut state
    bpy.data.objects[f"cable_{col}_intact"].hide_render = True
    a = bpy.data.objects[f"cable_{col}_split"]
    for o in [a] + list(a.children): o.hide_render = False
shot("abg_prop_cables_split", (0.62, -0.75, 0.80))
for o in list(S.objects):
    if o.type in ("MESH", "CURVE"): o.name = "abg_prop_" + o.name
for n in ("cable_red_intact", "cable_white_intact", "cable_yellow_intact", "cable_blue_intact", "cable_red_split", "cable_white_split", "cable_yellow_split", "cable_blue_split",
          "btn_confirm", "btn_cancel", "indicator_light", "display_digits"):
    print("PART", "abg_prop_" + n, "OK" if "abg_prop_" + n in bpy.data.objects else "MISSING")
bpy.ops.wm.save_as_mainfile(filepath=f"{OUT}/abg_prop_blockout.blend")
print("BLOCKOUT_OK")
