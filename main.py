#!/usr/bin/env python3
"""A tiny earnest kitchen robot proudly presenting a lopsided sourdough loaf.

Pure Python standard library only. The scene is drawn with a small custom
rasterizer at 2x supersampling (2048x2048) and box-downsampled to a
1024x1024 PNG, which gives smooth anti-aliased edges without any imaging
library. Output: /output/entry.png (or a path given as argv[1]).
"""

import binascii
import math
import os
import random
import struct
import sys
import zlib

SS = 2                 # supersampling factor
SIZE = 1024            # final image size
W = SIZE * SS
H = SIZE * SS


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t + 0.5) for i in range(3))


def shade(c, f):
    return tuple(max(0, min(255, int(v * f + 0.5))) for v in c)


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    # ---- low level row fill (coordinates already in supersampled space) ----
    def _row(self, y, x0, x1, c, alpha=1.0):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        base = (y * W + x0) * 3
        if alpha >= 1.0:
            self.buf[base:base + (x1 - x0) * 3] = bytes(c) * (x1 - x0)
        else:
            buf = self.buf
            ia = 1.0 - alpha
            r, g, b = c
            i = base
            for _ in range(x0, x1):
                buf[i] = int(buf[i] * ia + r * alpha)
                buf[i + 1] = int(buf[i + 1] * ia + g * alpha)
                buf[i + 2] = int(buf[i + 2] * ia + b * alpha)
                i += 3

    # ---- shapes (coordinates in final 1024 space) ----
    def rect(self, x, y, w, h, c, alpha=1.0):
        x0, x1 = int(x * SS), int((x + w) * SS)
        for yy in range(int(y * SS), int((y + h) * SS)):
            self._row(yy, x0, x1, c, alpha)

    def rect_grad_v(self, x, y, w, h, top, bottom):
        x0, x1 = int(x * SS), int((x + w) * SS)
        y0, y1 = int(y * SS), int((y + h) * SS)
        span = max(1, y1 - y0 - 1)
        for yy in range(y0, y1):
            self._row(yy, x0, x1, lerp(top, bottom, (yy - y0) / span))

    def ellipse(self, cx, cy, rx, ry, c, alpha=1.0):
        y0, y1 = int((cy - ry) * SS), int((cy + ry) * SS)
        for yy in range(y0, y1 + 1):
            dy = (yy / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self._row(yy, int((cx - dx) * SS), int((cx + dx) * SS), c, alpha)

    def ellipse_grad(self, cx, cy, rx, ry, top, bottom):
        y0, y1 = int((cy - ry) * SS), int((cy + ry) * SS)
        span = max(1, y1 - y0)
        for yy in range(y0, y1 + 1):
            dy = (yy / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self._row(yy, int((cx - dx) * SS), int((cx + dx) * SS),
                      lerp(top, bottom, (yy - y0) / span))

    def circle(self, cx, cy, r, c, alpha=1.0):
        self.ellipse(cx, cy, r, r, c, alpha)

    def rrect(self, x, y, w, h, r, c, alpha=1.0):
        self.rect(x + r, y, w - 2 * r, h, c, alpha)
        self.rect(x, y + r, w, h - 2 * r, c, alpha)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, c, alpha)

    def rrect_grad(self, x, y, w, h, r, top, bottom):
        y0, y1 = int(y * SS), int((y + h) * SS)
        span = max(1, y1 - y0)
        for yy in range(y0, y1):
            fy = yy / SS
            inset = 0.0
            if fy < y + r:
                d = (y + r - fy) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - d * d))
            elif fy > y + h - r:
                d = (fy - (y + h - r)) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - d * d))
            self._row(yy, int((x + inset) * SS), int((x + w - inset) * SS),
                      lerp(top, bottom, (yy - y0) / span))

    def poly(self, pts, c, alpha=1.0):
        sp = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in sp]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(sp)
        for yy in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x1, yy1 = sp[i]
                x2, yy2 = sp[(i + 1) % n]
                if (yy1 <= yy < yy2) or (yy2 <= yy < yy1):
                    xs.append(x1 + (yy - yy1) / (yy2 - yy1) * (x2 - x1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._row(yy, int(xs[i]), int(xs[i + 1]), c, alpha)

    def line(self, x1, y1, x2, y2, w, c, alpha=1.0):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy) or 1.0
        px, py = -dy / length * w / 2, dx / length * w / 2
        self.poly([(x1 + px, y1 + py), (x2 + px, y2 + py),
                   (x2 - px, y2 - py), (x1 - px, y1 - py)], c, alpha)
        self.circle(x1, y1, w / 2, c, alpha)
        self.circle(x2, y2, w / 2, c, alpha)

    def polyline(self, pts, w, c, alpha=1.0):
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                      w, c, alpha)

    def arc(self, cx, cy, r, a0, a1, w, c, alpha=1.0, ry=None):
        steps = max(8, int(abs(a1 - a0) * r / 6))
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r * math.cos(a),
                        cy + (ry if ry is not None else r) * math.sin(a)))
        self.polyline(pts, w, c, alpha)

    def heart(self, cx, cy, size, c, alpha=1.0):
        pts = []
        for i in range(48):
            t = 2 * math.pi * i / 48
            x = 16 * math.sin(t) ** 3
            y = (13 * math.cos(t) - 5 * math.cos(2 * t)
                 - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append((cx + x * size / 17.0, cy - y * size / 17.0))
        self.poly(pts, c, alpha)

    def sparkle(self, cx, cy, r, c, alpha=1.0):
        pts = []
        for i in range(8):
            a = math.pi / 2 + i * math.pi / 4
            rad = r if i % 2 == 0 else r * 0.28
            pts.append((cx + rad * math.cos(a), cy - rad * math.sin(a)))
        self.poly(pts, c, alpha)

    def save_png(self, path):
        # box downsample SS x SS -> final size, then PNG-encode
        raw = bytearray()
        buf = self.buf
        for y in range(SIZE):
            raw.append(0)
            r0 = (y * SS) * W * 3
            r1 = (y * SS + 1) * W * 3
            for x in range(SIZE):
                i = r0 + x * SS * 3
                j = r1 + x * SS * 3
                raw.append((buf[i] + buf[i + 3] + buf[j] + buf[j + 3]) >> 2)
                raw.append((buf[i + 1] + buf[i + 4] + buf[j + 1] + buf[j + 4]) >> 2)
                raw.append((buf[i + 2] + buf[i + 5] + buf[j + 2] + buf[j + 5]) >> 2)

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", binascii.crc32(tag + data) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as fh:
            fh.write(png)
        return len(png)


# ---------------------------------------------------------------- palette
INK = (74, 44, 34)          # warm dark brown outline
WALL_TOP = (255, 226, 178)
WALL_BOT = (247, 186, 130)
TILE = (250, 205, 160)
TILE_LINE = (226, 164, 116)
WOOD_TOP = (196, 128, 74)
WOOD_BOT = (146, 84, 46)
CREAM = (255, 248, 232)
TEAL = (46, 164, 158)
TEAL_D = (28, 116, 116)
TEAL_L = (120, 216, 202)
ORANGE = (244, 130, 62)
PINK = (250, 150, 150)
RED = (214, 64, 70)
GOLD = (232, 160, 74)
CRUST_D = (166, 94, 38)
CRUST_L = (250, 196, 110)
FLOUR = (255, 252, 244)
NAVY = (38, 40, 66)
GREEN = (96, 168, 92)
GREEN_D = (58, 122, 66)


def rot_pts(cx, cy, pts, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts]


def loaf_points(scale=1.0, bulge=1.0):
    """Lopsided loaf outline in local coords: big bulge upper-right,
    flattened bottom, a droopy lobe lower-left."""
    pts = []
    for i in range(72):
        t = 2 * math.pi * i / 72
        ct, st = math.cos(t), math.sin(t)
        x = 298 * ct
        y = 188 * st
        # bulge toward upper right (the comically over-proofed side)
        d = math.exp(-((t - (-0.7)) ** 2) / 0.55) if t < math.pi else \
            math.exp(-((t - (2 * math.pi - 0.7)) ** 2) / 0.55)
        x *= 1.0 + 0.10 * bulge * d
        y *= 1.0 + 0.20 * bulge * d
        # droopy lobe lower-left
        d2 = math.exp(-((t - 2.45) ** 2) / 0.35)
        x *= 1.0 + 0.07 * d2
        y += 30 * d2
        # flatten the bottom a little
        if y > 142:
            y = 142 + (y - 142) * 0.42
        pts.append((x * scale, y * scale))
    return pts


def draw_background(cv, rng):
    cv.rect_grad_v(0, 0, SIZE, 780, WALL_TOP, WALL_BOT)
    # warm radial glow behind the hero
    for r, c in ((470, (254, 228, 184)), (390, (255, 234, 196)),
                 (310, (255, 242, 210))):
        cv.ellipse(512, 470, r, r * 0.92, c)
    # backsplash tiles
    cv.rect(0, 486, SIZE, 274, TILE)
    for x in range(0, SIZE + 1, 128):
        cv.rect(x - 2, 486, 4, 274, TILE_LINE)
    for y in range(486, 761, 92):
        cv.rect(0, y - 2, SIZE, 4, TILE_LINE)
    cv.rect(0, 480, SIZE, 10, shade(TILE_LINE, 0.9))
    # bunting across the top
    cols = [(244, 130, 62), (46, 164, 158), (250, 196, 90),
            (250, 150, 150), (120, 190, 110)]
    for i in range(11):
        x = 30 + i * 96
        sag = 26 * math.sin(math.pi * (i + 0.5) / 11)
        cv.poly([(x, 6 + sag), (x + 78, 6 + sag + 8), (x + 39, 66 + sag)],
                cols[i % len(cols)])
    cv.polyline([(0, 8), (256, 34), (512, 40), (768, 34), (1024, 8)],
                5, shade(INK, 1.25))


def draw_window(cv):
    x, y, w, h = 52, 118, 252, 330
    cv.rrect(x - 10, y - 10, w + 20, h + 20, 26, shade(INK, 1.15))
    cv.rrect_grad(x, y, w, h, 20, (168, 222, 244), (255, 236, 190))
    cv.circle(x + 62, y + 66, 34, (255, 214, 96))
    cv.circle(x + 62, y + 66, 46, (255, 226, 140), alpha=0.45)
    cv.ellipse(x + 170, y + 84, 52, 20, (255, 255, 255), alpha=0.9)
    cv.ellipse(x + 205, y + 70, 36, 16, (255, 255, 255), alpha=0.9)
    # rolling hills, kept strictly inside the window frame
    hill = [(x, y + h)]
    for i in range(17):
        t = i / 16
        hill.append((x + w * t, y + h - 58 - 44 * math.sin(math.pi * t * 0.9)))
    hill.append((x + w, y + h))
    cv.poly(hill, (140, 205, 130))
    hill2 = [(x, y + h)]
    for i in range(17):
        t = i / 16
        hill2.append((x + w * t, y + h - 26 - 40 * math.sin(math.pi * (0.25 + t * 0.75))))
    hill2.append((x + w, y + h))
    cv.poly(hill2, (104, 184, 112))
    cv.rect(x + w / 2 - 6, y, 12, h, (146, 96, 60))
    cv.rect(x, y + h / 2 - 6, w, 12, (146, 96, 60))
    # curtains
    for side in (0, 1):
        cx = x - 6 if side == 0 else x + w + 6
        sgn = 1 if side == 0 else -1
        pts = [(cx, y - 16), (cx + sgn * 58, y - 8), (cx + sgn * 34, y + 150),
               (cx + sgn * 52, y + 300), (cx + sgn * 8, y + h + 6),
               (cx - sgn * 6, y + 160)]
        cv.poly(pts, (232, 108, 96))
        cv.poly([(cx + sgn * 18, y), (cx + sgn * 30, y + 140),
                 (cx + sgn * 24, y + 290), (cx + sgn * 10, y + 150)],
                (246, 140, 124))
    cv.line(x - 22, y - 24, x + w + 22, y - 24, 10, (120, 76, 48))
    cv.circle(x - 26, y - 24, 11, GOLD)
    cv.circle(x + w + 26, y - 24, 11, GOLD)
    # sill + plant
    cv.rrect(x - 22, y + h + 8, w + 44, 22, 9, (160, 104, 62))
    px, py = x + 56, y + h + 8
    cv.poly([(px - 30, py), (px + 30, py), (px + 20, py - 44), (px - 20, py - 44)],
            (214, 110, 70))
    for dx, dy, r in ((-26, -66, 24), (0, -84, 30), (28, -64, 24), (0, -56, 26)):
        cv.circle(px + dx, py + dy, r, GREEN)
        cv.circle(px + dx - 7, py + dy - 8, r * 0.55, shade(GREEN, 1.18))
    # sunlight shaft
    cv.poly([(x + 30, y + 40), (x + w - 10, y + 90), (640, 800), (300, 820)],
            (255, 240, 190), alpha=0.16)


def draw_shelf_and_utensils(cv):
    # shelf with jars, top right
    cv.rrect(712, 252, 286, 20, 8, (146, 92, 54))
    cv.poly([(736, 272), (764, 272), (736, 306)], (120, 74, 44))
    cv.poly([(946, 272), (974, 272), (974, 306)], (120, 74, 44))
    jars = [(726, 176, 56, 76, (250, 214, 140)), (796, 156, 64, 96, (240, 170, 120)),
            (876, 182, 52, 70, (196, 226, 200))]
    for jx, jy, jw, jh, fill in jars:
        cv.rrect(jx, jy, jw, jh, 14, (255, 244, 220))
        cv.rrect(jx + 6, jy + jh * 0.38, jw - 12, jh * 0.56, 10, fill)
        cv.rrect(jx - 3, jy - 14, jw + 6, 20, 8, (176, 104, 62))
        cv.line(jx + 13, jy + 16, jx + 13, jy + jh - 18, 7,
                (255, 255, 255), alpha=0.55)
    # hanging rail + utensils, top right under shelf / top left
    cv.line(700, 330, 990, 330, 8, (120, 76, 48))
    # ladle, far right so the loaf and arm don't hide it
    cv.line(968, 332, 968, 412, 9, (150, 150, 160))
    cv.ellipse(968, 436, 28, 25, (176, 180, 190))
    cv.ellipse(968, 432, 19, 16, (140, 146, 158))
    # spatula
    cv.line(822, 332, 822, 404, 9, (170, 116, 70))
    cv.rrect(796, 404, 52, 66, 12, TEAL)
    for i in range(3):
        cv.line(810 + i * 12, 418, 810 + i * 12, 456, 6, TEAL_D)
    # whisk: nested wire loops
    cv.line(902, 332, 902, 388, 11, (120, 76, 48))
    for rx in (13, 24, 35):
        cv.arc(902, 442, rx, 0, 2 * math.pi, 5, (170, 174, 184), ry=56)
    # frying pan, top-left of backsplash
    cv.line(96, 500, 96, 548, 12, INK)
    cv.circle(96, 606, 58, (70, 66, 78))
    cv.circle(96, 606, 46, (96, 92, 106))
    cv.circle(96, 606, 20, (250, 196, 90))
    cv.ellipse(96, 606, 30, 24, (255, 240, 210), alpha=0.85)
    cv.circle(96, 606, 15, ORANGE)
    # small wall clock
    cv.circle(952, 108, 52, INK)
    cv.circle(952, 108, 44, CREAM)
    for i in range(12):
        a = i * math.pi / 6
        cv.circle(952 + 36 * math.cos(a), 108 + 36 * math.sin(a), 3.4, INK)
    cv.line(952, 108, 952, 80, 7, INK)
    cv.line(952, 108, 974, 120, 7, RED)
    cv.circle(952, 108, 6, INK)


def draw_oven(cv):
    x, y, w, h = 776, 540, 224, 252
    cv.rrect(x - 6, y - 6, w + 12, h + 12, 22, shade(INK, 1.1))
    cv.rrect_grad(x, y, w, h, 18, (240, 226, 208), (206, 184, 158))
    for i in range(4):
        cx = x + 36 + i * 52
        cv.circle(cx, y + 34, 15, (90, 84, 96))
        cv.circle(cx, y + 34, 9, (150, 144, 158))
        cv.line(cx, y + 34, cx + 8, y + 26, 5, RED)
    cv.line(x + 22, y + 74, x + w - 22, y + 74, 12, (120, 114, 126))
    # glowing window with a little loaf inside
    cv.rrect(x + 26, y + 96, w - 52, 118, 16, (66, 40, 34))
    cv.rrect_grad(x + 36, y + 106, w - 72, 98, 12, (255, 176, 84), (214, 96, 40))
    cv.ellipse(x + w / 2, y + 182, 58, 30, CRUST_D)
    cv.ellipse(x + w / 2 - 6, y + 172, 48, 24, GOLD)
    cv.line(x + w / 2 - 30, y + 168, x + w / 2 - 8, y + 160, 7, CRUST_L)
    cv.line(x + w / 2 + 2, y + 164, x + w / 2 + 26, y + 158, 7, CRUST_L)
    cv.rrect(x + 36, y + 106, w - 72, 30, 12, (255, 255, 255), alpha=0.20)


def draw_counter(cv, rng):
    # counter surface in perspective + front edge
    cv.poly([(0, 760), (1024, 760), (1024, 1024), (0, 1024)], WOOD_TOP)
    cv.rect_grad_v(0, 760, 1024, 264, WOOD_TOP, WOOD_BOT)
    for i, x in enumerate(range(-160, 1200, 170)):
        cv.line(x, 1024, x + 90, 762, 5, shade(WOOD_BOT, 0.92), alpha=0.8)
    for _ in range(46):
        x, y = rng.uniform(10, 1010), rng.uniform(790, 1005)
        ln = rng.uniform(30, 90)
        cv.line(x, y, x + ln, y + rng.uniform(-4, 4), 3.4,
                shade(WOOD_BOT, 1.06), alpha=0.55)
    cv.rect(0, 752, 1024, 14, shade(WOOD_TOP, 1.16))
    cv.rect(0, 766, 1024, 6, shade(WOOD_BOT, 0.9))


def draw_flour_sack(cv):
    x, y = 158, 972          # base centre
    cv.ellipse(x, y - 4, 104, 20, (90, 50, 30), alpha=0.35)
    body = [(x - 84, y), (x - 92, y - 130), (x - 66, y - 196),
            (x + 66, y - 196), (x + 92, y - 130), (x + 84, y)]
    cv.poly([(px + (6 if px > x else -6), py + 4) for px, py in body], INK)
    cv.poly(body, (238, 220, 188))
    cv.poly([(x - 92, y - 130), (x - 66, y - 196), (x - 30, y - 196),
             (x - 44, y - 60), (x - 84, y)], (226, 204, 168))
    # folded cuff + flour mound
    cv.rrect(x - 74, y - 226, 148, 46, 18, (214, 188, 148))
    cv.ellipse(x, y - 224, 66, 26, FLOUR)
    cv.ellipse(x - 26, y - 238, 36, 20, FLOUR)
    cv.ellipse(x + 28, y - 234, 30, 17, (244, 238, 226))
    # wheat emblem (no text)
    cv.line(x, y - 44, x, y - 138, 7, (196, 140, 70))
    for i in range(4):
        gy = y - 66 - i * 20
        cv.ellipse(x - 20, gy, 20, 10, GOLD)
        cv.ellipse(x + 20, gy, 20, 10, GOLD)
    cv.ellipse(x, y - 150, 11, 22, GOLD)
    # spilled flour
    cv.ellipse(x + 108, y - 2, 62, 15, FLOUR, alpha=0.9)
    cv.ellipse(x - 96, y + 8, 48, 12, FLOUR, alpha=0.8)


def draw_bowl_and_props(cv, rng):
    # mixing bowl with eggs, bottom right
    x, y = 862, 966
    cv.ellipse(x, y + 6, 118, 20, (90, 50, 30), alpha=0.35)
    for dx, dy in ((-54, -78), (0, -94), (56, -76), (-27, -62), (29, -60)):
        cv.ellipse(x + dx, y + dy, 30, 38, INK)
        cv.ellipse(x + dx, y + dy - 3, 27, 35, (255, 240, 220))
        cv.ellipse(x + dx - 9, y + dy - 17, 11, 15, (255, 255, 255), alpha=0.8)
    pts = [(x - 116, y - 58)]
    for i in range(25):
        a = math.pi * i / 24
        pts.append((x - 116 * math.cos(a), y - 58 + 74 * math.sin(a)))
    cv.poly([(px, py + 6) for px, py in pts], INK)
    cv.poly(pts, TEAL)
    cv.poly([(px, py) for px, py in pts[4:14]], TEAL_L)
    cv.ellipse(x, y - 58, 116, 24, TEAL_D)
    cv.ellipse(x, y - 60, 102, 18, (24, 96, 98))
    # wooden spoon resting in bowl
    cv.line(x + 52, y - 72, x + 108, y - 156, 15, (196, 140, 84))
    cv.ellipse(x + 114, y - 170, 23, 30, INK)
    cv.ellipse(x + 114, y - 172, 20, 27, (214, 160, 102))
    cv.ellipse(x + 114, y - 172, 12, 19, (196, 140, 84))
    # wheat stalks in a jar, left of robot
    jx, jy = 282, 958
    for lean in (-40, -15, 10, 34):
        top_x, top_y = jx + lean, jy - 246 + abs(lean) * 0.5
        cv.line(jx, jy - 88, top_x, top_y + 58, 5, (206, 164, 84))
        for i in range(5):
            gy = top_y + i * 16
            gx = top_x - lean * i * 0.03
            cv.ellipse(gx - 11, gy, 12, 7, GOLD)
            cv.ellipse(gx + 11, gy, 12, 7, shade(GOLD, 1.1))
        cv.ellipse(top_x, top_y - 13, 8, 16, CRUST_L)
    cv.rrect(jx - 34, jy - 96, 68, 96, 14, (196, 226, 228))
    cv.rrect(jx - 34, jy - 96, 68, 22, 10, (160, 204, 208))
    cv.line(jx - 20, jy - 78, jx - 20, jy - 16, 7, (255, 255, 255), alpha=0.6)


def draw_loaf(cv, rng):
    cx, cy, tilt = 512, 288, -8
    # soft shadow the loaf casts on the robot's head
    cv.ellipse(cx, 466, 240, 46, (120, 70, 40), alpha=0.16)
    # outline
    cv.poly(rot_pts(cx, cy, loaf_points(1.045), tilt), INK)
    # crust layers, shrinking toward the lit upper-left
    layers = [(1.0, CRUST_D), (0.965, (196, 116, 48)), (0.92, GOLD),
              (0.855, (240, 176, 92)), (0.76, CRUST_L)]
    for i, (s, c) in enumerate(layers):
        pts = [(x - i * 7, y - i * 6) for x, y in loaf_points(s)]
        cv.poly(rot_pts(cx, cy, pts, tilt), c)
    # toasted speckles
    for _ in range(130):
        a, rr = rng.uniform(0, 2 * math.pi), math.sqrt(rng.random()) * 0.9
        lx, ly = 292 * rr * math.cos(a), 178 * rr * math.sin(a)
        px, py = rot_pts(cx, cy, [(lx, ly)], tilt)[0]
        cv.ellipse(px, py, rng.uniform(3, 8), rng.uniform(2, 5),
                   rng.choice([CRUST_D, (214, 140, 66), CRUST_L]), alpha=0.45)
    # flour dusting patches (kept faint so they read as dust, not icing)
    for lx, ly, rx, ry in ((-150, -86, 76, 28), (60, -128, 92, 30),
                           (196, -52, 58, 24), (-40, -28, 66, 24)):
        px, py = rot_pts(cx, cy, [(lx, ly)], tilt)[0]
        cv.ellipse(px, py, rx, ry, FLOUR, alpha=0.12)
    # scoring slashes: pale leaf-shaped opened cuts, diagonal like a
    # baker's lame strokes, each with a darker lower lip and a crisp ear
    for lx, ly, ln in ((-196, -18, 128), (-72, -78, 146), (62, -92, 142),
                       (188, -44, 108)):
        ang = math.radians(28)          # slash direction in loaf space
        ux, uy = math.cos(ang), math.sin(ang)
        vx, vy = -uy, ux
        for scale_w, col, off in ((1.0, (222, 164, 92), 7),
                                  (0.82, (255, 232, 190), 0)):
            pts = []
            for i in range(17):
                t = i / 16
                wdt = 17 * scale_w * math.sin(math.pi * t) ** 0.8
                pts.append((lx + ux * ln * t + vx * (wdt + off),
                            ly + uy * ln * t + vy * (wdt + off)))
            for i in range(16, -1, -1):
                t = i / 16
                wdt = 17 * scale_w * math.sin(math.pi * t) ** 0.8
                pts.append((lx + ux * ln * t - vx * (wdt - off),
                            ly + uy * ln * t - vy * (wdt - off)))
            cv.poly(rot_pts(cx, cy, pts, tilt), col)
        ear = [(lx + ux * ln * t - vx * 15, ly + uy * ln * t - vy * 15)
               for t in (0.15, 0.4, 0.65, 0.88)]
        cv.polyline(rot_pts(cx, cy, ear, tilt), 7, (255, 244, 214))
    # glossy highlight sweep
    cv.arc(cx - 70, cy - 44, 205, math.radians(200), math.radians(290),
           18, (255, 240, 206), alpha=0.28, ry=128)


def handprint(cv, cx, cy, s, alpha=0.75):
    cv.ellipse(cx, cy, 17 * s, 20 * s, FLOUR, alpha=alpha)
    for dx, dy, ln in ((-20, -24, 15), (-7, -32, 18), (7, -32, 18), (20, -24, 14)):
        cv.ellipse(cx + dx * s, cy + dy * s, 6.5 * s, ln * s, FLOUR, alpha=alpha)
    cv.ellipse(cx + 26 * s, cy + 2 * s, 6 * s, 13 * s, FLOUR, alpha=alpha)


def draw_robot(cv, rng):
    # ---- legs & shoes (behind body bottom) ----
    cv.ellipse(512, 966, 252, 34, (90, 50, 30), alpha=0.38)
    for sx in (428, 596):
        cv.rrect(sx - 26, 884, 52, 62, 20, TEAL_D)
        cv.ellipse(sx, 952, 66, 30, INK)
        cv.ellipse(sx, 946, 60, 26, ORANGE)
        cv.ellipse(sx - 18, 936, 26, 11, (255, 180, 120))
        cv.ellipse(sx + 22, 950, 20, 9, FLOUR, alpha=0.7)

    # ---- arms raised, presenting the loaf ----
    arms = [([(368, 742), (252, 616), (262, 492)], (262, 466)),
            ([(656, 742), (772, 600), (762, 462)], (762, 436))]
    for pts, (hx, hy) in arms:
        cv.polyline(pts, 74, INK)
        cv.polyline(pts, 58, TEAL)
        cv.polyline([(x - 8, y - 6) for x, y in pts], 20, TEAL_L)
        cv.circle(pts[1][0], pts[1][1], 34, TEAL_D)      # elbow joint
        cv.circle(pts[1][0], pts[1][1], 15, GOLD)
        cv.circle(pts[2][0], pts[2][1], 30, ORANGE)      # cuff
    # ---- body ----
    cv.ellipse(512, 812, 196, 168, INK)
    cv.ellipse_grad(512, 806, 186, 160, TEAL_L, TEAL_D)
    cv.ellipse(512, 800, 150, 128, TEAL)
    # belly panel
    cv.ellipse(512, 834, 118, 104, shade(TEAL_D, 0.8))
    cv.ellipse_grad(512, 828, 110, 97, (255, 250, 236), (244, 226, 196))
    # glowing heart core + gauge
    cv.heart(512, 824, 42, (255, 190, 190), alpha=0.65)
    cv.heart(512, 824, 34, RED)
    cv.ellipse(497, 807, 11, 7, (255, 255, 255), alpha=0.85)
    cv.arc(512, 884, 44, math.radians(200), math.radians(340), 11,
           (214, 196, 168), ry=30)
    for i, c in enumerate([GREEN, GOLD, RED]):
        a = math.radians(215 + i * 55)
        cv.circle(512 + 44 * math.cos(a), 884 + 30 * math.sin(a), 8, c)
    cv.line(512, 884, 536, 866, 7, INK)
    cv.circle(512, 884, 7, INK)
    for bx, c in ((428, GOLD), (596, GOLD)):
        cv.circle(bx, 742, 13, c)
        cv.circle(bx - 4, 738, 5, (255, 240, 200))
    handprint(cv, 386, 856, 0.8, alpha=0.55)
    handprint(cv, 646, 776, 0.6, alpha=0.45)
    # flour smears on body
    for _ in range(26):
        a, rr = rng.uniform(0, 2 * math.pi), rng.uniform(0.55, 0.97)
        cv.ellipse(512 + 186 * rr * math.cos(a), 806 + 158 * rr * math.sin(a),
                   rng.uniform(4, 13), rng.uniform(3, 8), FLOUR, alpha=0.5)

    # ---- neck rings ----
    for i in range(3):
        cv.rrect(472, 648 + i * 16, 80, 13, 6, shade(TEAL_D, 0.85 + i * 0.12))

    # ---- head ----
    # ear knobs
    for ex, sgn in ((302, -1), (722, 1)):
        cv.circle(ex, 578, 44, INK)
        cv.circle(ex, 578, 36, ORANGE)
        cv.circle(ex, 578, 20, GOLD)
        cv.circle(ex, 578, 9, INK)
        cv.line(ex, 578, ex + sgn * 0, 560, 6, INK)
    cv.ellipse(512, 566, 216, 192, INK)
    cv.ellipse_grad(512, 560, 206, 183, (255, 252, 240), (238, 224, 198))
    # subtle enamel seam + two rivets on the forehead
    cv.arc(512, 566, 188, math.radians(215), math.radians(325), 6,
           (222, 206, 182), ry=166)
    for rx in (392, 632):
        cv.circle(rx, 452, 7, (206, 188, 160))
    # gold star hairpin on the forehead, clear of the loaf
    cv.sparkle(668, 492, 26, GOLD)
    cv.sparkle(668, 492, 16, (255, 226, 140))
    # red baker's neckerchief: band under the chin, knot, two tails
    cv.poly([(428, 724), (596, 724), (560, 772), (512, 758), (464, 772)], INK)
    cv.poly([(434, 722), (590, 722), (556, 764), (512, 750), (468, 764)], RED)
    cv.poly([(512, 752), (478, 762), (492, 798), (516, 782)], shade(RED, 0.88))
    cv.poly([(512, 752), (546, 762), (532, 798), (508, 782)], RED)
    cv.circle(512, 756, 17, INK)
    cv.circle(512, 754, 14, (232, 84, 88))
    cv.circle(506, 748, 5, (255, 180, 180))

    # ---- face: huge eyes looking up at the loaf ----
    for ex in (436, 588):
        cv.ellipse(ex, 566, 58, 74, INK)
        cv.ellipse(ex, 566, 52, 68, (255, 255, 255))
        cv.ellipse(ex, 548, 40, 54, NAVY)
        cv.ellipse(ex, 556, 30, 42, (52, 56, 96))
        cv.circle(ex - 15, 526, 15, (255, 255, 255))
        cv.circle(ex + 16, 572, 8, (255, 255, 255), alpha=0.9)
        cv.circle(ex + 8, 516, 6, (255, 255, 255), alpha=0.8)
        # upper lash line + raised brow
        cv.arc(ex, 562, 56, math.radians(195), math.radians(345), 10, INK,
               ry=70)
        cv.arc(ex, 486, 44, math.radians(205), math.radians(335), 11, INK,
               ry=26)
    # nose + open proud smile
    cv.ellipse(512, 618, 17, 12, ORANGE)
    cv.ellipse(506, 613, 6, 4, (255, 196, 140))
    # wide proud grin: open mouth, small teeth, tongue
    cv.ellipse(512, 664, 58, 38, INK)
    cv.ellipse(512, 662, 52, 33, (122, 40, 44))
    cv.ellipse(512, 684, 32, 16, (244, 130, 140))
    cv.rrect(490, 635, 44, 15, 6, (255, 255, 255))
    cv.line(512, 637, 512, 648, 4, (220, 210, 196))
    cv.arc(512, 650, 62, math.radians(18), math.radians(162), 9, INK, ry=42)
    # grin creases at the corners
    cv.arc(448, 648, 16, math.radians(60), math.radians(150), 7, INK, ry=20)
    cv.arc(576, 648, 16, math.radians(30), math.radians(120), 7, INK, ry=20)
    # rosy cheeks + flour dusting
    for cx in (372, 652):
        cv.ellipse(cx, 640, 44, 28, PINK, alpha=0.75)
        cv.ellipse(cx, 634, 28, 17, (255, 182, 182), alpha=0.8)
    handprint(cv, 660, 690, 0.62, alpha=0.55)
    for _ in range(34):
        a, rr = rng.uniform(0, 2 * math.pi), rng.uniform(0.35, 0.96)
        cv.circle(512 + 200 * rr * math.cos(a), 560 + 176 * rr * math.sin(a),
                  rng.uniform(2.5, 6.5), FLOUR, alpha=0.65)

    # ---- hands gripping the loaf (drawn over loaf bottom edge later) ----
    return [(262, 466), (762, 436)]


def draw_hands(cv, hands):
    for hx, hy in hands:
        cv.circle(hx, hy, 46, INK)
        cv.circle(hx, hy, 39, (255, 244, 224))
        for dx in (-24, -8, 8, 24):
            cv.ellipse(hx + dx, hy - 34, 11, 20, INK)
            cv.ellipse(hx + dx, hy - 36, 8.5, 17, (255, 244, 224))
        cv.ellipse(hx - 12, hy - 8, 16, 10, (255, 255, 255), alpha=0.8)
        handprint(cv, hx + 6, hy + 10, 0.55, alpha=0.7)


def draw_foreground(cv, rng):
    """Rolling pin in front of the robot's feet, for depth."""
    cv.line(292, 1014, 656, 980, 38, (90, 50, 30), alpha=0.30)
    cv.line(276, 998, 344, 990, 20, (160, 104, 62))
    cv.line(604, 968, 672, 960, 20, (160, 104, 62))
    cv.line(340, 988, 608, 966, 46, INK)
    cv.line(340, 988, 608, 966, 38, (226, 178, 122))
    cv.line(348, 978, 600, 958, 12, (244, 206, 156))
    for _ in range(18):
        t = rng.random()
        cv.circle(350 + t * 248, 976 - t * 20 + rng.uniform(-8, 8),
                  rng.uniform(3, 7), FLOUR, alpha=0.85)


def draw_steam_and_magic(cv, rng):
    # steam curls rising off the crust into little hearts
    for sx, sy, s in ((316, 128, 0.9), (512, 84, 1.15), (706, 116, 0.85)):
        pts = []
        for i in range(17):
            t = i / 16
            pts.append((sx + 20 * s * math.sin(t * math.pi * 1.6),
                        sy + 58 * s * (1 - t)))
        cv.polyline(pts, 10 * s, (255, 252, 246), alpha=0.65)
        cv.heart(sx, sy - 24 * s, 28 * s, (250, 150, 150), alpha=0.95)
        cv.ellipse(sx - 8 * s, sy - 33 * s, 6 * s, 4.5 * s,
                   (255, 255, 255), alpha=0.9)
    # sparkles + flour dust in the air
    for sx, sy, r in ((196, 300, 22), (838, 300, 26), (150, 560, 17),
                      (884, 640, 19), (250, 150, 15), (790, 120, 16)):
        cv.sparkle(sx, sy, r, (255, 214, 110))
        cv.sparkle(sx, sy, r * 0.55, (255, 240, 200))
    for _ in range(90):
        x, y = rng.uniform(30, 994), rng.uniform(60, 900)
        cv.circle(x, y, rng.uniform(1.8, 4.6), FLOUR,
                  alpha=rng.uniform(0.35, 0.85))
    # flour footprints wandering across the counter
    for fx, fy, s in ((330, 986, 1.0), (392, 1004, 0.9), (648, 992, 1.0),
                      (716, 1010, 0.85), (262, 962, 0.8)):
        cv.ellipse(fx, fy, 17 * s, 10 * s, FLOUR, alpha=0.85)
        for dx in (-13, -4, 5, 13):
            cv.circle(fx + dx * s, fy - 13 * s, 4.4 * s, FLOUR, alpha=0.85)
    # vignette corners for warmth
    for cx, cy in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        cv.ellipse(cx, cy, 340, 340, (120, 62, 30), alpha=0.13)


def main():
    rng = random.Random(20261227)
    cv = Canvas()
    draw_background(cv, rng)
    draw_window(cv)
    draw_shelf_and_utensils(cv)
    draw_oven(cv)
    draw_counter(cv, rng)
    draw_flour_sack(cv)
    draw_bowl_and_props(cv, rng)
    hands = draw_robot(cv, rng)
    draw_loaf(cv, rng)
    draw_hands(cv, hands)
    draw_foreground(cv, rng)
    draw_steam_and_magic(cv, rng)

    if len(sys.argv) > 1:
        out = sys.argv[1]
    elif os.path.isdir("/output"):
        out = "/output/entry.png"
    else:
        out = "entry.png"
    size = cv.save_png(out)
    print(f"wrote {out} ({size} bytes, {SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
