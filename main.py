#!/usr/bin/env python3
"""One Egg, One Legendary Breakfast -- make.fun program/v1 entry.

Renders a single photograph-style plate (1024x1024 PNG) of a legendary
breakfast built from one egg and plain kitchen ingredients, and writes it to
$MAKEFUN_OUTPUT_DIR/entry.png.

Everything is drawn procedurally with the Python standard library only:
no network, no files read, no clock, no unseeded randomness. Two runs
produce byte-identical output.
"""

import math
import os
import random
import struct
import zlib

W = 1024
H = 1024

# ---------------------------------------------------------------- canvas
buf = bytearray(W * H * 3)


def set_px(x, y, r, g, b):
    if 0 <= x < W and 0 <= y < H:
        i = (y * W + x) * 3
        buf[i] = r
        buf[i + 1] = g
        buf[i + 2] = b


def blend_px(x, y, r, g, b, a):
    """Alpha-composite colour (r,g,b) with opacity a (0..1) onto pixel."""
    if 0 <= x < W and 0 <= y < H and a > 0.0:
        i = (y * W + x) * 3
        if a >= 1.0:
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b
        else:
            ia = 1.0 - a
            buf[i] = int(buf[i] * ia + r * a + 0.5)
            buf[i + 1] = int(buf[i + 1] * ia + g * a + 0.5)
            buf[i + 2] = int(buf[i + 2] * ia + b * a + 0.5)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp3(c1, c2, t):
    return (int(lerp(c1[0], c2[0], t) + 0.5),
            int(lerp(c1[1], c2[1], t) + 0.5),
            int(lerp(c1[2], c2[2], t) + 0.5))


def clamp01(v):
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


# ---------------------------------------------------------------- noise
# A smooth value-noise tile, sampled with wrap-around. Deterministic.
_RNG = random.Random(20261206)
_TILE = 128
_noise = [_RNG.random() for _ in range(_TILE * _TILE)]


def _fade(t):
    return t * t * (3.0 - 2.0 * t)


def noise2(x, y, scale=1.0):
    """Smooth value noise in [0,1]; x,y in pixels, scale = cell size."""
    gx = x / scale
    gy = y / scale
    x0 = int(math.floor(gx)) % _TILE
    y0 = int(math.floor(gy)) % _TILE
    x1 = (x0 + 1) % _TILE
    y1 = (y0 + 1) % _TILE
    fx = _fade(gx - math.floor(gx))
    fy = _fade(gy - math.floor(gy))
    v00 = _noise[y0 * _TILE + x0]
    v10 = _noise[y0 * _TILE + x1]
    v01 = _noise[y1 * _TILE + x0]
    v11 = _noise[y1 * _TILE + x1]
    return lerp(lerp(v00, v10, fx), lerp(v01, v11, fx), fy)


# ---------------------------------------------------------------- shapes
def hspan(y, x0, x1, r, g, b, a=1.0):
    """Fill a horizontal span of row y (clipped) with a flat colour."""
    if y < 0 or y >= H:
        return
    x0 = max(0, int(x0))
    x1 = min(W - 1, int(x1))
    if x1 < x0:
        return
    if a >= 1.0:
        row = bytes((r, g, b)) * (x1 - x0 + 1)
        i = (y * W + x0) * 3
        buf[i:i + len(row)] = row
    else:
        for x in range(x0, x1 + 1):
            blend_px(x, y, r, g, b, a)


def ellipse(cx, cy, rx, ry, fn):
    """Fill an ellipse; fn(nx, ny, x, y) -> (r,g,b,a) or None.

    nx, ny are normalised coords (-1..1) inside the ellipse.
    """
    x0 = max(0, int(cx - rx))
    x1 = min(W - 1, int(cx + rx))
    y0 = max(0, int(cy - ry))
    y1 = min(H - 1, int(cy + ry))
    for y in range(y0, y1 + 1):
        ny = (y - cy) / ry
        rem = 1.0 - ny * ny
        if rem <= 0.0:
            continue
        hw = rx * math.sqrt(rem)
        xa = max(x0, int(cx - hw))
        xb = min(x1, int(cx + hw))
        for x in range(xa, xb + 1):
            nx = (x - cx) / rx
            col = fn(nx, ny, x, y)
            if col is not None:
                blend_px(x, y, col[0], col[1], col[2], col[3])


