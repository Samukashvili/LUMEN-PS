"""Slope field -> height, by weighted least squares with natural boundaries."""
from __future__ import annotations

import cv2
import numpy as np
from scipy import fft as sfft

__all__ = ["integrate", "gradient"]


def gradient(z):
    """Forward differences (dz/dx, dz/drow); last column / row are zero."""
    gx = np.zeros_like(z)
    gy = np.zeros_like(z)
    gx[:, :-1] = z[:, 1:] - z[:, :-1]
    gy[:-1] = z[1:] - z[:-1]
    return gx, gy


def _div(gx, gy):
    d = np.zeros_like(gx)
    d[:, :-1] += gx[:, :-1]
    d[:, 1:] -= gx[:, :-1]
    d[:-1] += gy[:-1]
    d[1:] -= gy[:-1]
    return d


def _dct_solver(shape):
    h, w = shape
    ly = 2 - 2 * np.cos(np.pi * np.arange(h, dtype=np.float32) / h)
    lx = 2 - 2 * np.cos(np.pi * np.arange(w, dtype=np.float32) / w)
    k = ly[:, None] + lx[None]
    k[0, 0] = 1

    def solve(r):
        f = sfft.dctn(r, type=2, norm="ortho", workers=-1, overwrite_x=False)
        f /= k
        f[0, 0] = 0
        return sfft.idctn(f, type=2, norm="ortho", workers=-1, overwrite_x=True)
    return solve


def integrate(p, q, mask, *, tol=3e-4, max_iter=40, warm=True, check=None):
    """Height (pixels, positive towards the viewer) from tilt components.

    ``p, q`` are the normal's x (right) and y (up) over z, so
    ``dz/dx = -p`` and ``dz/drow = +q``.  Pixels outside ``mask`` are ignored,
    which is what keeps outlines from bending the interior.
    """
    h, w = p.shape
    m = mask.astype(np.float32)
    z0 = None
    if warm and min(h, w) > 256:
        s = (max(8, w // 2), max(8, h // 2))
        small = lambda a: cv2.resize(a, s, interpolation=cv2.INTER_AREA)
        ms = small(m)
        safe = np.maximum(ms, 1e-3)
        zs = integrate(small(p * m) / safe, small(q * m) / safe, ms > 0.5, tol=tol,
                       max_iter=max_iter, check=check)
        z0 = cv2.resize(zs, (w, h), interpolation=cv2.INTER_CUBIC) * (w / s[0])
    # Room for a size the transform handles quickly; the extra strip is outside the mask.
    big = tuple(sfft.next_fast_len(v, real=True) for v in (h, w))
    grow = lambda a: np.pad(a, ((0, big[0] - h), (0, big[1] - w)))
    p, q, m, (h0, w0), (h, w) = grow(p), grow(q), grow(m), (h, w), big
    if z0 is not None:
        z0 = np.pad(z0, ((0, h - h0), (0, w - w0)), mode="edge")
    # slopes live between pixels: average neighbours, weight by both being inside
    gx = np.zeros((h, w), np.float32)
    gy = np.zeros((h, w), np.float32)
    wx = np.zeros((h, w), np.float32)
    wy = np.zeros((h, w), np.float32)
    gx[:, :-1] = -0.5 * (p[:, 1:] + p[:, :-1])
    gy[:-1] = 0.5 * (q[1:] + q[:-1])
    eps = 1e-3
    wx[:, :-1] = np.maximum(m[:, 1:] * m[:, :-1], eps)
    wy[:-1] = np.maximum(m[1:] * m[:-1], eps)
    gx *= wx > 0.5
    gy *= wy > 0.5
    b = -_div(wx * gx, wy * gy)

    def A(z):
        zx, zy = gradient(z)
        return -_div(wx * zx, wy * zy)

    M = _dct_solver((h, w))
    z = np.zeros((h, w), np.float32) if z0 is None else z0.astype(np.float32)
    r = b - A(z)
    b_n = float(np.sqrt((b.astype(np.float64) ** 2).sum())) + 1e-20
    y = M(r)
    d = y.copy()
    ry = float((r.astype(np.float64) * y).sum())
    for _ in range(max_iter):
        if check:
            check()
        q_ = A(d)
        a = ry / max(float((d.astype(np.float64) * q_).sum()), 1e-30)
        z += np.float32(a) * d
        r -= np.float32(a) * q_
        if float(np.sqrt((r.astype(np.float64) ** 2).sum())) < tol * b_n:
            break
        y = M(r)
        ry2 = float((r.astype(np.float64) * y).sum())
        d = y + np.float32(ry2 / max(ry, 1e-30)) * d
        ry = ry2
    z = z[:h0, :w0].copy()
    inside = mask > 0
    if inside.any():
        z -= np.median(z[inside][::max(1, inside.sum() // 200000)])
    return z


def best_plane(z, mask):
    """Slope (per column, per row) of the least-squares plane through ``z`` inside ``mask``."""
    ys, xs = np.nonzero(mask)
    step = max(1, len(xs) // 400000)
    x, y = xs[::step].astype(np.float64), ys[::step].astype(np.float64)
    A = np.stack([np.ones_like(x), x - x.mean(), y - y.mean()], 1)
    c = np.linalg.lstsq(A, z[ys[::step], xs[::step]].astype(np.float64), rcond=None)[0]
    return float(c[1]), float(c[2])


def slopes_from_height(z, mask):
    """Tilt components at pixel centres from a height map (inverse of integrate)."""
    gx, gy = gradient(z)
    m = mask.astype(np.float32)
    wx = np.zeros_like(z)
    wy = np.zeros_like(z)
    wx[:, :-1] = m[:, 1:] * m[:, :-1]
    wy[:-1] = m[1:] * m[:-1]
    nx = wx.copy()
    nx[:, 1:] += wx[:, :-1]
    ny = wy.copy()
    ny[1:] += wy[:-1]
    sx = wx * gx
    sx[:, 1:] += wx[:, :-1] * gx[:, :-1]
    sy = wy * gy
    sy[1:] += wy[:-1] * gy[:-1]
    return -sx / np.maximum(nx, 1), sy / np.maximum(ny, 1)
