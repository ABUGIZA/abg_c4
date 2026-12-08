"""Procedural, tileable textures for abg_safehouse (numpy only) + DDS (DXT1/DXT5) writer.

Every material is generated here, so the resource ships no third-party texture.
Each maker returns (diffuse RGB float 0..1, height float 0..1, spec RGB float 0..1) at size N.
Spec map channels as GTA's normal_spec shader reads them: R = intensity, G = gloss (falloff), B = fresnel.
"""
import struct

import numpy as np

N = 1024


# ----------------------------------------------------------------------------- noise helpers
def fnoise(n=N, beta=2.0, seed=0, sx=1.0, sy=1.0):
    """Tileable fractal noise 0..1 (FFT filtered). sx/sy > 1 stretch features along x/y."""
    rng = np.random.default_rng(seed)
    fx = np.fft.fftfreq(n)[None, :] * sx
    fy = np.fft.fftfreq(n)[:, None] * sy
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1.0
    spec = (rng.normal(size=(n, n)) + 1j * rng.normal(size=(n, n))) / f ** (beta / 2.0)
    spec[0, 0] = 0
    a = np.real(np.fft.ifft2(spec))
    a -= a.min()
    return a / a.max()


def white(n=N, seed=0):
    return np.random.default_rng(seed).random((n, n))


def blur(a, r):
    """Tileable gaussian blur."""
    n = a.shape[0]
    fx = np.fft.fftfreq(n)[None, :]
    fy = np.fft.fftfreq(a.shape[1] if a.ndim > 1 else n)[:, None]
    g = np.exp(-2 * (np.pi * r) ** 2 * (fx * fx + fy * fy))
    return np.real(np.fft.ifft2(np.fft.fft2(a) * g))


def norm(a):
    a = a - a.min()
    m = a.max()
    return a / m if m > 0 else a


def lerp(a, b, t):
    return a + (b - a) * t


def col(rgb):
    return np.array(rgb, dtype=np.float64) / 255.0


def tint(base, var, amt):
    """base colour (3,) modulated by a 0..1 map: darker/lighter by +-amt."""
    return np.clip(col(base)[None, None, :] * (1.0 + (var[..., None] - 0.5) * 2.0 * amt), 0, 1)


def grid(n=N):
    y, x = np.mgrid[0:n, 0:n] / float(n)
    return x, y


def spec_map(intensity, gloss, fresnel=0.5):
    n = intensity.shape[0]
    out = np.zeros((n, n, 3))
    out[..., 0] = np.clip(intensity, 0, 1)
    out[..., 1] = np.clip(gloss, 0, 1) if isinstance(gloss, np.ndarray) else gloss
    out[..., 2] = fresnel
    return out


# ----------------------------------------------------------------------------- materials
def stucco(seed=1):
    big = fnoise(beta=2.6, seed=seed)
    mid = fnoise(beta=1.6, seed=seed + 1)
    fine = white(seed=seed + 2)
    trowel = fnoise(beta=2.2, seed=seed + 3, sx=3.0)          # sweeping trowel marks
    h = norm(0.45 * mid + 0.35 * np.abs(trowel - 0.5) * 2 + 0.2 * blur(fine, 1.2))
    d = tint((216, 192, 152), norm(0.6 * big + 0.4 * h), 0.10)
    d *= (0.94 + 0.06 * fine[..., None])
    return d, h, spec_map(0.10 + 0.05 * h, 0.15)


def plaster(seed=5, rgb=(226, 210, 184)):
    big = fnoise(beta=2.8, seed=seed)
    fine = blur(white(seed=seed + 1), 1.0)
    h = norm(0.7 * fnoise(beta=2.0, seed=seed + 2) + 0.3 * norm(fine))
    d = tint(rgb, norm(0.8 * big + 0.2 * norm(fine)), 0.035)
    return d, h, spec_map(0.08 + 0.03 * h, 0.2)