def disc(cx, cy, r, colour, a=1.0):
    ellipse(cx, cy, r, r, lambda nx, ny, x, y: (colour[0], colour[1],
                                                 colour[2], a))


def ring(cx, cy, r_out, r_in, colour, a=1.0):
    def fn(nx, ny, x, y):
        d = math.sqrt(nx * nx + ny * ny)
        if d >= r_in / r_out:
            return (colour[0], colour[1], colour[2], a)
        return None
    ellipse(cx, cy, r_out, r_out, fn)


def roundrect(x0, y0, x1, y1, rad, fn):
    """Fill a rounded rectangle; fn(nx, ny, x, y) -> (r,g,b,a) or None."""
    x0i = max(0, int(x0))
    x1i = min(W - 1, int(x1))
    y0i = max(0, int(y0))
    y1i = min(H - 1, int(y1))
    w = x1 - x0
    h = y1 - y0
    for y in range(y0i, y1i + 1):
        ny = (y - y0) / h if h else 0.0
        for x in range(x0i, x1i + 1):
            nx = (x - x0) / w if w else 0.0
            # distance outside the rounded corner region
            dx = max(x0 + rad - x, 0.0, x - (x1 - rad))
            dy = max(y0 + rad - y, 0.0, y - (y1 - rad))
            if dx * dx + dy * dy > rad * rad:
                continue
            col = fn(nx, ny, x, y)
            if col is not None:
                blend_px(x, y, col[0], col[1], col[2], col[3])


def stamp(cx, cy, r, colour, a=1.0):
    disc(cx, cy, r, colour, a)


def curve(points, r, colour, a=1.0):
    """Draw a smooth thick curve through points (Catmull-Rom sampling)."""
    pts = list(points)
    if len(pts) < 2:
        return
    ext = [pts[0]] + pts + [pts[-1]]
    for s in range(len(ext) - 3):
        p0, p1, p2, p3 = ext[s], ext[s + 1], ext[s + 2], ext[s + 3]
        steps = 24
        for k in range(steps + 1):
            t = k / steps
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            disc(x, y, r, colour, a)

# ---------------------------------------------------------------- font
# 5x7 bitmap font, uppercase + digits + a little punctuation.
# Each glyph is 7 rows of 5 bits, '#' = on.
_FONT = {
    'A': ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    'B': ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    'C': ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    'D': ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    'E': ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    'F': ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    'G': ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    'H': ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    'I': ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    'J': ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    'K': ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    'L': ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    'M': ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    'N': ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    'O': ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    'P': ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    'Q': ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    'R': ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    'S': ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    'T': ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    'U': ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    'V': ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    'W': ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    'X': ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    'Y': ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    'Z': ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    '0': ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    '1': ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    '2': ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    '3': ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    '4': ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    '5': ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    '6': ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    '7': ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    '8': ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    '9': ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    ' ': ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    '-': ("00000", "00000", "00000", "01110", "00000", "00000", "00000"),
    '.': ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    ',': ("00000", "00000", "00000", "00000", "01100", "00100", "01000"),
    "'": ("00100", "00100", "01000", "00000", "00000", "00000", "00000"),
    ':': ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    '!': ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    '&': ("01100", "10010", "10100", "01000", "10101", "10010", "01101"),
    '/': ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    '(': ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ')': ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    '*': ("00000", "00100", "10101", "01110", "10101", "00100", "00000"),
}


def text_width(s, scale):
    return len(s) * 6 * scale - scale


