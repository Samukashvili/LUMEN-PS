"""The README's opening picture: scanned subjects, lit from their maps by a light that circles them.

    python docs/illustrations/hero.py [--draft]
"""
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docs/assets"
W, H, FRAMES = 1280, 560, 48
BACK = 0.030                                               # linear grey, about #303030
# session, x, y of the centre, length in px, turn in degrees clockwise
LAYOUT = [
    ("kiwi-leaf*/out", 640, 292, 452, 0),
    ("dry-leaves*/out/subject_08", 232, 150, 350, 14),
    ("dry-leaves*/out/subject_03", 1062, 408, 372, 168),
    ("flower-1*/out/subject_02", 1068, 150, 270, 200),
    ("flower-2*/out/subject_05", 214, 412, 262, -24),
    ("flower-1*/out/subject_01", 422, 500, 176, 40),
    ("dry-leaves*/out/subject_01", 878, 78, 228, 160),
]


def load(path):
    a = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    a = a.astype(np.float32) / np.iinfo(a.dtype).max
    return a[..., ::-1] if a.ndim == 3 else a


def compose():
    colour, slope = np.full((H, W, 3), BACK, np.float32), np.zeros((H, W, 2), np.float32)
    cover = np.zeros((H, W), np.float32)
    for where, cx, cy, length, turn in LAYOUT:
        d = next((ROOT / "sessions").glob(where))
        alpha, alb, n = load(d / "alpha.png"), load(d / "albedo.png"), load(d / "normal_gl.png") * 2 - 1
        h, w = alpha.shape
        k = length / max(h, w)
        small = (max(1, round(w * k)), max(1, round(h * k)))
        sh = lambda a: cv2.resize(a, small, interpolation=cv2.INTER_AREA)
        alpha, alb, n = sh(alpha), sh(alb * alpha[..., None]), sh(n * alpha[..., None])
        s = n[..., :2] / np.maximum(n[..., 2:], 0.05 * np.maximum(alpha, 1e-3)[..., None])
        M = cv2.getRotationMatrix2D((small[0] / 2, small[1] / 2), -turn, 1)
        M[:, 2] += [cx - small[0] / 2, cy - small[1] / 2]
        go = lambda a: cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR)
        alpha, alb, s = go(alpha), go(alb), go(s)
        t = math.radians(turn)                             # slopes turn with the picture (y is up)
        s = np.dstack([s[..., 0] * math.cos(t) + s[..., 1] * math.sin(t),
                       -s[..., 0] * math.sin(t) + s[..., 1] * math.cos(t)])
        a = alpha[..., None]
        colour, slope = colour * (1 - a) + alb, slope * (1 - a) + s * a
        cover = np.maximum(cover, alpha)
    return colour, slope, cover


def frame(i, colour, slope, cover):
    t = 2 * math.pi * i / FRAMES
    lx, ly, lz = W / 2 + 560 * math.cos(t), H / 2 + 232 * math.sin(t), 135.0
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    dx, dy = lx - x, -(ly - y)
    r2 = dx * dx + dy * dy + lz * lz
    r = np.sqrt(r2)
    nl = (dx * slope[..., 0] + dy * slope[..., 1] + lz) / (r * np.sqrt(1 + (slope ** 2).sum(-1)))
    fall = (600.0 ** 2) / (r2 + 560 ** 2)
    light = 0.12 + 2.9 * np.clip(nl, 0, None) * fall
    # soft shadow, thrown away from the light
    far = np.hypot(lx - W / 2, ly - H / 2)
    off = np.float32([[1, 0, -9 * (lx - W / 2) / far], [0, 1, -9 * (ly - H / 2) / far]])
    shade = cv2.GaussianBlur(cv2.warpAffine(cover, off, (W, H)), (0, 0), 6)
    lit = colour * light[..., None] * (1 - 0.6 * shade * (1 - cover))[..., None]
    img = 1 - np.exp(-1.25 * lit)                          # soft highlights, like film
    img = np.where(img <= 0.0031308, img * 12.92, 1.055 * img ** (1 / 2.4) - 0.055)
    img = (img * 255 + 0.5).astype(np.uint8).copy()
    # the logo's diamond is the light
    q = 16
    p = lambda s: np.int32([[(lx + a * s) * q, (ly + b * s) * q] for a, b in ((0, -1), (1, 0), (0, 1), (-1, 0))])
    glow = np.zeros((H, W), np.uint8)
    cv2.fillPoly(glow, [p(26)], 255, cv2.LINE_AA, 4)
    glow = cv2.GaussianBlur(glow, (0, 0), 16)[..., None] / 255 * 0.55
    img = (img + (255 - img) * glow * [1, 0.66, 0.26]).clip(0, 255).astype(np.uint8).copy()
    cv2.fillPoly(img, [p(19)], (255, 250, 240), cv2.LINE_AA, 4)
    cv2.fillPoly(img, [p(14)], (245, 163, 59), cv2.LINE_AA, 4)
    return Image.fromarray(img)


if __name__ == "__main__":
    parts = compose()
    with ThreadPoolExecutor(6) as pool:
        frames = list(pool.map(lambda i: frame(i, *parts), [6, 18, 40] if "--draft" in sys.argv else range(FRAMES)))
    if "--draft" in sys.argv:
        out = Image.new("RGB", (W, H * 3))
        for i, f in enumerate(frames):
            out.paste(f, (0, H * i))
        out.save(sys.argv[-1])
    else:
        frames[38].save(ASSETS / "hero-still.webp", quality=86, method=6)
        frames[0].save(ASSETS / "hero.webp", save_all=True, append_images=frames[1:], duration=75,
                       loop=0, quality=72, method=4, minimize_size=False, kmin=0, kmax=1)