def concrete(seed=9, rgb=(150, 145, 136), cloud=0.10, pits=0.5, gloss=0.2, intensity=0.15):
    big = fnoise(beta=2.9, seed=seed)
    mid = fnoise(beta=2.0, seed=seed + 1)
    w = white(seed=seed + 2)
    pit = blur((w > 0.9985).astype(float), 1.6)
    pit = np.clip(pit / (pit.max() + 1e-9) * 3.0, 0, 1) * pits
    h = norm(0.55 * mid + 0.25 * big - 0.9 * pit + 0.08 * blur(w, 0.8))
    d = tint(rgb, norm(0.65 * big + 0.35 * mid), cloud)
    d *= (1.0 - 0.35 * pit[..., None])
    d *= (0.96 + 0.04 * w[..., None])
    return d, h, spec_map(intensity * (0.7 + 0.6 * big), gloss)


def troweled(seed=13):
    """Warm, smooth hand-troweled concrete (stairwell walls, hidden door, panel)."""
    big = fnoise(beta=3.2, seed=seed)
    sweep = fnoise(beta=2.6, seed=seed + 1, sy=2.5)
    fine = blur(white(seed=seed + 2), 0.9)
    v = norm(0.55 * big + 0.45 * sweep)
    d = tint((128, 112, 88), v, 0.13)
    d *= (0.97 + 0.03 * norm(fine)[..., None])
    h = norm(0.6 * sweep + 0.3 * big + 0.1 * norm(fine))
    return d, h, spec_map(0.16 + 0.10 * v, 0.32)