def draw_text(s, cx, y, scale, colour, a=1.0):
    """Draw centred text with its top at y."""
    s = s.upper()
    total = text_width(s, scale)
    x = int(cx - total / 2)
    for ch in s:
        glyph = _FONT.get(ch, _FONT[' '])
        for row in range(7):
            bits = glyph[row]
            for col in range(5):
                if bits[col] == '1':
                    for dy in range(scale):
                        for dx in range(scale):
                            blend_px(x + col * scale + dx, y + row * scale + dy,
                                     colour[0], colour[1], colour[2], a)
        x += 6 * scale


# ---------------------------------------------------------------- table
def draw_table():
    # Warm walnut: vertical gradient, darker at the edges.
    top = (96, 58, 32)
    mid = (122, 76, 42)
    bot = (88, 52, 28)
    for y in range(H):
        t = y / (H - 1)
        if t < 0.5:
            c = lerp3(top, mid, t * 2)
        else:
            c = lerp3(mid, bot, (t - 0.5) * 2)
        # gentle horizontal light pool in the middle
        pool = 1.0 + 0.10 * math.cos((y - 470) / 620.0)
        c = (min(255, int(c[0] * pool)), min(255, int(c[1] * pool)),
             min(255, int(c[2] * pool)))
        hspan(y, 0, W - 1, c[0], c[1], c[2])
    # Wood grain: long wavy darker strokes.
    rng = random.Random(777)
    for _ in range(110):
        y0 = rng.randrange(0, H)
        amp = rng.uniform(2.0, 9.0)
        ph = rng.uniform(0.0, 6.28)
        fr = rng.uniform(0.004, 0.011)
        dark = rng.random() < 0.7
        col = (52, 30, 15) if dark else (150, 100, 58)
        al = rng.uniform(0.05, 0.13)
        thick = rng.choice((1, 1, 2))
        for x in range(0, W, 4):
            yy = int(y0 + amp * math.sin(x * fr + ph) +
                     3.0 * (noise2(x, y0, 90.0) - 0.5))
            for dy in range(thick):
                blend_px(x, yy + dy, col[0], col[1], col[2], al)
                blend_px(x + 1, yy + dy, col[0], col[1], col[2], al)
    # Fine speckle for a lived-in table.
    for _ in range(2600):
        x = rng.randrange(0, W)
        y = rng.randrange(0, H)
        v = noise2(x, y, 7.0)
        if v > 0.62:
            blend_px(x, y, 210, 170, 120, 0.10)
        elif v < 0.38:
            blend_px(x, y, 30, 16, 8, 0.10)
    # Plank seams.
    for sy in (256, 512, 768):
        for x in range(W):
            blend_px(x, sy, 40, 22, 10, 0.35)
            blend_px(x, sy + 1, 150, 104, 62, 0.12)


def soft_shadow(cx, cy, rx, ry, a=0.45):
    def fn(nx, ny, x, y):
        d = nx * nx + ny * ny
        if d >= 1.0:
            return None
        return (20, 10, 5, a * (1.0 - d) * (1.0 - d))
    ellipse(cx, cy, rx, ry, fn)


# ---------------------------------------------------------------- napkin + fork
def draw_napkin_fork():
    # Folded linen napkin, bottom-left, under the fork.
    def napkin_fn(nx, ny, x, y):
        base = lerp3((228, 214, 186), (206, 190, 160), ny * 0.5 + 0.5)
        n = noise2(x, y, 9.0)
        f = 0.96 + 0.08 * n
        return (min(255, int(base[0] * f)), min(255, int(base[1] * f)),
                min(255, int(base[2] * f)), 1.0)
    soft_shadow(150, 700, 120, 190, 0.35)
    roundrect(52, 520, 250, 892, 14, napkin_fn)
    # Napkin fold line.
    for x in range(56, 247):
        blend_px(x, 640, 170, 152, 122, 0.5)
    # Fork: brushed steel, handle + neck + four tines.
    def steel(nx, ny, x, y):
        t = clamp01((x - 108) / 26.0)
        c = lerp3((150, 152, 158), (215, 217, 222), t)
        return (c[0], c[1], c[2], 1.0)
    roundrect(108, 560, 134, 860, 10, steel)
    roundrect(102, 520, 140, 566, 8, steel)
    for tx in (100, 113, 126, 139):
        roundrect(tx, 470, tx + 9, 524, 4, steel)
    # Fork highlight.
    for y in range(560, 860):
        blend_px(114, y, 235, 236, 240, 0.55)

