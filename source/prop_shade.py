"""Procedural material recipes for the abg_prop game prop (Blender Cycles node graphs).

Each recipe gives: colour, gloss, specular intensity and a height for the normal map. finish() then adds what makes
parts look seated and used: dirt gathered in the gaps (ambient occlusion) and lighter wear on exposed edges.
The same graphs are used for the review renders and for baking the game textures (prop_bake.py).
Coordinates are prop-space metres, so every pattern has the same scale on every part.
"""
import math
import os

import bpy

CACHE = "."
_mats = {}


class G:
    def __init__(self, name):
        self.mat = bpy.data.materials.new(name)
        self.mat.use_nodes = True
        self.nt = self.mat.node_tree
        self.nt.nodes.clear()
        self.P = self.new("ShaderNodeTexCoord").outputs["Object"]
        self.N = self.new("ShaderNodeNewGeometry").outputs["Normal"]

    def new(self, kind, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def link(self, a, b):
        self.nt.links.new(a, b)

    def put(self, sock, v):
        if isinstance(v, (int, float)):
            sock.default_value = float(v)
        elif isinstance(v, tuple):
            sock.default_value = (*v, 1.0) if len(sock.default_value) == 4 and len(v) == 3 else v
        else:
            self.link(v, sock)

    def m(self, op, a, b=0.0, c=0.0, clamp=False):
        n = self.new("ShaderNodeMath", operation=op, use_clamp=clamp)
        self.put(n.inputs[0], a)
        self.put(n.inputs[1], b)
        self.put(n.inputs[2], c)
        return n.outputs[0]

    def mix(self, fac, a, b, blend="MIX"):
        n = self.new("ShaderNodeMix", data_type="RGBA", blend_type=blend)
        self.put(n.inputs[0], fac)
        self.put(n.inputs[6], a)
        self.put(n.inputs[7], b)
        return n.outputs[2]

    def scaled(self, scale, vec=None):
        n = self.new("ShaderNodeMapping")
        self.link(vec or self.P, n.inputs["Vector"])
        n.inputs["Scale"].default_value = scale if isinstance(scale, tuple) else (scale,) * 3
        return n.outputs["Vector"]

    def noise(self, scale, detail=2.0, rough=0.5, stretch=None):
        n = self.new("ShaderNodeTexNoise")
        self.link(self.scaled(stretch) if stretch else self.P, n.inputs["Vector"])
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        return n.outputs[0]

    def xyz(self, vec=None):
        n = self.new("ShaderNodeSeparateXYZ")
        self.link(vec or self.P, n.inputs[0])
        return n.outputs

    def band(self, v, lo, hi):
        """0..1 ramp of v between lo and hi."""
        n = self.new("ShaderNodeMapRange")
        self.put(n.inputs["Value"], v)
        n.inputs["From Min"].default_value, n.inputs["From Max"].default_value = lo, hi
        return n.outputs[0]

    def image(self, file, uv="src"):
        img = bpy.data.images.get(file) or bpy.data.images.load(os.path.join(CACHE, file))
        n = self.new("ShaderNodeTexImage", image=img)
        u = self.new("ShaderNodeUVMap", uv_map=uv)
        self.link(u.outputs[0], n.inputs["Vector"])
        return n.outputs["Color"]

    def finish(self, col, gloss, spec, height=None, metal=0.0, dirt=0.6, dirt_col=(0.20, 0.17, 0.12), wear=0.0, wear_col=(0.5, 0.5, 0.5),
               wear_gloss=0.0, ao_dist=0.012, bump=1.0, emissive=False):
        if not emissive:
            if dirt > 0:
                ao = self.new("ShaderNodeAmbientOcclusion", samples=12)
                ao.inputs["Distance"].default_value = ao_dist
                grime = self.m("MULTIPLY", self.band(ao.outputs["AO"], 0.80, 0.30), self.band(self.noise(140.0, 3.0), 0.25, 0.75), clamp=True)
                col = self.mix(self.m("MULTIPLY", grime, dirt), col, self.mix(0.75, col, dirt_col, "MULTIPLY"))
                gloss = self.m("MULTIPLY", gloss, self.m("SUBTRACT", 1.0, self.m("MULTIPLY", grime, 0.6)))
            if wear > 0:
                bv = self.new("ShaderNodeBevel", samples=6)
                bv.inputs["Radius"].default_value = 0.0016
                d = self.new("ShaderNodeVectorMath", operation="DOT_PRODUCT")
                self.link(bv.outputs[0], d.inputs[0])
                self.link(self.N, d.inputs[1])
                edge = self.band(d.outputs["Value"], 0.985, 0.90)
                edge = self.m("MULTIPLY", edge, self.band(self.noise(260.0, 3.0), 0.30, 0.65), clamp=True)
                edge = self.m("MULTIPLY", edge, wear, clamp=True)
                col = self.mix(edge, col, wear_col)
                if wear_gloss:
                    gloss = self.m("ADD", gloss, self.m("MULTIPLY", edge, wear_gloss), clamp=True)
        bsdf = self.new("ShaderNodeBsdfPrincipled", name="BSDF")
        self.put(bsdf.inputs["Base Color"], col)
        self.put(bsdf.inputs["Roughness"], self.m("SUBTRACT", 1.0, gloss, clamp=True))
        bsdf.inputs["Metallic"].default_value = metal
        if emissive:
            self.put(bsdf.inputs["Emission Color"], col)
            bsdf.inputs["Emission Strength"].default_value = 3.0
        if height is not None:
            b = self.new("ShaderNodeBump")
            b.inputs["Strength"].default_value = bump
            b.inputs["Distance"].default_value = 1.0
            self.put(b.inputs["Height"], height)
            self.link(b.outputs[0], bsdf.inputs["Normal"])
        ecol = self.new("ShaderNodeEmission", name="E_COL")
        self.put(ecol.inputs["Color"], col)
        sp = self.new("ShaderNodeCombineXYZ")
        self.put(sp.inputs[0], spec)
        self.put(sp.inputs[1], gloss)
        sp.inputs[2].default_value = 0.5
        espec = self.new("ShaderNodeEmission", name="E_SPEC")
        self.link(sp.outputs[0], espec.inputs["Color"])
        out = self.new("ShaderNodeOutputMaterial", name="OUT")
        self.link(bsdf.outputs[0], out.inputs["Surface"])
        self.new("ShaderNodeTexImage", name="BAKE")
        return self.mat


def plastic(g, rgb, rgb2, gloss, spec, grain=0.00004, scratch=0.12, scratch_col=(0.3, 0.3, 0.3), **kw):
    col = g.mix(g.noise(55.0, 3.0), rgb, rgb2)
    sc = g.band(g.noise(700.0, 1.0, stretch=(1.0, 0.02, 1.0)), 0.70, 0.74)
    sc2 = g.band(g.noise(600.0, 1.0, stretch=(0.03, 1.0, 1.0)), 0.72, 0.76)
    scr = g.m("MULTIPLY", g.m("MAXIMUM", sc, sc2), scratch, clamp=True)
    col = g.mix(scr, col, scratch_col)
    h = g.m("SUBTRACT", g.m("MULTIPLY", g.noise(2200.0, 2.0), grain), g.m("MULTIPLY", scr, 0.0002))
    return g.finish(col, gloss, spec, h, **kw)


RUBBER = {"red": (0.40, 0.025, 0.02), "white": (0.60, 0.60, 0.56), "yellow": (0.58, 0.40, 0.03), "blue": (0.025, 0.09, 0.42),
          "green": (0.03, 0.28, 0.07), "dark": (0.018, 0.018, 0.02)}
LENS = {"green": (0.02, 0.22, 0.04), "yellow": (0.32, 0.24, 0.02), "orange": (0.34, 0.12, 0.01), "red": (0.30, 0.02, 0.015)}
GLOW = {"green": (0.10, 1.0, 0.18), "yellow": (1.0, 0.78, 0.10), "orange": (1.0, 0.42, 0.05), "red": (1.0, 0.07, 0.04)}


def make(kind):
    if kind in _mats:
        return _mats[kind]
    g = G("abg_prop_" + kind)
    two_pi = 2 * math.pi
    if kind == "canvas":
        x, y, z = g.xyz()
        f = two_pi / 0.0024
        sx, sy, sz = g.m("SINE", g.m("MULTIPLY", x, f)), g.m("SINE", g.m("MULTIPLY", y, f)), g.m("SINE", g.m("MULTIPLY", z, f))
        weave = g.m("ADD", g.m("ADD", g.m("MULTIPLY", sx, sy), g.m("MULTIPLY", sy, sz)), g.m("MULTIPLY", sz, sx))
        col = g.mix(g.noise(22.0, 4.0), (0.150, 0.158, 0.062), (0.082, 0.090, 0.040))
        col = g.mix(g.band(weave, -1.0, 1.0), g.mix(0.35, col, (0.0, 0.0, 0.0)), col)
        fray = g.m("MULTIPLY", g.band(g.noise(1500.0, 1.0), 0.66, 0.72), 0.35, clamp=True)
        col = g.mix(fray, col, (0.30, 0.31, 0.19))
        h = g.m("ADD", g.m("MULTIPLY", weave, 0.00022), g.m("MULTIPLY", g.noise(160.0, 3.0), 0.0005))
        m = g.finish(col, 0.10, 0.12, h, dirt=0.75, wear=0.55, wear_col=(0.27, 0.28, 0.16), ao_dist=0.02)
    elif kind == "thread":
        col = g.mix(g.noise(900.0), (0.44, 0.42, 0.29), (0.30, 0.28, 0.18))
        m = g.finish(col, 0.12, 0.12, g.m("MULTIPLY", g.noise(3000.0), 0.0001), dirt=0.5)
    elif kind == "tape":
        x, y, z = g.xyz()
        ribs = g.m("SINE", g.m("MULTIPLY", y, two_pi / 0.0016))
        crease = g.noise(60.0, 3.0, stretch=(1.0, 6.0, 1.0))
        col = g.mix(crease, (0.25, 0.25, 0.26), (0.37, 0.37, 0.38))
        col = g.mix(g.band(ribs, -1.0, 1.0), g.mix(0.12, col, (0.0, 0.0, 0.0)), col)
        h = g.m("ADD", g.m("MULTIPLY", ribs, 0.00007), g.m("MULTIPLY", crease, 0.0007))
        m = g.finish(col, g.m("ADD", 0.30, g.m("MULTIPLY", crease, 0.2)), 0.35, h, dirt=0.6, wear=0.5, wear_col=(0.48, 0.48, 0.49), ao_dist=0.008)
    elif kind == "steel":
        brush = g.noise(30.0, 2.0, stretch=(1.0, 90.0, 1.0))
        col = g.mix(brush, (0.20, 0.21, 0.23), (0.36, 0.37, 0.39))
        col = g.mix(g.band(g.noise(40.0, 4.0), 0.55, 0.8), col, (0.13, 0.12, 0.11))
        m = g.finish(col, g.m("ADD", 0.48, g.m("MULTIPLY", brush, 0.22)), 0.85, g.m("MULTIPLY", brush, 0.00012), metal=1.0, dirt=0.85,
                     dirt_col=(0.10, 0.09, 0.08), wear=0.7, wear_col=(0.62, 0.63, 0.65), wear_gloss=0.2)
    elif kind == "copper":
        col = g.mix(g.noise(300.0), (0.62, 0.30, 0.12), (0.40, 0.20, 0.09))
        m = g.finish(col, 0.6, 0.85, g.m("MULTIPLY", g.noise(2000.0), 0.00004), metal=1.0, dirt=0.5)
    elif kind == "paint":
        m = plastic(g, (0.028, 0.029, 0.032), (0.045, 0.046, 0.050), 0.50, 0.45, scratch=0.25, scratch_col=(0.22, 0.22, 0.23), dirt=0.6,
                    dirt_col=(0.30, 0.26, 0.20), wear=0.9, wear_col=(0.40, 0.40, 0.42), wear_gloss=0.25)
    elif kind == "black":
        m = plastic(g, (0.022, 0.022, 0.024), (0.036, 0.036, 0.038), 0.42, 0.35, scratch=0.15, scratch_col=(0.14, 0.14, 0.14), dirt=0.6,
                    dirt_col=(0.32, 0.28, 0.22), wear=0.5, wear_col=(0.14, 0.14, 0.15))
    elif kind == "cover":
        m = plastic(g, (0.40, 0.03, 0.02), (0.30, 0.02, 0.015), 0.72, 0.6, scratch=0.25, scratch_col=(0.62, 0.20, 0.16), dirt=0.5, wear=0.5,
                    wear_col=(0.62, 0.16, 0.12))
    elif kind == "key":
        col = g.mix(g.noise(40.0, 3.0), (0.62, 0.57, 0.42), (0.52, 0.45, 0.28))
        ink = g.image("src.png")
        up = g.band(g.xyz(g.N)[2], 0.55, 0.75)
        col = g.mix(up, col, g.mix(1.0, col, ink, "MULTIPLY"))
        scr = g.m("MULTIPLY", g.band(g.noise(650.0, 1.0, stretch=(1.0, 0.03, 1.0)), 0.72, 0.76), 0.2, clamp=True)
        col = g.mix(scr, col, (0.74, 0.70, 0.56))
        h = g.m("SUBTRACT", g.m("MULTIPLY", g.noise(2400.0, 2.0), 0.00004), g.m("MULTIPLY", scr, 0.00015))
        m = g.finish(col, 0.52, 0.5, h, dirt=0.9, dirt_col=(0.22, 0.17, 0.10), wear=0.6, wear_col=(0.72, 0.68, 0.54), wear_gloss=0.2, ao_dist=0.016)
    elif kind in ("label", "board", "screen_off", "screen_on"):
        file = {"label": "src.png", "board": "src.png", "screen_off": "screen_off.png", "screen_on": "screen_on.png"}[kind]
        col = g.image(file)
        if kind == "screen_on":
            m = g.finish(col, 0.9, 0.8, emissive=True)
        else:
            gl = {"label": 0.35, "board": 0.45, "screen_off": 0.90}[kind]
            m = g.finish(col, gl, 0.8 if kind == "screen_off" else 0.3, g.m("MULTIPLY", g.noise(1800.0), 0.00003), dirt=0.5, ao_dist=0.006)
    elif kind == "ribbon":
        u = g.xyz(g.new("ShaderNodeUVMap", uv_map="src").outputs[0])[0]
        ridge = g.m("SINE", g.m("MULTIPLY", u, two_pi))
        col = g.mix(g.band(u, 0.95, 1.0), (0.42, 0.03, 0.02), g.mix(g.band(ridge, -1.0, 1.0), (0.36, 0.36, 0.35), (0.52, 0.52, 0.50)))
        m = g.finish(col, 0.28, 0.2, g.m("MULTIPLY", ridge, 0.00025), dirt=0.5, ao_dist=0.006)
    elif kind.startswith("rubber_"):
        rgb = RUBBER[kind[7:]]
        col = g.mix(g.noise(120.0, 3.0), rgb, tuple(c * 0.72 for c in rgb))
        dust = g.m("MULTIPLY", g.m("MULTIPLY", g.band(g.xyz(g.N)[2], 0.2, 0.9), g.band(g.noise(400.0, 3.0), 0.35, 0.8)), 0.16, clamp=True)
        col = g.mix(dust, col, (0.50, 0.47, 0.40))
        m = g.finish(col, 0.22, 0.15, g.m("MULTIPLY", g.noise(2600.0, 2.0), 0.00005), dirt=0.6, ao_dist=0.006)
    elif kind.startswith("lens_"):
        rgb = LENS[kind[5:]]
        col = g.mix(g.noise(200.0), rgb, tuple(c * 0.6 for c in rgb))
        m = g.finish(col, 0.85, 0.7, dirt=0.4, ao_dist=0.006)
    elif kind.startswith("glow_"):
        m = g.finish(GLOW[kind[5:]], 0.85, 0.7, emissive=True)
    elif kind == "ink":
        m = g.finish((0.03, 0.016, 0.005), 0.3, 0.2, dirt=0.0)
    else:
        raise ValueError(kind)
    _mats[kind] = m
    return m


def apply(scene, cache):
    global CACHE
    CACHE = cache
    for o in scene.objects:
        if o.type == "MESH" and "shade" in o.keys():
            o.data.materials.clear()
            o.data.materials.append(make(o["shade"]))
            for p in o.data.polygons:
                p.use_smooth = True
            try:
                o.data.set_sharp_from_angle(angle=math.radians(o["smooth"]))
            except Exception:
                pass
