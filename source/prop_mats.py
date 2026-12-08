"""Shared data of the abg_prop game prop (pure Python, no Blender): dimensions, painted-image regions, game shader table.

Textures: the whole prop is baked into ONE atlas (abg_prop_d / _n / _s) stored in the shared dictionary abg_prop_tx.ytd,
so every part has the same texel density and all models share the same three maps.
"""
TXD = "abg_prop_tx"

# ---- main dimensions (metres). X = width, Y = length (display end = +Y), Z = thickness, origin on the back face.
BT = 0.100                                     # body block top
CR, CL, CX, CZ = 0.030, 0.400, 0.175, 0.047    # side tubes
PX, PY, PW, PL, PZ = 0.004, 0.030, 0.176, 0.340, BT + 0.008    # control unit plate
DY = PY + PL / 2 - 0.046                       # display centre (y)
SCREEN_W, SCREEN_H = PW - 0.018, 0.066
SCREEN_Z = PZ + 0.0318
DIGIT_W, DIGIT_H, DIGIT_T = 0.020, 0.040, 0.0045
DIGIT_DX = [(i - 1.5) * 0.034 + (0.006 if i > 1 else -0.006) for i in range(4)]     # relative to the screen centre
DIGIT_DY = -0.003
BARS = {"a": ("h", 0.0, DIGIT_H / 2), "g": ("h", 0.0, 0.0), "d": ("h", 0.0, -DIGIT_H / 2), "f": ("v", -DIGIT_W / 2, DIGIT_H / 4),
        "b": ("v", DIGIT_W / 2, DIGIT_H / 4), "e": ("v", -DIGIT_W / 2, -DIGIT_H / 4), "c": ("v", DIGIT_W / 2, -DIGIT_H / 4)}
STRAPS = ((0.128, 0.046), (-0.170, 0.050))     # (centre y, width)
LAMPS = ("green", "yellow", "orange", "red", "red")
LAMP_RGB = {"green": (40, 255, 70), "yellow": (255, 205, 30), "orange": (255, 120, 20), "red": (255, 30, 20)}

# ---- painted source image (1024 x 1024) used while baking: key legends (ink on white), label, circuit board
KEYS = ["LOCK", "*", "#", "ON/OFF", "1", "2", "3", "4", "5", "6", "7", "8", "9", "/"]
REGION = {k: ((i % 8) * 128, (i // 8) * 128, 128, 128) for i, k in enumerate(KEYS)}
REGION.update({"0": (0, 256, 256, 128), "CANCEL": (256, 256, 128, 256), "CONFIRM": (384, 256, 128, 256),
               "label": (512, 256, 128, 384), "board": (0, 640, 1024, 128)})


def uv_rect(name, edge=2.0):
    """Blender UVs (v = 0 at the bottom of the image) of a region: u0, v0, u1, v1."""
    x, y, w, h = REGION[name]
    return (x + edge) / 1024.0, 1.0 - (y + h - edge) / 1024.0, (x + w - edge) / 1024.0, 1.0 - (y + edge) / 1024.0


# ---- game shaders (see gtaexp.shader_for). All sample the shared atlas.
M = {
    "prop":        dict(kind="pbr", shared=True, tile=1.0, bump=1.0, si=1.0, sf=110.0, fr=0.75, ao=True),
    "prop_glow":   dict(kind="emimg", shared=True, tex="abg_prop_d", tile=1.0, mult=7.0),     # small lights, indicator
    "prop_screen": dict(kind="emimg", shared=True, tex="abg_prop_d", tile=1.0, mult=1.4),     # lit display
}