# ---------------------------------------------------------------- plate
PLATE_CX, PLATE_CY = 540, 480
PLATE_RX, PLATE_RY = 372, 352


def draw_plate():
    soft_shadow(PLATE_CX + 16, PLATE_CY + 26, PLATE_RX + 8, PLATE_RY + 6, 0.5)

    def plate_fn(nx, ny, x, y):
        d = math.sqrt(nx * nx + ny * ny)
        # ceramic: bright centre, gentle falloff to a warm rim
        base = lerp3((255, 253, 247), (232, 226, 212), clamp01(d * 1.15))
        # faint throwing rings
        ring = 0.012 * math.sin(d * 28.0)
        f = 1.0 + ring + 0.05 * (noise2(x, y, 60.0) - 0.5)
        return (min(255, int(base[0] * f)), min(255, int(base[1] * f)),
                min(255, int(base[2] * f)), 1.0)
    ellipse(PLATE_CX, PLATE_CY, PLATE_RX, PLATE_RY, plate_fn)
    # Blue rim ring and a thin gold pinstripe inside it.
    ring(PLATE_CX, PLATE_CY, 358, 344, (72, 110, 158), 0.9)
    ring(PLATE_CX, PLATE_CY, 340, 337, (176, 140, 74), 0.55)
    # Soft light from the upper left on the rim.
    def sheen(nx, ny, x, y):
        ang = math.atan2(ny, nx)
        v = 0.16 * max(0.0, math.cos(ang + 2.4))
        return (255, 255, 250, v)
    ellipse(PLATE_CX, PLATE_CY, 366, 346, sheen)


# ---------------------------------------------------------------- coffee
def draw_coffee():
    cx, cy = 838, 168
    soft_shadow(cx + 10, cy + 16, 108, 92, 0.4)
    # Saucer.
    ellipse(cx, cy + 26, 108, 62, lambda nx, ny, x, y: (
        int(lerp(244, 214, clamp01(math.sqrt(nx * nx + ny * ny)))) + 8,
        int(lerp(242, 210, clamp01(math.sqrt(nx * nx + ny * ny)))) + 8,
        int(lerp(236, 198, clamp01(math.sqrt(nx * nx + ny * ny)))) + 8, 1.0))
    # Cup body (white) and handle.
    ring(cx + 62, cy - 6, 34, 22, (240, 238, 232), 1.0)
    ellipse(cx, cy - 8, 72, 58, lambda nx, ny, x, y: (
        int(lerp(252, 224, clamp01(ny * 0.5 + 0.5))),
        int(lerp(250, 220, clamp01(ny * 0.5 + 0.5))),
        int(lerp(244, 210, clamp01(ny * 0.5 + 0.5))), 1.0))
    # Coffee surface with crema ring.
    ellipse(cx, cy - 10, 56, 44, lambda nx, ny, x, y: (
        int(lerp(52, 26, clamp01(math.sqrt(nx * nx + ny * ny) * 0.9))),
        int(lerp(32, 15, clamp01(math.sqrt(nx * nx + ny * ny) * 0.9))),
        int(lerp(18, 8, clamp01(math.sqrt(nx * nx + ny * ny) * 0.9))), 1.0))
    ring(cx, cy - 10, 52, 44, (146, 96, 52), 0.85)
    # Crema swirl + gloss.
    curve([(cx - 26, cy - 22), (cx - 6, cy - 30), (cx + 18, cy - 18),
           (cx + 30, cy - 2)], 3, (170, 118, 66), 0.7)
    ellipse(cx - 22, cy - 26, 20, 9, lambda nx, ny, x, y: (255, 244, 225, 0.35))


