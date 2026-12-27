"""Per-pixel photometric stereo.

For a matte surface under lamps that share one elevation ``el``::

    I_k = c + a cos(az_k) + b sin(az_k),   (a, b) = c / tan(el) * slope

so three numbers explain the scans and surface slope is ``tan(el) * (a, b) / c``.
The elevation only scales relief.  It *cannot* be recovered from the scans
themselves (every elevation reproduces them equally well), so it is an explicit,
documented assumption rather than something this code pretends to fit.
"""
from __future__ import annotations

from itertools import combinations

import numpy as np

MAX_SLOPE = 6.0          # about 80 degrees
# With more than four scans: when to doubt a pixel, how well good scans agree, and
# how much better the rest must agree before a scan is given up.
START, RAMP, SIGMA, PRICE = 0.05, 0.08, 0.025, 9.0


def design(azimuths_deg):
    az = np.radians(np.asarray(azimuths_deg, np.float64))
    return np.stack([np.ones_like(az), np.cos(az), np.sin(az)], 1)


def solve(stack, azimuths_deg, noise=0.01, repair=True):
    """Solve a (n, h, w) luminance stack.

    Returns dict with ``c`` (light-independent brightness), ``a``/``b`` (tilt
    terms divided by ``c``, x right / y up), ``misfit`` (relative residual) and
    ``weights`` (n, h, w) saying how much each scan was trusted.
    """
    n = stack.shape[0]
    A = design(azimuths_deg)
    P = np.linalg.pinv(A)
    x = np.tensordot(P.astype(np.float32), stack, 1)
    floor = 2e-3
    weights = None
    res = stack - np.tensordot(A.astype(np.float32), x, 1)
    c = np.maximum(x[0], floor)
    misfit = np.sqrt((res ** 2).sum(0) / max(1, n - 3)) / c
    if repair and n == 4:
        # One spare equation: it says *how much* the scans disagree, not which is
        # wrong.  Glare can only brighten and shadow can only darken, so test the
        # brightest and the darkest scan and accept whichever sign fits.
        null = np.linalg.svd(A)[0][:, 3]
        r = np.tensordot(null.astype(np.float32), stack, 1) / c
        t = np.clip((np.abs(r) - 5 * noise - 0.10) / 0.20, 0, 1)
        t = t * t * (3 - 2 * t)
        if t.any():
            order = np.argsort(stack, axis=0)
            hi, lo = order[-1], order[0]
            sgn = np.sign(null).astype(np.float32)
            glare = (sgn[hi] * r) > 0
            shade = (sgn[lo] * -r) > 0
            srt = np.sort(stack, axis=0)
            gap_hi, gap_lo = srt[3] - srt[2], srt[1] - srt[0]
            pick_hi = glare & (~shade | (gap_hi >= gap_lo))
            pick_lo = shade & ~pick_hi
            weights = np.ones_like(stack)
            for k in range(n):
                keep = [j for j in range(n) if j != k]
                if np.linalg.cond(A[keep]) > 6:              # the rest repeat an angle
                    continue
                Pk = np.linalg.inv(A[keep]).astype(np.float32)
                sel = ((pick_hi & (hi == k)) | (pick_lo & (lo == k))) & (t > 0)
                if not sel.any():
                    continue
                xk = Pk @ stack[keep][:, sel]
                ok = (xk[0] > floor) & (np.hypot(xk[1], xk[2]) < 0.95 * np.maximum(xk[0], floor))
                w = np.where(ok, t[sel], 0)
                x[:, sel] = x[:, sel] * (1 - w) + xk * w
                weights[k][sel] = 1 - w
            c = np.maximum(x[0], floor)
    elif repair and n > 4:
        weights = _drop_outliers(stack, A, x, res / c, floor)
        if weights is not None:
            c = np.maximum(x[0], floor)
    return dict(c=c, a=x[1] / c, b=x[2] / c, misfit=misfit, weights=weights)


def _suspects(az):
    """Sets of scans worth leaving out: any one or two, or three lit from about the same side."""
    n = len(az)
    order = list(np.argsort(np.mod(az, 360)))
    runs = {tuple(sorted(order[(i + j) % n] for j in range(3))) for i in range(n)}
    return [s for m in (1, 2) for s in combinations(range(n), m)] + sorted(runs)


def _drop_outliers(stack, A, x, rel, floor):
    """Leave out the scans that glare or shadow spoiled.  Changes ``x`` in place.

    With several spare equations the spoiled scans can be named: each likely set
    is left out in turn, and the set wins whose remaining scans agree best, at a
    fixed price per scan given up.  ``rel`` is what the fit to all scans left over;
    what each smaller fit would leave follows from it without solving again.
    """
    t = np.clip((np.abs(rel).max(0) - START) / RAMP, 0, 1)
    t = t * t * (3 - 2 * t)
    sel = t > 0
    if not sel.any():
        return None
    n = len(stack)
    r, y = rel[:, sel] / SIGMA, stack[:, sel]
    hat = A @ np.linalg.pinv(A)
    total = (r ** 2).sum(0)
    best, won = total.copy(), np.full(total.shape, -1, np.int16)
    sets = [list(s) for s in _suspects(np.degrees(np.arctan2(A[:, 2], A[:, 1])))]
    for i, drop in enumerate(sets):
        inv = np.linalg.inv(np.eye(len(drop)) - hat[np.ix_(drop, drop)]).astype(np.float32)
        gap = inv @ r[drop]                                # how far they miss the fit to the rest
        cost = total - (gap * r[drop]).sum(0) + PRICE * len(drop)
        ok = (cost < best) & (np.abs(gap).min(0) > 2)
        best[ok], won[ok] = cost[ok], i
    xs, out = x[:, sel], np.zeros(y.shape, bool)
    for i in np.unique(won[won >= 0]):
        at = np.flatnonzero(won == i)
        keep = [k for k in range(n) if k not in sets[i]]
        xk = np.linalg.pinv(A[keep]).astype(np.float32) @ y[np.ix_(keep, at)]
        ok = (xk[0] > floor) & (np.hypot(xk[1], xk[2]) < 0.95 * np.maximum(xk[0], floor))
        xs[:, at[ok]] = xk[:, ok]
        out[np.ix_(sets[i], at[ok])] = True
    w = np.where(out.any(0), t[sel], 0)
    x[:, sel] = x[:, sel] * (1 - w) + xs * w
    weights = np.ones_like(stack)
    weights[:, sel] = 1 - w * out
    return weights


def slopes_to_normal(p, q):
    """p, q are surface tilt components (x right, y up) -> unit normal (h, w, 3)."""
    nz = 1.0 / np.sqrt(1 + p * p + q * q)
    return np.dstack([p * nz, q * nz, nz]).astype(np.float32)


def limit_slopes(p, q, limit=MAX_SLOPE):
    m = np.hypot(p, q)
    f = np.where(m > limit, limit / np.maximum(m, 1e-6), 1).astype(np.float32)
    return p * f, q * f
