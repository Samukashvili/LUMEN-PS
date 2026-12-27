"""Synthetic scanner: renders flatbed scans of a known surface.

Used by the accuracy tests.  It works
directly from surface gradients in *scan* coordinates and deliberately shares
no angle or axis conventions with the solver, so that a sign or rotation error
in the solver cannot cancel out.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

__all__ = ["Scene", "ScanSet", "leaf_scene", "texture_scene", "render_scans"]


@dataclass
class Scene:
    height: np.ndarray      # (H, W) px units, positive towards the viewer
    albedo: np.ndarray      # (H, W, 3) linear 0..1
    mask: np.ndarray        # (H, W) bool

    @property
    def normal(self):
        """Unit normals, x right, y up, z towards the viewer (OpenGL)."""
        gy, gx = np.gradient(self.height.astype(np.float64))
        n = np.dstack([-gx, gy, np.ones_like(gx)])
        return (n / np.linalg.norm(n, axis=2, keepdims=True)).astype(np.float32)


@dataclass
class ScanSet:
    scans: list             # uint8 sRGB (h, w, 3)
    scene: Scene
    maps: list              # per scan (H, W, 2): scene pixel -> scan pixel


def _noise(shape, sigma, rng):
    n = cv2.GaussianBlur(rng.standard_normal(shape).astype(np.float32), (0, 0), sigma)
    return n / (n.std() + 1e-9)


def leaf_scene(size=(900, 640), seed=0, relief=1.0):
    """A dark, veined, leaf-like subject with printed-style albedo variation."""
    H, W = size
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:H, :W].astype(np.float32)
    u, v = (x - W / 2) / (W * 0.40), (y - H / 2) / (H * 0.44)
    r = np.hypot(u * (1 + 0.25 * v), v) + 0.03 * np.sin(9 * np.arctan2(v, u))
    mask = r < 1
    h = 5.0 * np.exp(-(((x - W / 2) - 0.03 * (y - H / 2)) / 5.0) ** 2)     # midrib
    for s in (-1, 1):
        phase = (y + s * 0.8 * (x - W / 2)) % 95 - 47
        side = np.clip(s * (x - W / 2) / 12, 0, 1)
        h += side * 2.2 * np.exp(-(phase / 3.2) ** 2)
    h += 5.0 * _noise((H, W), 34, rng) + 0.55 * _noise((H, W), 4.0, rng)
    base = np.array([0.055, 0.10, 0.035], np.float32)
    tone = np.exp(0.18 * _noise((H, W), 12, rng) + 0.10 * _noise((H, W), 2.0, rng))
    alb = base * tone[..., None]
    alb *= (1 + 0.8 * np.exp(-((x - W / 2 - 0.03 * (y - H / 2)) / 4.0) ** 2))[..., None]
    return Scene((h * relief).astype(np.float32), np.clip(alb, 0.004, 0.9).astype(np.float32), mask)


def texture_scene(size=(720, 900), seed=1, relief=1.0):
    """A bright rectangular embossed card with strong printed colour."""
    H, W = size
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:H, :W].astype(np.float32)
    mask = (np.abs(x - W / 2) < W * 0.43) & (np.abs(y - H / 2) < H * 0.42)
    h = 1.6 * np.sin(x / 9 + 0.7 * _noise((H, W), 25, rng)) * np.cos(y / 11)
    h += 1.5 * _noise((H, W), 18, rng)
    prints = np.stack([_noise((H, W), 9, rng) for _ in range(3)], -1)
    alb = 0.42 + 0.22 * np.tanh(2.5 * prints)
    return Scene((h * relief).astype(np.float32), np.clip(alb, 0.03, 0.85).astype(np.float32), mask)


def render_scans(scene: Scene, *, turns=(0, 90, 180, 270), jitter_deg=2.0, shift_px=25,
                 bend_px=2.5, elevation_deg=45.0, lamp="bottom", noise=0.004,
                 gain_spread=0.02, gloss=0.0, shadow=True, margin=70, drift=0.02,
                 seed=0) -> ScanSet:
    """Render one scan per entry of ``turns``.

    ``turns`` is how far the *subject* is turned clockwise on the bed.  ``lamp``
    names the image edge the light comes from in every scan, or gives its azimuth
    in degrees, counter-clockwise from the right.
    """
    rng = np.random.default_rng(seed)
    H, W = scene.height.shape
    side = int(np.ceil(np.hypot(H, W))) + 2 * margin
    lx, ly = {"bottom": (0, 1), "top": (0, -1), "left": (-1, 0), "right": (1, 0)}[lamp] \
        if isinstance(lamp, str) else (np.cos(np.radians(lamp)), -np.sin(np.radians(lamp)))
    ce, se = np.cos(np.radians(elevation_deg)), np.sin(np.radians(elevation_deg))
    fx = lambda im, mx, my, bv=0: cv2.remap(im, mx, my, cv2.INTER_CUBIC,
                                            borderMode=cv2.BORDER_CONSTANT, borderValue=bv)
    scans, maps = [], []
    for i, turn in enumerate(turns):
        ang = np.radians(turn + (0 if i == 0 else rng.uniform(-jitter_deg, jitter_deg)))
        sh = np.zeros(2) if i == 0 else rng.uniform(-shift_px, shift_px, 2)
        ca, sa = abs(np.cos(np.radians(turn))), abs(np.sin(np.radians(turn)))
        near = turn if turn % 90 == 0 else None
        h, w = ((H, W) if near % 180 == 0 else (W, H)) if near is not None else \
            (int(H * ca + W * sa), int(H * sa + W * ca))
        h, w = h + 2 * margin, w + 2 * margin
        c_scan = np.array([(w - 1) / 2, (h - 1) / 2]) + sh
        c_scene = np.array([(W - 1) / 2, (H - 1) / 2])
        R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])  # scene->scan
        qy, qx = np.mgrid[:h, :w].astype(np.float32)
        px = R[0, 0] * (qx - c_scan[0]) + R[1, 0] * (qy - c_scan[1]) + c_scene[0]
        py = R[0, 1] * (qx - c_scan[0]) + R[1, 1] * (qy - c_scan[1]) + c_scene[1]
        d = np.zeros((H, W, 2), np.float32)
        if i and bend_px:
            for a in range(2):
                d[..., a] = bend_px * 0.5 * _noise((H, W), min(H, W) / 6, rng)
        # scan q shows scene point p with  p + d(p) = R^T(q - c) + c ; fixed point
        px, py = px.astype(np.float32), py.astype(np.float32)
        sx, sy = px.copy(), py.copy()
        for _ in range(6):
            sx = px - cv2.remap(d[..., 0], sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            sy = py - cv2.remap(d[..., 1], sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        z = cv2.remap(scene.height, sx, sy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        zy, zx = np.gradient(z)
        ndotl = (-(zx * lx + zy * ly) * ce + se) / np.sqrt(1 + zx ** 2 + zy ** 2)
        shade = np.clip(ndotl, 0, None) / se
        alb = np.dstack([fx(scene.albedo[..., c], sx, sy) for c in range(3)])
        lin = np.clip(alb, 0, None) * shade[..., None]
        if gloss:
            hz = np.array([lx * ce, ly * ce, se + 1.0])
            hz /= np.linalg.norm(hz)
            nh = (-(zx * hz[0] + zy * hz[1]) + hz[2]) / np.sqrt(1 + zx ** 2 + zy ** 2)
            lin = lin + gloss * np.clip(nh, 0, 1)[..., None] ** 60
        a = np.clip(fx(scene.mask.astype(np.float32), sx, sy), 0, 1)[..., None]
        bg = np.full((h, w, 3), 0.93, np.float32)
        if shadow:
            m = a[..., 0]
            M = np.float32([[1, 0, -lx * 26], [0, 1, -ly * 26]])
            s = cv2.GaussianBlur(cv2.warpAffine(m, M, (w, h)), (0, 0), 9)
            bg *= (1 - 0.35 * s)[..., None]
        lin = lin * a + bg * (1 - a)
        g = 1 + (0 if i == 0 else rng.uniform(-gain_spread, gain_spread))
        field = g * (1 + drift * np.sin(qx / w * 3 + i) * np.cos(qy / h * 2))
        lin = lin * field[..., None]
        lin = lin + rng.normal(0, 1, lin.shape) * noise * np.sqrt(np.maximum(lin, 0.002))
        lin = np.clip(lin, 0, 1)
        s = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)
        scans.append((np.clip(s, 0, 1) * 255 + 0.5).astype(np.uint8))
        yy, xx = np.mgrid[:H, :W].astype(np.float32)
        ex, ey = xx + d[..., 0] - c_scene[0], yy + d[..., 1] - c_scene[1]
        maps.append(np.dstack([R[0, 0] * ex + R[0, 1] * ey + c_scan[0],
                               R[1, 0] * ex + R[1, 1] * ey + c_scan[1]]))
    return ScanSet(scans, scene, maps)