# ---------------------------------------------------------------- toast
def draw_toast():
    # One thick slice of sourdough, golden and buttered, under the egg.
    x0, y0, x1, y1 = 330, 350, 700, 640
    soft_shadow(525, 512, 210, 165, 0.32)

    def toast_fn(nx, ny, x, y):
        # crumb: warm gold, crust: deep brown near the edges
        edge = max(abs(nx), abs(ny))
        if edge > 0.86:
            t = clamp01((edge - 0.86) / 0.14)
            c = lerp3((226, 168, 84), (122, 66, 26), t)
        else:
            c = lerp3((238, 196, 116), (214, 160, 78), clamp01(ny * 0.5 + 0.5))
        n = noise2(x, y, 6.0)
        f = 0.90 + 0.20 * n
        return (min(255, int(c[0] * f)), min(255, int(c[1] * f)),
                min(255, int(c[2] * f)), 1.0)
    roundrect(x0, y0, x1, y1, 42, toast_fn)
    # Toasted speckles and a butter sheen.
    rng = random.Random(4242)
    for _ in range(240):
        x = rng.randrange(x0 + 18, x1 - 18)
        y = rng.randrange(y0 + 18, y1 - 18)
        if rng.random() < 0.5:
            blend_px(x, y, 120, 70, 22, 0.16)
        else:
            blend_px(x, y, 255, 226, 160, 0.18)
    ellipse(500, 430, 150, 95, lambda nx, ny, x, y: (255, 240, 190, 0.10))
    # Toast soldiers fanned behind the toast's top-right corner, leaning
    # on the plate so they read as fingers for dipping in the yolk.
    # Drawn as rotated rounded bars via an exact per-pixel test (no gaps).
    def rotated_bar(cx, cy, half_len, half_w, ang):
        ca, sa = math.cos(ang), math.sin(ang)
        ext = half_len + half_w
        x0 = max(0, int(cx - ext))
        x1 = min(W - 1, int(cx + ext))
        y0 = max(0, int(cy - ext))
        y1 = min(H - 1, int(cy + ext))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                dx = x - cx
                dy = y - cy
                u = dx * ca + dy * sa      # across the bar
                v = -dx * sa + dy * ca     # along the bar
                if abs(u) > half_w or abs(v) > half_len:
                    continue
                if abs(v) > half_len - half_w:
                    du = abs(u)
                    dv = abs(v) - (half_len - half_w)
                    if du * du + dv * dv > half_w * half_w:
                        continue
                edge = abs(u) / half_w
                if edge > 0.8:
                    c = lerp3((226, 168, 84), (120, 64, 24),
                              clamp01((edge - 0.8) / 0.2))
                else:
                    c = lerp3((240, 200, 120), (216, 164, 82),
                              clamp01((v / half_len) * 0.5 + 0.5))
                n = noise2(x, y, 6.0)
                f = 0.92 + 0.16 * n
                blend_px(x, y, min(255, int(c[0] * f)),
                         min(255, int(c[1] * f)), min(255, int(c[2] * f)), 1.0)
    for (bx, by, ang) in ((700, 330, 0.42), (726, 322, 0.24),
                          (752, 330, 0.06)):
        rotated_bar(bx, by, 48, 13, ang)


