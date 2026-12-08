"""Paint the source images used while baking the abg_prop game prop (system Python: numpy + Pillow).

    python prop_tex.py <cache dir>

Writes PNGs into <cache>:  src.png (key legends as ink on white, caution label, circuit board),
screen_off.png (unlit display with faint segments), screen_on.png (lit amber display).
The final game textures are baked by prop_build.py from these plus procedural materials. Nothing is downloaded.
"""
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prop_mats as D  # noqa: E402


def font(size, bold=True):
    for name in ("consolab.ttf" if bold else "consola.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def centred(d, box, text, size, fill, spacing=2):
    x, y, w, h = box
    f = font(size)
    l, t, r, b = d.multiline_textbbox((0, 0), text, font=f, spacing=spacing, align="center")
    d.multiline_text((x + (w - (r - l)) / 2 - l, y + (h - (b - t)) / 2 - t), text, font=f, fill=fill, spacing=spacing, align="center")


def src():
    rnd = random.Random(7)
    img = Image.new("RGB", (1024, 1024), (255, 255, 255))
    d = ImageDraw.Draw(img)
    ink = (38, 34, 28)
    for k, box in D.REGION.items():
        if k in ("label", "board"):
            continue
        text = {"ON/OFF": "ON\nOFF"}.get(k, k)
        size = 26 if k in ("CANCEL", "CONFIRM") else (30 if len(k) > 1 else 58)
        centred(d, box, text, size, ink)
        if k == "ON/OFF":
            x, y, w, h = box
            d.line([(x + 36, y + 64), (x + w - 36, y + 64)], fill=ink, width=3)
    # worn print: speckle part of the ink away
    a = np.asarray(img, dtype=np.float32) / 255.0
    rs = np.random.default_rng(3)
    wear = np.asarray(Image.fromarray((rs.random((1024, 1024)) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32) / 255.0
    a = np.clip(a + (wear[..., None] > 0.56) * 0.45 * (1.0 - a), 0, 1)
    img = Image.fromarray((a * 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    # caution label
    x, y, w, h = D.REGION["label"]
    d.rectangle([x, y, x + w, y + h], fill=(206, 164, 28))
    d.rectangle([x + 5, y + 5, x + w - 5, y + h - 5], outline=(30, 26, 12), width=3)
    cx = x + w // 2
    d.polygon([(cx, y + 30), (cx - 44, y + 110), (cx + 44, y + 110)], outline=(30, 26, 12), width=7)
    d.rectangle([cx - 4, y + 60, cx + 4, y + 88], fill=(30, 26, 12))
    d.ellipse([cx - 5, y + 93, cx + 5, y + 103], fill=(30, 26, 12))
    col = Image.new("RGB", (h - 150, w), (206, 164, 28))
    centred(ImageDraw.Draw(col), (0, 0, h - 150, w), "CAUTION\nGAME PROP", 30, (30, 26, 12))
    img.paste(col.rotate(90, expand=True), (x, y + 130))
    lab = np.asarray(img.crop((x, y, x + w, y + h)), dtype=np.float32)
    sc = np.asarray(Image.fromarray((rs.random((h, w)) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.0)), dtype=np.float32) / 255.0
    lab = lab * (0.80 + 0.25 * sc[..., None])
    img.paste(Image.fromarray(np.clip(lab, 0, 255).astype(np.uint8)), (x, y))
    d = ImageDraw.Draw(img)
    # circuit board strip
    x, y, w, h = D.REGION["board"]
    d.rectangle([x, y, x + w, y + h], fill=(20, 58, 30))
    for i in range(70):
        px, py = x + rnd.randint(8, w - 60), y + rnd.randint(8, h - 8)
        ln = rnd.randint(20, 120)
        d.line([(px, py), (px + ln, py)], fill=(34, 96, 48), width=2)
        d.line([(px + ln, py), (px + ln, py + rnd.choice([-14, 14]))], fill=(34, 96, 48), width=2)
        d.ellipse([px - 3, py - 3, px + 3, py + 3], fill=(170, 150, 80))
    return img


def segments(d, cx, cy, sx, sy, chars, fill):
    """Draw 7-segment characters; sx/sy = pixels per metre."""
    for dx, ch in zip(D.DIGIT_DX, chars):
        for s in ch:
            hv, bx, by = D.BARS[s]
            w, h = (D.DIGIT_W * 0.82, D.DIGIT_T * 0.9) if hv == "h" else (D.DIGIT_T * 0.9, D.DIGIT_H / 2 * 0.82)
            x0, y0 = cx + (dx + bx - w / 2) * sx, cy - (D.DIGIT_DY + by + h / 2) * sy
            d.rectangle([x0, y0, x0 + w * sx, y0 + h * sy], fill=fill)
    for by in (0.010, -0.010):
        t = D.DIGIT_T
        x0, y0 = cx - t / 2 * sx, cy - (D.DIGIT_DY + by + t / 2) * sy
        d.rectangle([x0, y0, x0 + t * sx, y0 + t * sy], fill=fill)


def screen(lit):
    W, H = 512, 256
    sx, sy = W / D.SCREEN_W, H / D.SCREEN_H
    y, x = np.mgrid[0:H, 0:W]
    dot = ((x % 4 < 3) & (y % 4 < 3)).astype(np.float32)
    u, v = x / (W - 1.0) - 0.5, y / (H - 1.0) - 0.5
    vig = 1.0 - 0.8 * np.clip(np.maximum(np.abs(u), np.abs(v)) - 0.40, 0, 1) * 5.0
    base = np.array([255, 150, 24] if lit else [74, 66, 34], dtype=np.float32)
    a = base[None, None, :] * (0.74 + 0.26 * dot[..., None]) * vig[..., None]
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    ghost = Image.new("L", (W, H), 0)
    segments(ImageDraw.Draw(ghost), W / 2, H / 2, sx, sy, ["abcdefg"] * 4, 255)
    g = np.asarray(ghost, dtype=np.float32)[..., None] / 255.0
    a = np.asarray(img, dtype=np.float32) * (1.0 - (0.10 if lit else 0.16) * g)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def main():
    cache = sys.argv[1]
    os.makedirs(cache, exist_ok=True)
    src().save(os.path.join(cache, "src.png"))
    screen(False).save(os.path.join(cache, "screen_off.png"))
    screen(True).save(os.path.join(cache, "screen_on.png"))
    print("SRC_OK")


main()