def concrete_dark(seed=17):
    """Board-formed dark concrete: 4 x 2 panels per tile with seams and tie holes."""
    d, h, s = concrete(seed, rgb=(84, 79, 72), cloud=0.14, pits=0.7, gloss=0.22, intensity=0.14)
    x, y = grid()
    seam = np.zeros((N, N))
    for k in range(4):
        seam = np.maximum(seam, np.exp(-((np.abs(((x - k / 4.0 + 0.5) % 1.0) - 0.5)) / 0.0018) ** 2))
    for k in range(2):
        seam = np.maximum(seam, np.exp(-((np.abs(((y - k / 2.0 + 0.5) % 1.0) - 0.5)) / 0.0018) ** 2))
    holes = np.zeros((N, N))
    for i in range(4):
        for j in range(2):
            for (ox, oy) in ((0.04, 0.08), (0.21, 0.08), (0.04, 0.42), (0.21, 0.42)):
                cx, cy = i / 4.0 + ox, j / 2.0 + oy
                r = np.hypot(((x - cx + 0.5) % 1.0) - 0.5, ((y - cy + 0.5) % 1.0) - 0.5)
                holes = np.maximum(holes, np.clip(1.0 - r / 0.008, 0, 1))
    rng = np.random.default_rng(seed + 6)
    pv = rng.random((2, 4)).repeat(N // 2, 0).repeat(N // 4, 1)
    d *= (0.93 + 0.14 * pv[..., None])
    d *= (1.0 - 0.45 * seam[..., None]) * (1.0 - 0.6 * holes[..., None])
    h = np.clip(h - 0.5 * seam - 0.8 * holes, 0, 1)
    return d, h, s


def floor_polished(seed=21):
    big = fnoise(beta=3.0, seed=seed)
    mid = fnoise(beta=2.2, seed=seed + 1)
    w = white(seed=seed + 2)
    speck = blur((w > 0.997).astype(float), 1.0)
    speck = np.clip(speck / (speck.max() + 1e-9) * 2, 0, 1)
    v = norm(0.6 * big + 0.4 * mid)
    d = tint((62, 57, 52), v, 0.22)
    d = np.clip(d + 0.05 * speck[..., None], 0, 1)
    h = norm(0.5 * mid + 0.5 * big) * 0.25 + 0.5
    return d, h, spec_map(0.45 + 0.35 * v, 0.75 + 0.2 * mid, 0.6)


def wood(seed=25, rgb=(98, 60, 38), contrast=0.28, gloss=0.45):
    """Straight-grained hardwood; grain runs along U (x): long fibres, soft growth bands, small pores."""
    x, y = grid()
    band = fnoise(beta=2.6, seed=seed, sx=14.0, sy=1.0)                 # broad colour bands along the grain
    warp = fnoise(beta=3.0, seed=seed + 4, sx=5.0, sy=1.0) - 0.5
    rings = np.sin((y * 7.0 + warp * 1.6 + band * 1.2) * 2 * np.pi) * 0.5 + 0.5
    fibre = fnoise(beta=1.9, seed=seed + 1, sx=60.0, sy=1.0)            # long thin fibres
    fine = fnoise(beta=1.2, seed=seed + 2, sx=120.0, sy=1.0)
    pores = blur((white(seed=seed + 3) > 0.9965).astype(float), 0.6)
    pores = np.real(np.fft.ifft2(np.fft.fft2(pores) * np.exp(-2 * (np.pi * 7.0) ** 2 * (np.fft.fftfreq(N)[None, :] ** 2))))
    pores = np.clip(pores / (pores.max() + 1e-9) * 2.5, 0, 1)
    v = norm(0.42 * band + 0.26 * rings + 0.22 * fibre + 0.10 * fine)
    d = tint(rgb, v, contrast)
    d *= (1.0 - 0.22 * pores[..., None])
    h = norm(0.55 * fibre + 0.25 * fine + 0.2 * rings) * 0.8 - 0.5 * pores + 0.2
    return np.clip(d, 0, 1), np.clip(h, 0, 1), spec_map(0.20 + 0.12 * v, gloss, 0.5)


def wood_floor(seed=29):
    """Warm plank floor: 14 rows per tile, staggered butt joints. Planks run along U."""
    rows = 16
    d0, h0, s0 = wood(seed, rgb=(146, 100, 62), contrast=0.24, gloss=0.6)
    x, y = grid()
    rng = np.random.default_rng(seed + 7)
    row = np.floor(y * rows).astype(int)
    off = rng.random(rows)[row]
    shade = np.zeros((N, N))
    joint = np.zeros((N, N))
    px = (x + off) % 1.0
    seg = np.floor(px * 2.0)                       # two planks per tile length
    pid = (row * 2 + seg.astype(int)) % (rows * 2)
    shade = rng.random(rows * 2)[pid]
    shift = (rng.random(rows * 2)[pid] * N).astype(int)
    yy, xx = np.mgrid[0:N, 0:N]
    d = d0[(yy + shift // 3) % N, (xx + shift) % N]
    h = h0[(yy + shift // 3) % N, (xx + shift) % N]
    d = d * (0.84 + 0.30 * shade[..., None])
    gy = np.abs((y * rows) % 1.0 - 0.0)
    gap = np.exp(-(np.minimum(gy, 1 - gy) / 0.035) ** 2)
    gx = (px * 2.0) % 1.0
    gap = np.maximum(gap, np.exp(-(np.minimum(gx, 1 - gx) / 0.004) ** 2))
    d *= (1.0 - 0.6 * gap[..., None])
    h = np.clip(h * 0.35 + 0.6 - 0.6 * gap, 0, 1)
    s = spec_map(0.40 * (1 - gap) + 0.05, 0.65, 0.55)
    return np.clip(d, 0, 1), h, s


def shingles(seed=33):
    rows, cols = 10, 6
    x, y = grid()
    rng = np.random.default_rng(seed)
    r = np.floor(y * rows).astype(int)
    xo = (x + (r % 2) * (0.5 / cols)) % 1.0
    c = np.floor(xo * cols).astype(int)
    sid = r * cols + c
    palette = np.array([(74, 62, 54), (60, 52, 48), (88, 70, 58), (52, 46, 44), (96, 82, 70), (68, 60, 60)]) / 255.0
    base = palette[rng.integers(0, len(palette), rows * cols)][sid]
    gran = white(seed=seed + 1)
    v = fnoise(beta=2.0, seed=seed + 2)
    d = base * (0.80 + 0.25 * gran[..., None]) * (0.9 + 0.2 * v[..., None])
    fy = (y * rows) % 1.0                        # 0 at top of a row -> 1 at the exposed lower edge
    fx = (xo * cols) % 1.0
    edge = np.exp(-(np.minimum(fx, 1 - fx) / 0.03) ** 2)
    shadow = np.clip(1.0 - fy / 0.12, 0, 1)      # shadow under the row above
    d *= (1.0 - 0.45 * shadow[..., None]) * (1.0 - 0.35 * edge[..., None])
    h = np.clip(0.25 + 0.6 * fy - 0.4 * edge + 0.1 * gran, 0, 1)
    return np.clip(d, 0, 1), h, spec_map(0.06 + 0.04 * gran, 0.1)


def brick(seed=37):
    rows, cols = 16, 5
    x, y = grid()
    rng = np.random.default_rng(seed)
    r = np.floor(y * rows).astype(int)
    xo = (x + (r % 2) * (0.5 / cols)) % 1.0
    c = np.floor(xo * cols).astype(int)
    bid = r * cols + c
    hue = rng.random(rows * cols)[bid]
    fy, fx = (y * rows) % 1.0, (xo * cols) % 1.0
    mortar = np.clip(np.maximum(np.exp(-(np.minimum(fy, 1 - fy) / 0.09) ** 2), np.exp(-(np.minimum(fx, 1 - fx) / 0.028) ** 2)), 0, 1)
    v = fnoise(beta=1.8, seed=seed + 1)
    g = white(seed=seed + 2)
    bc = lerp(col((132, 62, 44)), col((172, 88, 58)), hue[..., None]) * (0.85 + 0.3 * v[..., None]) * (0.92 + 0.08 * g[..., None])
    mc = col((168, 158, 142)) * (0.9 + 0.1 * g[..., None])
    d = lerp(bc, mc, mortar[..., None])
    h = np.clip(0.75 - 0.6 * mortar + 0.15 * v, 0, 1)
    return np.clip(d, 0, 1), h, spec_map(0.08 * (1 - mortar) + 0.03, 0.12)


def weave(seed=41, rgb=(152, 128, 98), scale=64, contrast=0.2):
    """Woven upholstery fabric."""
    x, y = grid()
    a = np.sin(x * scale * 2 * np.pi) * 0.5 + 0.5
    b = np.sin(y * scale * 2 * np.pi) * 0.5 + 0.5
    over = (np.floor(x * scale) + np.floor(y * scale)) % 2
    thread = np.where(over > 0, a, b)
    slub = fnoise(beta=1.5, seed=seed, sx=0.2)
    slub2 = fnoise(beta=1.5, seed=seed + 1, sy=0.2)
    big = fnoise(beta=2.6, seed=seed + 2)
    v = norm(0.55 * thread + 0.2 * slub + 0.2 * slub2 + 0.25 * big)
    d = tint(rgb, v, contrast)
    h = norm(0.75 * thread + 0.25 * (slub + slub2) / 2)
    return d, h, spec_map(0.04 + 0.02 * v, 0.05, 0.3)


def cloth_soft(seed=45, rgb=(130, 136, 106)):
    """Soft duvet cotton: fine weave + broad soft wrinkles."""
    d, h, s = weave(seed, rgb, scale=160, contrast=0.08)
    wr = fnoise(beta=3.0, seed=seed + 5, sx=1.6)
    wr2 = fnoise(beta=2.4, seed=seed + 6)
    w = norm(0.65 * wr + 0.35 * wr2)
    d = d * (0.88 + 0.22 * w[..., None])
    return np.clip(d, 0, 1), norm(0.25 * h + 0.75 * w), s


def jute(seed=49):
    """Braided jute rug: horizontal braids."""
    x, y = grid()
    rows = 40
    fy = (y * rows) % 1.0
    r = np.floor(y * rows)
    ph = (x * 60.0 + (r % 2) * 0.5) % 1.0
    bump = np.sin(fy * np.pi) * (0.55 + 0.45 * np.sin(ph * 2 * np.pi))
    fib = fnoise(beta=1.2, seed=seed, sx=0.15)
    big = fnoise(beta=2.6, seed=seed + 1)
    v = norm(0.6 * bump + 0.25 * fib + 0.25 * big)
    d = tint((170, 144, 106), v, 0.26)
    return d, norm(bump + 0.2 * fib), spec_map(0.03 + 0.02 * v, 0.05, 0.3)


def metal_dark(seed=53, rgb=(30, 30, 33), gloss=0.5, intensity=0.35):
    big = fnoise(beta=2.6, seed=seed)
    fine = white(seed=seed + 1)
    v = norm(0.7 * big + 0.3 * fine)
    d = tint(rgb, v, 0.18)
    h = norm(0.5 * blur(fine, 0.8) + 0.5 * big) * 0.3 + 0.5
    return d, h, spec_map(intensity * (0.7 + 0.6 * big), gloss, 0.6)


def bronze(seed=57):
    """Brushed dark bronze (keyboard, hinges)."""
    x, y = grid()
    brush = fnoise(beta=1.0, seed=seed, sx=0.01, sy=1.0)
    big = fnoise(beta=2.8, seed=seed + 1)
    v = norm(0.6 * brush + 0.4 * big)
    d = tint((126, 104, 74), v, 0.22)
    d[..., 1] *= 0.99
    h = norm(brush) * 0.5 + 0.25
    return np.clip(d, 0, 1), h, spec_map(0.55 + 0.3 * v, 0.6 + 0.2 * brush, 0.7)


def pegboard(seed=61):
    """Dark powder-coated steel pegboard: 16 x 16 holes per tile (tile = 0.4 m -> 25 mm pitch)."""
    d, h, s = metal_dark(seed, rgb=(40, 40, 43), gloss=0.35, intensity=0.28)
    x, y = grid()
    k = 16
    fx, fy = (x * k) % 1.0 - 0.5, (y * k) % 1.0 - 0.5
    r = np.hypot(fx, fy)
    hole = np.clip((0.26 - r) / 0.05, 0, 1)
    d = d * (1.0 - 0.93 * hole[..., None])
    h = np.clip(0.8 - 0.8 * hole, 0, 1)
    s[..., 0] *= (1.0 - hole)
    return d, h, s


def cork(seed=65):
    w = white(seed=seed)
    cells = blur(w, 2.2)
    cells = norm(cells)
    fine = white(seed=seed + 1)
    dark = blur((white(seed=seed + 2) > 0.99).astype(float), 2.0)
    dark = np.clip(dark / (dark.max() + 1e-9) * 2.5, 0, 1)
    v = norm(0.7 * cells + 0.3 * fine)
    d = tint((176, 126, 76), v, 0.25) * (1.0 - 0.45 * dark[..., None])
    return np.clip(d, 0, 1), norm(cells - dark), spec_map(0.03 + 0 * v, 0.05, 0.3)


def plastic(seed=69, rgb=(22, 22, 24)):
    fine = blur(white(seed=seed), 0.7)
    big = fnoise(beta=2.6, seed=seed + 1)
    d = tint(rgb, norm(0.5 * norm(fine) + 0.5 * big), 0.12)
    return d, norm(fine) * 0.2 + 0.5, spec_map(0.30 + 0.1 * big, 0.55, 0.5)


def flat(rgb, n=16):
    d = np.zeros((n, n, 3))
    d[:] = col(rgb)
    return d


# ----------------------------------------------------------------------------- conversions
def to_u8(a):
    return np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)


def normal_map(h, strength=4.0):
    """Tangent-space normal map from a tileable height map. DirectX convention (green points down)."""
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5
    nx, ny, nz = -dx * strength * h.shape[0] / 256.0, -dy * strength * h.shape[0] / 256.0, np.ones_like(h)
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    out = np.stack([nx / ln * 0.5 + 0.5, ny / ln * 0.5 + 0.5, nz / ln * 0.5 + 0.5], -1)
    return out


def resize_half(img):
    h, w = img.shape[0] // 2, img.shape[1] // 2
    a = img[: h * 2, : w * 2].astype(np.float32)
    return ((a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) * 0.25 + 0.5).astype(np.uint8)


def downscale(img, n):
    while img.shape[0] > n:
        img = resize_half(img)
    return img


# ----------------------------------------------------------------------------- DDS
def _to565(c):
    r = (c[..., 0].astype(np.uint32) * 31 + 127) // 255
    g = (c[..., 1].astype(np.uint32) * 63 + 127) // 255
    b = (c[..., 2].astype(np.uint32) * 31 + 127) // 255
    return (r << 11) | (g << 5) | b


def _from565(v):
    r = ((v >> 11) & 31).astype(np.float32) * 255 / 31
    g = ((v >> 5) & 63).astype(np.float32) * 255 / 63
    b = (v & 31).astype(np.float32) * 255 / 31
    return np.stack([r, g, b], -1)


def _blocks(img):
    h, w, c = img.shape
    return img.reshape(h // 4, 4, w // 4, 4, c).transpose(0, 2, 1, 3, 4).reshape(-1, 16, c)


def dxt1_blocks(rgb):
    """rgb uint8 (h, w, 3), h and w multiples of 4 -> bytes of BC1 blocks (opaque)."""
    b = _blocks(rgb).astype(np.float32)
    mn, mx = b.min(1), b.max(1)
    # choose the bounding-box diagonal that follows the block's colour correlation
    cen = b - b.mean(1, keepdims=True)
    for ch in (0, 2):
        cov = (cen[..., ch] * cen[..., 1]).sum(1)
        swap = cov < 0
        lo, hi = mn[:, ch].copy(), mx[:, ch].copy()
        mx[swap, ch], mn[swap, ch] = lo[swap], hi[swap]
    inset = (mx - mn) / 16.0
    c0 = _to565(np.clip(mx - inset, 0, 255))
    c1 = _to565(np.clip(mn + inset, 0, 255))
    sw = c0 < c1
    c0, c1 = np.where(sw, c1, c0), np.where(sw, c0, c1)
    eq = c0 == c1
    p0, p1 = _from565(c0), _from565(c1)
    pal = np.stack([p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3], 1)          # (nb, 4, 3)
    dist = ((b[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(-1)              # (nb, 16, 4)
    idx = dist.argmin(-1).astype(np.uint32)
    idx[eq] = 0
    bits = (idx << (2 * np.arange(16, dtype=np.uint32))[None, :]).sum(1).astype(np.uint32)
    out = np.zeros((b.shape[0],), dtype=[("c0", "<u2"), ("c1", "<u2"), ("i", "<u4")])
    out["c0"], out["c1"], out["i"] = c0, c1, bits
    return out.tobytes()


def dxt5_blocks(rgba):
    colour = np.frombuffer(dxt1_blocks(rgba[..., :3]), dtype=np.uint8).reshape(-1, 8)
    a = _blocks(rgba[..., 3:4]).astype(np.float32)[..., 0]
    a0, a1 = a.max(1), a.min(1)
    same = a0 == a1
    w = np.arange(8, dtype=np.float32)
    pal = np.zeros((a.shape[0], 8), np.float32)
    pal[:, 0], pal[:, 1] = a0, a1
    for k in range(1, 7):
        pal[:, k + 1] = ((7 - k) * a0 + k * a1) / 7.0
    idx = np.abs(a[:, :, None] - pal[:, None, :]).argmin(-1).astype(np.uint64)
    idx[same] = 0
    bits = (idx << (3 * np.arange(16, dtype=np.uint64))[None, :]).sum(1)
    out = np.zeros((a.shape[0], 16), np.uint8)
    out[:, 0], out[:, 1] = a0.astype(np.uint8), a1.astype(np.uint8)
    for k in range(6):
        out[:, 2 + k] = ((bits >> np.uint64(8 * k)) & np.uint64(255)).astype(np.uint8)
    out[:, 8:] = colour
    return out.tobytes()


def dds(img, fmt="dxt1", mips=True):
    """img: uint8 (h, w, 3 or 4), power-of-two size. fmt: dxt1 | dxt5 | bgra."""
    h, w = img.shape[:2]
    levels = []
    cur = img
    while True:
        levels.append(cur)
        if not mips or min(cur.shape[0], cur.shape[1]) <= 4:
            break
        cur = resize_half(cur)
    data = b""
    for lv in levels:
        if fmt == "dxt1":
            data += dxt1_blocks(lv[..., :3])
        elif fmt == "dxt5":
            data += dxt5_blocks(lv if lv.shape[2] == 4 else np.dstack([lv, np.full(lv.shape[:2], 255, np.uint8)]))
        else:
            a = lv if lv.shape[2] == 4 else np.dstack([lv, np.full(lv.shape[:2], 255, np.uint8)])
            data += a[..., [2, 1, 0, 3]].tobytes()
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | (0x20000 if len(levels) > 1 else 0) | (0x80000 if fmt != "bgra" else 0x8)
    lin = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if fmt == "dxt1" else 16) if fmt != "bgra" else w * 4
    hdr = struct.pack("<4sIIIIIII44x", b"DDS ", 124, flags, h, w, lin, 0, len(levels))
    if fmt == "bgra":
        pf = struct.pack("<IIIIIIII", 32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    else:
        pf = struct.pack("<II4sIIIII", 32, 0x4, b"DXT1" if fmt == "dxt1" else b"DXT5", 0, 0, 0, 0, 0)
    caps = struct.pack("<IIII4x", 0x1000 | (0x400008 if len(levels) > 1 else 0), 0, 0, 0)
    return hdr + pf + caps + data