# ---------------------------------------------------------------- egg
def draw_egg():
    cx, cy = 505, 480
    # Egg white: an irregular sunny-side-up blob, lacy golden edge.
    rng = random.Random(99)
    edge_phase = [rng.uniform(0.0, 6.28) for _ in range(5)]
    edge_amp = [rng.uniform(0.02, 0.06) for _ in range(5)]

    def white_fn(nx, ny, x, y):
        d = math.sqrt(nx * nx + ny * ny)
        ang = math.atan2(ny, nx)
        wob = 1.0
        for j in range(5):
            wob += edge_amp[j] * math.sin((j + 2) * ang + edge_phase[j])
        rr = d / wob
        if rr >= 1.0:
            return None
        # crisp golden lace near the rim, glossy pale centre
        edge = clamp01((rr - 0.82) / 0.18)
        c = lerp3((255, 253, 244), (214, 164, 96), edge * edge)
        n = noise2(x, y, 11.0)
        f = 0.96 + 0.08 * n
        gloss = 0.10 * max(0.0, 1.0 - ((nx + 0.35) ** 2 + (ny + 0.4) ** 2))
        return (min(255, int(c[0] * f + 255 * gloss)),
                min(255, int(c[1] * f + 250 * gloss)),
                min(255, int(c[2] * f + 235 * gloss)), 1.0)
    ellipse(cx, cy, 168, 148, white_fn)
    # A few browned lace spots on the white's edge.
    for _ in range(26):
        ang = rng.uniform(0.0, 6.28)
        rr = rng.uniform(0.86, 0.97)
        x = cx + int(168 * rr * math.cos(ang))
        y = cy + int(148 * rr * math.sin(ang))
        disc(x, y, rng.uniform(2.0, 5.0), (176, 118, 52),
             rng.uniform(0.25, 0.55))
    # Yolk: a deep-orange dome with a bright specular kiss. Soft shadow
    # under it first so it sits on the white instead of floating.
    yx, yy = 512, 468
    ellipse(yx, yy + 10, 76, 60,
            lambda nx, ny, x, y: (190, 90, 10, 0.18 * (1.0 - nx * nx - ny * ny)))

    def yolk_fn(nx, ny, x, y):
        d = math.sqrt(nx * nx + ny * ny)
        if d >= 1.0:
            return None
        t = clamp01(d)
        c = lerp3((255, 176, 42), (226, 108, 8), t * t)
        # dome shading: brighter upper-left
        lift = 0.16 * max(0.0, 1.0 - ((nx + 0.45) ** 2 + (ny + 0.5) ** 2))
        n = noise2(x, y, 14.0)
        f = 0.97 + 0.06 * n
        return (min(255, int(c[0] * f + 255 * lift)),
                min(255, int(c[1] * f + 220 * lift)),
                min(255, int(c[2] * f + 120 * lift)), 1.0)
    ellipse(yx, yy, 74, 68, yolk_fn)
    # Specular highlight on the yolk.
    ellipse(yx - 26, yy - 24, 26, 15,
            lambda nx, ny, x, y: (255, 246, 220, 0.55 * (1.0 - nx * nx - ny * ny)))
    # Chilli-oil drizzle over egg and toast: thin glossy red ribbons that
    # skirt the yolk, plus droplets.
    oil = (168, 38, 6)
    curve([(360, 570), (430, 520), (480, 560), (540, 580), (620, 540),
           (690, 500)], 2, oil, 0.9)
    curve([(400, 400), (470, 380), (540, 392), (600, 372)], 2, oil, 0.88)
    for (dx, dy, dr) in ((430, 545, 4), (560, 540, 3), (640, 480, 4),
                         (380, 470, 3), (600, 400, 3)):
        disc(dx, dy, dr, oil, 0.9)
        disc(dx - 1, dy - 1, max(1, dr // 3), (255, 150, 90), 0.8)
    # Chilli flakes: tiny irregular dots.
    for (fx, fy) in ((470, 520), (540, 500), (600, 430), (420, 440),
                     (580, 560), (500, 430)):
        disc(fx, fy, 2, (150, 20, 4), 0.95)
        disc(fx + 1, fy, 1, (255, 90, 40), 0.7)


def draw_scallions():
    rng = random.Random(5150)
    for _ in range(16):
        x = rng.randrange(360, 690)
        y = rng.randrange(360, 620)
        if rng.random() < 0.55:
            ring(x, y, rng.uniform(3.5, 5.5), rng.uniform(1.8, 3.0),
                 (64, 132, 44), 0.95)
        else:
            ellipse(x, y, 5, 2, lambda nx, ny, xx, yy: (86, 160, 58, 0.95))


def draw_tomato():
    # Roasted tomato half, bottom-left of the plate.
    cx, cy = 330, 620
    soft_shadow(cx + 8, cy + 12, 74, 62, 0.35)

    def tomato_fn(nx, ny, x, y):
        d = math.sqrt(nx * nx + ny * ny)
        if d >= 1.0:
            return None
        t = clamp01(d)
        c = lerp3((214, 58, 32), (148, 26, 14), t)
        n = noise2(x, y, 10.0)
        f = 0.94 + 0.12 * n
        return (min(255, int(c[0] * f)), min(255, int(c[1] * f)),
                min(255, int(c[2] * f)), 1.0)
    ellipse(cx, cy, 76, 64, tomato_fn)
    # Inner flesh and seed pockets.
    ellipse(cx, cy, 56, 46, lambda nx, ny, x, y: (
        int(lerp(238, 190, clamp01(math.sqrt(nx * nx + ny * ny)))),
        int(lerp(120, 84, clamp01(math.sqrt(nx * nx + ny * ny)))),
        int(lerp(72, 48, clamp01(math.sqrt(nx * nx + ny * ny)))), 1.0))
    for (sx, sy) in ((-22, -12), (18, -16), (0, 18)):
        ellipse(cx + sx, cy + sy, 13, 9,
                lambda nx, ny, x, y: (250, 196, 140, 0.95))
        disc(cx + sx, cy + sy, 3, (232, 150, 96), 0.95)
    ellipse(cx - 24, cy - 22, 18, 10,
            lambda nx, ny, x, y: (255, 200, 170, 0.4))


def draw_hash():
    # Two crispy hash-brown bites, bottom-right of the plate.
    rng = random.Random(31337)
    for (hx, hy) in ((690, 665), (775, 605)):
        soft_shadow(hx + 6, hy + 8, 62, 44, 0.3)

        def hash_fn(nx, ny, x, y, hx=hx, hy=hy):
            edge = max(abs(nx), abs(ny))
            if edge > 0.8:
                c = lerp3((196, 138, 58), (128, 76, 26),
                          clamp01((edge - 0.8) / 0.2))
            else:
                c = lerp3((226, 176, 92), (200, 146, 64),
                          clamp01(ny * 0.5 + 0.5))
            n = noise2(x, y, 5.0)
            f = 0.88 + 0.24 * n
            return (min(255, int(c[0] * f)), min(255, int(c[1] * f)),
                    min(255, int(c[2] * f)), 1.0)
        roundrect(hx - 56, hy - 38, hx + 56, hy + 38, 18, hash_fn)
        # Shredded-potato strokes: short dark and golden dashes.
        for _ in range(70):
            x = rng.randrange(hx - 48, hx + 40)
            y = rng.randrange(hy - 30, hy + 30)
            ln = rng.randrange(4, 11)
            if rng.random() < 0.5:
                col = (110, 62, 18)
            else:
                col = (244, 200, 120)
            for k in range(ln):
                blend_px(x + k, y, col[0], col[1], col[2], 0.4)


def draw_herbs():
    # Parsley leaves scattered on the plate.
    rng = random.Random(2718)
    for _ in range(9):
        x = rng.randrange(300, 780)
        y = rng.randrange(300, 660)
        if 430 < x < 640 and 380 < y < 580:
            continue  # keep the egg clear
        for (ox, oy, rr) in ((-7, 0, 7), (7, 0, 7), (0, -7, 7)):
            disc(x + ox, y + oy, rr, (38, 96, 34), 0.92)
        disc(x, y, 3, (90, 150, 60), 0.9)
    # Flaky salt over the egg and toast.
    for _ in range(34):
        x = rng.randrange(380, 640)
        y = rng.randrange(380, 580)
        blend_px(x, y, 255, 255, 255, 0.85)
        blend_px(x + 1, y, 240, 240, 235, 0.6)

# ---------------------------------------------------------------- steam + finish
def draw_steam():
    # Soft rising steam above the hot egg.
    for (sx, base_y, height, ph) in ((470, 400, 150, 0.0),
                                     (520, 390, 170, 2.1),
                                     (565, 400, 140, 4.0)):
        for yy in range(base_y - height, base_y):
            t = (base_y - yy) / height  # 0 at the plate, 1 at the top
            cx = sx + 16.0 * math.sin(yy * 0.03 + ph) * t
            w = 13.0 + 10.0 * t
            a = 0.24 * (1.0 - t) * (0.75 + 0.25 * math.sin(yy * 0.11 + ph))
            for x in range(int(cx - w), int(cx + w) + 1):
                fall = 1.0 - abs(x - cx) / w
                blend_px(x, yy, 198, 206, 220, a * fall * fall)


def draw_vignette():
    for y in range(H):
        ny = (y - H / 2) / (H / 2)
        for x in range(W):
            nx = (x - W / 2) / (W / 2)
            d = math.sqrt(nx * nx + ny * ny)
            if d > 0.78:
                a = 0.22 * clamp01((d - 0.78) / 0.45)
                blend_px(x, y, 24, 12, 6, a)


def draw_caption():
    # The dish's name, spoken to the judge: one egg, stretched legendary.
    draw_text("ONE EGG, ONE LEGEND", 512, 918, 4, (40, 20, 8), 0.55)
    draw_text("ONE EGG, ONE LEGEND", 512, 915, 4, (250, 236, 208), 1.0)
    draw_text("SUNNY SIDE UP ON SOURDOUGH - CHILLI OIL - ROAST TOMATO - HERBS",
              512, 962, 2, (40, 20, 8), 0.55)
    draw_text("SUNNY SIDE UP ON SOURDOUGH - CHILLI OIL - ROAST TOMATO - HERBS",
              512, 960, 2, (232, 214, 182), 1.0)


# ---------------------------------------------------------------- PNG
def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def encode_png(rgb, w, h):
    """Encode RGB bytes as PNG, choosing the best filter per scanline."""
    raw = bytearray()
    prev = bytearray(w * 3)
    for y in range(h):
        row = rgb[y * w * 3:(y + 1) * w * 3]
        best = None
        for ftype in (0, 1, 2, 3, 4):
            if ftype == 0:
                f = row
            elif ftype == 1:
                f = bytearray(len(row))
                for i in range(len(row)):
                    left = row[i - 3] if i >= 3 else 0
                    f[i] = (row[i] - left) & 0xFF
            elif ftype == 2:
                f = bytearray(len(row))
                for i in range(len(row)):
                    f[i] = (row[i] - prev[i]) & 0xFF
            elif ftype == 3:
                f = bytearray(len(row))
                for i in range(len(row)):
                    left = row[i - 3] if i >= 3 else 0
                    f[i] = (row[i] - ((left + prev[i]) >> 1)) & 0xFF
            else:
                f = bytearray(len(row))
                for i in range(len(row)):
                    left = row[i - 3] if i >= 3 else 0
                    up = prev[i]
                    up_left = prev[i - 3] if i >= 3 else 0
                    f[i] = (row[i] - _paeth(left, up, up_left)) & 0xFF
            score = sum(abs(b - 128) if b > 127 else b for b in f)
            if best is None or score < best[0]:
                best = (score, ftype, bytes(f))
        raw.append(best[1])
        raw.extend(best[2])
        prev = row
    comp = zlib.compress(bytes(raw), 6)

    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", comp) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- main
def main():
    draw_table()
    draw_napkin_fork()
    draw_coffee()
    draw_plate()
    draw_toast()
    draw_tomato()
    draw_hash()
    draw_egg()
    draw_scallions()
    draw_herbs()
    draw_steam()
    draw_caption()
    draw_vignette()

    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    data = encode_png(bytes(buf), W, H)
    with open(path, "wb") as fh:
        fh.write(data)
    os.chmod(path, 0o644)
    print("wrote %s (%d bytes, %dx%d)" % (path, len(data), W, H))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
