"""Where the scanner's light comes from, measured from the scans themselves.

Scanners differ: the lamp can ride on either side of the sensor, and a driver may
hand the picture over turned.  Two independent observations settle it once the
scans are aligned:

* **The surface gives the axis.**  Slopes belong to one height field only if the
  light is taken from the right direction.  Turn that direction and the slopes
  start to swirl, which no surface can do.  The direction with the least swirl is
  exact to a fraction of a degree, but it cannot tell a bump lit from one side
  from a dent lit from the other.
* **The lid gives the side.**  Next to the subject, the lid is darker whenever the
  subject stands between it and the lamp.  Each spot is compared only with itself
  in the other scans, so an uneven outline or a curled edge cannot tip the result.

Angles are azimuths in the scan image, counter-clockwise from the right.
"""
from __future__ import annotations

import cv2
import numpy as np

SIDES = {"right": 0.0, "top": 90.0, "left": 180.0, "bottom": 270.0}
TOWARDS = {"right": (1, 0), "top": (0, -1), "left": (-1, 0), "bottom": (0, 1)}   # x right, y down
MAX_SKEW = 12.0


def _blocks(m, size):
    """Block number of every pixel in ``m``."""
    yy, xx = np.nonzero(m)
    size = max(1, int(size))
    return np.unique((yy // size) * 100003 + xx // size, return_inverse=True)[1]


def lid_votes(lid, inside, seen, thetas, mm):
    """One vector per stretch of outline, pointing to where the light comes from.

    ``lid``    (n, h, w) log brightness against the empty lid, scans aligned
    ``inside`` (n, h, w) how far each scan calls the pixel subject, 0..1
    ``seen``   (h, w) pixels that lie within every scan
    ``mm``     pixels per millimetre
    """
    # A dark shadow can pass for subject in the scans it falls in, so most must agree.
    solid = np.sort(inside, 0)[len(inside) // 4] > 0.5
    d = cv2.distanceTransform((~solid).astype(np.uint8), cv2.DIST_L2, 5)
    dy, dx = np.gradient(cv2.GaussianBlur(d, (0, 0), 0.5 * mm))
    steep = np.hypot(dx, dy)
    away = seen & (d > 2.0 * mm) & (d < 3.5 * mm)
    base = np.array([np.median(v[away]) if away.sum() > 200 else 0.0 for v in lid], np.float32)
    rim = seen & (d > 0.15 * mm) & (d < 0.6 * mm) & (steep > 0.7)
    if rim.sum() < 50:
        return np.zeros(0, complex)
    v = np.clip(lid[:, rim] - base[:, None], -0.5, 0.1)
    az = np.radians(-np.asarray(thetas, float))            # as if the light came from the right
    A = np.stack([np.ones_like(az), np.cos(az), np.sin(az)], 1)
    x = np.linalg.pinv(A) @ v
    out = (dx - 1j * dy)[rim] / steep[rim]                 # outward, y up
    vote = np.conj((x[1] + 1j * x[2]) * np.conj(out))      # brighter when lit from outside
    b = _blocks(rim, 2.5 * mm)
    n = np.bincount(b)
    mean = (np.bincount(b, vote.real) + 1j * np.bincount(b, vote.imag)) / n
    return mean[n > 0.3 * np.median(n)]


def surface_votes(stack, inside, thetas):
    """One vector per patch of surface.  Its angle is twice that of the light's axis."""
    az = np.radians(-np.asarray(thetas, float))
    A = np.stack([np.ones_like(az), np.cos(az), np.sin(az)], 1)
    x = np.tensordot(np.linalg.pinv(A).astype(np.float32), stack, 1)
    c = np.maximum(x[0], 4e-3)
    v = cv2.erode(inside.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(np.float32)
    den = np.maximum(cv2.GaussianBlur(v, (0, 0), 2.0), 1e-3)
    p, q = (cv2.GaussianBlur(np.clip(t / c, -1, 1) * v, (0, 0), 2.0) / den for t in x[1:])
    sx = lambda a: cv2.Sobel(a, cv2.CV_32F, 1, 0, scale=1 / 8)
    sy = lambda a: cv2.Sobel(a, cv2.CV_32F, 0, 1, scale=1 / 8)
    m = cv2.erode(v.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    if m.sum() < 1000:
        return np.zeros(0, complex), np.zeros(0)
    swirl, spread = (-sy(p) - sx(q))[m], (-sx(p) + sy(q))[m]
    e = swirl ** 2 + spread ** 2
    w = 1 / (1 + e / (16 * np.median(e) + 1e-12))          # creases and glare must not decide
    b = _blocks(m, 40)
    s = lambda t: np.bincount(b, w * t)
    return s(spread ** 2 - swirl ** 2) - 2j * s(spread * swirl), s(e)


def _certainty(v):
    """How many standard errors separate the average from zero, by mean and by median."""
    if len(v) < 6:
        return 0.0
    root, mid = np.sqrt(len(v)), np.median(v)
    t = v.mean() / (v.std() / root + 1e-12)
    r = mid / (1.86 * np.median(np.abs(v - mid)) / root + 1e-12)
    return float(np.sign(t) * min(abs(t), abs(r))) if t * r > 0 else 0.0


def find_axis(votes, energy):
    """(axis in degrees 0..180, how clear it is 0..1, its error bar in degrees)."""
    if len(votes) < 6 or energy.sum() <= 0:
        return 90.0, 0.0, 90.0
    total = votes.sum()
    clear = float(abs(total) / energy.sum())
    off = (votes * np.exp(-1j * np.angle(total))).imag      # sideways scatter of the patches
    err = float(np.degrees(np.sqrt((off ** 2).sum()) / max(abs(total), 1e-12)) / 2)
    return float(np.degrees(np.angle(total)) / 2 % 180), clear, err


def decide(lid, axis, *, wanted="auto", usual=None):
    """Combine both observations.

    ``lid`` are the votes of all subjects, ``axis`` the result of :func:`find_axis`.
    Returns side, detected side, confidence 0..1, mode and skew in degrees.
    """
    angle, clear, err = axis
    sure = clear > 0.3 and err < 5
    gap = abs((angle - 90 + 90) % 180 - 90)                 # 0 when the light runs along the image
    upright = not (sure and gap > 45)
    pair = ("top", "bottom") if upright else ("right", "left")
    t = _certainty((lid * np.exp(-1j * np.radians(SIDES[pair[0]]))).real) if len(lid) else 0.0
    confidence = float(np.clip((abs(t) - 1.5) / 3.5, 0, 1))
    detected = pair[0] if t > 0 else pair[1]
    mode = "auto"
    if wanted != "auto":
        side, mode = wanted, "manual"
    elif confidence >= 0.3:
        side = detected
    elif usual in pair:
        side, mode = usual, "usual"
    else:
        side, mode = pair[1], "assumed"
    skew = (angle - SIDES[side] + 90) % 180 - 90
    if not sure or err > 1.5 or abs(skew) > MAX_SKEW:
        skew = 0.0
    return dict(side=side, detected=detected if confidence >= 0.3 else None,
                confidence=round(confidence, 2), mode=mode, skew=round(float(skew), 2),
                axis_clear=round(clear, 2), crossed=bool(sure and side not in pair))
