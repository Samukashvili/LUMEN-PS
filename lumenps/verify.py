"""Truth-free accuracy checks, run on every result.

With lamps in opposing pairs, the shading of a matte surface cancels inside each
pair: ``I0 + I2`` and ``I1 + I3`` must show the *same* picture, whatever the
relief.  Any shift between those two pictures is therefore registration error,
measured without knowing the true surface.  For turns that are not exact quarters
the same holds once each scan is weighted by the one combination of the four that
a matte surface always brings to zero.  Eight scans hold two such sets of four, and
the two sets are compared with each other as well.
"""
from __future__ import annotations

import cv2
import numpy as np

from .solve import design


def cell_shift(a, b, mask, cell=64, min_texture=1e-3):
    """Lucas-Kanade shift of b relative to a in each cell.

    Returns (n, 5): y, x, dy, dx and how alike the two are there (correlation, -1..1).
    A shift only means something where both show the same thing."""
    a = np.log(np.maximum(a, 4e-3)).astype(np.float32)
    b = np.log(np.maximum(b, 4e-3)).astype(np.float32)
    hp = lambda v: cv2.GaussianBlur(v, (0, 0), 0.8) - cv2.GaussianBlur(v, (0, 0), 8)
    a, b = hp(a), hp(b)
    m = cv2.erode(mask.astype(np.uint8), np.ones((17, 17), np.uint8)).astype(np.float32)
    ref = 0.5 * (a + b)
    gx = cv2.Sobel(ref, cv2.CV_32F, 1, 0, scale=1 / 8)
    gy = cv2.Sobel(ref, cv2.CV_32F, 0, 1, scale=1 / 8)
    d = b - a
    h, w = a.shape
    gh, gw = h // cell, w // cell
    if gh == 0 or gw == 0:
        return np.zeros((0, 5))
    s = lambda v: (v * m)[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).sum((1, 3))
    n = s(np.ones_like(a))
    xx, yy, xy = s(gx * gx), s(gy * gy), s(gx * gy)
    bx, by = s(gx * d), s(gy * d)
    det = xx * yy - xy * xy
    tr = xx + yy
    lam = tr / 2 - np.sqrt(np.maximum(tr * tr / 4 - det, 0))
    err = s(d * d) / np.maximum(n, 1)
    ok = (n > 0.6 * cell * cell) & (lam / np.maximum(n, 1) > np.maximum(min_texture ** 2, 0.02 * err))
    iy, ix = np.nonzero(ok)
    dt = np.maximum(det[ok], 1e-12)
    dx = -(yy[ok] * bx[ok] - xy[ok] * by[ok]) / dt
    dy = -(xx[ok] * by[ok] - xy[ok] * bx[ok]) / dt
    alike = (s(a * b) / np.sqrt(np.maximum(s(a * a) * s(b * b), 1e-20)))[ok]
    return np.stack([(iy + 0.5) * cell, (ix + 0.5) * cell, dy, dx, alike], 1)


def _unshaded_pair(stack, azimuths_deg):
    """Two pictures from separate scans in which a matte surface shows no shading.

    The scans come sorted by light direction and are dealt alternately to the two."""
    free = np.linalg.svd(design(azimuths_deg))[0][:, 3:]
    null = free @ (free.T @ np.resize([1.0, -1.0], len(stack)))
    plus, minus = np.maximum(null, 0), np.maximum(-null, 0)   # both add up to the same
    view = lambda w: np.tensordot((w / w.sum()).astype(np.float32), stack, 1)
    return view(plus), view(minus)


def alignment_check(stack, azimuths_deg, mask, cell=64):
    """Median and 95th percentile shift (px) between two views without shading."""
    order = np.argsort(np.mod(azimuths_deg, 360))
    sets = [order] + ([order[::2], order[1::2]] if len(order) == 8 else [])
    s = np.concatenate([cell_shift(*_unshaded_pair(stack[o], np.asarray(azimuths_deg)[o]), mask, cell)
                        for o in sets])
    if len(s) < 4:
        return dict(median_px=None, p95_px=None, cells=len(s), alike=None)
    mag = np.hypot(s[:, 2], s[:, 3])
    return dict(median_px=float(np.median(mag)), p95_px=float(np.percentile(mag, 95)),
                cells=int(len(s)), alike=float(np.median(s[:, 4])))


def integrability(p, q, mask):
    """Share of slope energy a real surface cannot produce (0 = perfectly consistent)."""
    m = cv2.erode(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if m.sum() < 100:
        return None
    b = lambda v: cv2.GaussianBlur(v, (0, 0), 1.5)
    p, q = b(p), b(q)
    sx = lambda v: cv2.Sobel(v, cv2.CV_32F, 1, 0, scale=1 / 8)
    sy = lambda v: cv2.Sobel(v, cv2.CV_32F, 0, 1, scale=1 / 8)
    # z_x = -p, z_row = q  ->  curl = d(-p)/drow - dq/dx
    curl = (-sy(p) - sx(q))[m]
    div = (-sx(p) + sy(q))[m]
    c, d = np.minimum(np.abs(curl), 1), np.minimum(np.abs(div), 1)
    return float((c ** 2).sum() / max((c ** 2).sum() + (d ** 2).sum(), 1e-12))
