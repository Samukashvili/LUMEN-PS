"""Joint photometric registration of the rotated scans.

Why not optical flow
--------------------
Aligning photometric-stereo images pairwise is ill-posed in principle: the
brightness differences between the scans *are* the measurement, so anything that
warps one scan until it "looks like" another also erases part of the relief.

This module instead registers all scans at once against the image-formation
model.  For a matte point with albedo ``rho`` seen under light ``k``::

    I_k / C  =  1  +  m . b_k  +  noise         b_k = (cos az_k, sin az_k)

where ``C`` is the light-independent mean and ``m`` the (unknown) surface tilt.
Treating ``m`` as a zero-mean random variable gives the scan vector
``e = (I_0/C, ..., I_{n-1}/C)`` a known covariance::

    S = s_noise^2 I  +  s_tilt^2 B B^T  +  inf * 11^T

Its inverse ``W`` is the right metric for alignment.  With four lights a quarter
turn apart it reduces to something intuitive: the alternating combination
``I0 - I1 + I2 - I3`` cancels *every* Lambertian surface exactly and is
therefore penalised at full (noise-limited) strength, while the opposing-light
differences ``I0 - I2`` and ``I1 - I3``, which contain real shading, are only
penalised as strongly as the expected amount of relief justifies.

Minimising ``sum e^T W e`` over the warps (Gauss-Newton, coarse to fine; first a
rigid motion per scan, then a smooth elastic field) gives sub-pixel alignment
that the lighting cannot bias.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import fft as sfft

from .parallel import each

__all__ = [
    "Warp",
    "RegistrationResult",
    "photometric_metric",
    "place_by_detail",
    "recognise",
    "rigid_search",
    "register",
    "sample_map",
]


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #
@dataclass
class Warp:
    """Map from reference pixels to one scan's pixels (full-resolution units).

    ``q = A @ (p + d(p))`` with ``A`` a 2x3 affine (rotation, translation and the
    known dpi ratio) and ``d`` a coarse displacement grid, bicubically
    interpolated.  Pixel centres sit on integer coordinates.
    """

    affine: np.ndarray
    grid: np.ndarray | None = None          # (gh, gw, 2) displacement in px
    shape: tuple[int, int] = (0, 0)         # reference (H, W) the grid spans

    @property
    def theta_deg(self) -> float:
        """Rotation that brings the scan back onto the reference, degrees.

        Positive is clockwise on screen (image coordinates, y down).
        """
        a = self.affine
        return float(-np.degrees(np.arctan2(a[1, 0] - a[0, 1], a[0, 0] + a[1, 1])))

    def max_displacement(self) -> float:
        if self.grid is None:
            return 0.0
        return float(np.linalg.norm(self.grid, axis=-1).max())


def _upsample_grid(grid, shape, rows=None, scale=1.0):
    """Evaluate a cell-centred displacement grid on level pixels.

    ``shape`` is the level's full (h, w); ``rows`` restricts evaluation to a row
    range so full-resolution work can be tiled.
    """
    h, w = shape
    gh, gw = grid.shape[:2]
    y0, y1 = rows if rows else (0, h)
    # cell centres: node j sits at (j + 0.5) * h / gh - 0.5
    gy = (np.arange(y0, y1, dtype=np.float32) + 0.5) * gh / h - 0.5
    gx = (np.arange(w, dtype=np.float32) + 0.5) * gw / w - 0.5
    mx, my = np.meshgrid(np.clip(gx, 0, gw - 1), np.clip(gy, 0, gh - 1))
    out = cv2.remap(grid.astype(np.float32), mx, my, cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE)
    return out * scale if scale != 1.0 else out


def sample_map(warp: Warp, shape, scale=1.0, rows=None):
    """Return ``(map_x, map_y)`` addressing the scan at the same pyramid level."""
    h, w = shape
    y0, y1 = rows if rows else (0, h)
    # level pixel -> full-resolution pixel (area-resampled levels share corners)
    px = (np.arange(w, dtype=np.float32) + 0.5) / scale - 0.5
    py = (np.arange(y0, y1, dtype=np.float32) + 0.5) / scale - 0.5
    X, Y = np.meshgrid(px, py)
    if warp.grid is not None:
        d = _upsample_grid(warp.grid, (h, w), (y0, y1))
        X = X + d[..., 0]
        Y = Y + d[..., 1]
    a = warp.affine
    qx = a[0, 0] * X + a[0, 1] * Y + a[0, 2]
    qy = a[1, 0] * X + a[1, 1] * Y + a[1, 2]
    return (((qx + 0.5) * scale - 0.5).astype(np.float32),
            ((qy + 0.5) * scale - 0.5).astype(np.float32))


def _rot(theta_deg):
    t = np.radians(theta_deg)
    return np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])


# --------------------------------------------------------------------------- #
# Statistical metric
# --------------------------------------------------------------------------- #
def photometric_metric(azimuths_deg, tilt_std, noise_std):
    """Inverse covariance ``W`` of the normalised scan vector (see module doc)."""
    az = np.radians(np.asarray(azimuths_deg, dtype=np.float64))
    B = np.stack([np.cos(az), np.sin(az)], axis=1)
    n = len(az)
    S = noise_std ** 2 * np.eye(n) + tilt_std ** 2 * (B @ B.T)
    Si = np.linalg.inv(S)
    one = np.ones(n)
    return Si - np.outer(Si @ one, one @ Si) / (one @ Si @ one)


def lambertian_nullspace(azimuths_deg):
    """Unit scan combinations that vanish for every Lambertian surface."""
    az = np.radians(np.asarray(azimuths_deg, dtype=np.float64))
    A = np.stack([np.ones_like(az), np.cos(az), np.sin(az)], axis=1)
    u, s, _ = np.linalg.svd(A)
    return u[:, 3:].T                       # (n-3, n)


# --------------------------------------------------------------------------- #
# Global rigid search
# --------------------------------------------------------------------------- #
def _feature_stack(img, mask):
    """Light-tolerant channels for the global search: silhouette and texture."""
    m = mask.astype(np.float32)
    lg = np.log(np.maximum(img, 0.01))
    w = cv2.GaussianBlur(m, (0, 0), 6) + 1e-3
    lp = cv2.GaussianBlur(lg * m, (0, 0), 6) / w
    tex = (lg - lp) * m
    s = np.sqrt((tex[mask] ** 2).mean()) if mask.any() else 1.0
    tex = np.clip(tex / max(s, 1e-3), -3, 3)
    return m, tex


def _searcher(images, masks):
    """Score function ``f(k, rotation) -> (score, shift, frame)`` against image 0."""
    size = max(max(i.shape) for i in images)
    n = cv2.getOptimalDFTSize(int(np.ceil(size * 1.6)))
    c = (n - 1) / 2.0
    parts = []
    for img, mask in zip(images, masks):
        ys, xs = np.nonzero(mask)
        cen = np.array([xs.mean(), ys.mean()] if xs.size
                       else [(mask.shape[1] - 1) / 2, (mask.shape[0] - 1) / 2])
        parts.append((*_feature_stack(img, mask), cen))

    def placed(k, rot):
        """Resample into an n x n frame, centroid centred, rotated by ``rot``."""
        m, t, cen = parts[k]
        R = _rot(rot)                                   # frame -> image
        M = np.hstack([R, (cen - R @ [c, c])[:, None]])
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        return cv2.warpAffine(m, M, (n, n), flags=flags), \
            cv2.warpAffine(t, M, (n, n), flags=flags), M

    rm, rt, Mref = placed(0, 0.0)
    Fm, Ft = np.conj(np.fft.rfft2(rm)), np.conj(np.fft.rfft2(rt))
    em, et = (rm ** 2).sum(), (rt ** 2).sum()
    cache = {}

    def evaluate(k, rot):
        rot = round(((rot + 180) % 360) - 180, 3)
        if (k, rot) not in cache:
            mm, mt, M = placed(k, rot)
            cm = np.fft.irfft2(Fm * np.fft.rfft2(mm), s=(n, n)) / np.sqrt(em * (mm ** 2).sum() + 1e-9)
            ct = np.fft.irfft2(Ft * np.fft.rfft2(mt), s=(n, n)) / np.sqrt(et * (mt ** 2).sum() + 1e-9)
            # Texture decides; the silhouette keeps texture-poor subjects honest.
            corr = 0.5 * cm + cv2.GaussianBlur(ct.astype(np.float32), (3, 3), 0)
            iy, ix = np.unravel_index(np.argmax(corr), corr.shape)
            sh = np.array([ix if ix < n / 2 else ix - n, iy if iy < n / 2 else iy - n], float)
            cache[k, rot] = (float(corr[iy, ix]), sh, M)
        return cache[k, rot]
    return evaluate, Mref


def _apart(a, b):
    return abs((a - b + 180) % 360 - 180)


# --------------------------------------------------------------------------- #
# Recognising a subject by its fine detail
# --------------------------------------------------------------------------- #
DETAIL_DPI = 150
PATCH, REACH = 256, 40       # compared squares, and how far each may sit from where it is expected
SURE = 7.5                   # wrong turns stay below 6.5 on every scan tried, right ones reach 22


def _detail(img, mask):
    """Fine texture and its strength, free of outline, shading and tone, or None."""
    inner = cv2.erode(np.pad(mask.astype(np.uint8), 1), np.ones((13, 13)))[1:-1, 1:-1] > 0
    if inner.sum() < 400:
        return None
    lg = np.where(mask, np.log(np.maximum(img, 0.01)), 0).astype(np.float32)
    fine = cv2.GaussianBlur(lg, (0, 0), 0.8) - cv2.GaussianBlur(lg, (0, 0), 3.2)
    fine = np.clip(fine / (1.5 * np.median(np.abs(fine[inner])) + 1e-4), -3, 3)
    strength = np.abs(fine)
    strength -= cv2.GaussianBlur(strength, (0, 0), 6)
    ys, xs = np.nonzero(mask)
    return [np.where(inner, f, 0).astype(np.float32) for f in (fine, strength)], inner, \
        np.array([xs.mean(), ys.mean()])


def _patches(inner):
    """Centres of up to four squares that cover most of the subject."""
    h, w = inner.shape
    cover = cv2.boxFilter(np.pad(inner, PATCH).astype(np.float32), -1, (PATCH, PATCH))
    cover = cover[PATCH:-PATCH, PATCH:-PATCH] * inner
    y, x = np.ogrid[:h, :w]
    out, most = [], cover.max()
    while len(out) < 4 and cover.max() > max(0.12, 0.4 * most):
        i, j = np.unravel_index(cover.argmax(), cover.shape)
        out.append((float(j), float(i)))
        cover = np.where((abs(y - i) < 0.7 * PATCH) & (abs(x - j) < 0.7 * PATCH), 0, cover)
    return out


def recognise(first, second, turns):
    """Find which of ``turns`` really relates two scans, from strands, veins and grain.

    ``first`` and ``second`` are (image, mask) at about ``DETAIL_DPI``.  A small
    picture says little about foam or paper: its outline fits upside down as well,
    and the light changes its shading.  Fine detail lines up at one turn only, and
    either its brightness or its strength survives the change of light.

    Returns a dict with ``rotation``, ``affine`` (first -> second, pixels) and
    ``strength``, or None if no turn stands out.
    """
    a, b = _detail(*first), _detail(*second)
    if a is None or b is None:
        return None
    spots = _patches(a[1])
    n = PATCH + 2 * REACH
    ones = np.ones((PATCH, PATCH), np.float32)
    known = []
    for x, y in spots:
        cut = [cv2.getRectSubPix(np.pad(f, PATCH), (PATCH, PATCH), (x + PATCH, y + PATCH)) for f in a[0]]
        known.append([(c, float((c * c).sum()), int((c != 0).sum())) for c in cut])

    def compare(rot):
        R = _rot(rot)
        table = np.zeros((len(spots), 2, 3))
        for s, (x, y) in enumerate(spots):
            corner = np.array([x, y]) - (n - 1) / 2 - a[2]
            M = np.hstack([R, (b[2] + R @ corner)[:, None]])
            for f, (patch, energy, size) in enumerate(known[s]):
                if not size:
                    continue
                area = cv2.warpAffine(b[0][f], M, (n, n), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
                there = cv2.matchTemplate(area * area, ones, cv2.TM_CCORR)
                c = cv2.matchTemplate(area, patch, cv2.TM_CCORR) / np.sqrt(energy * np.maximum(there, 0.6 * energy))
                c = np.abs(c - np.median(c))
                i, j = np.unravel_index(c.argmax(), c.shape)
                # compared with what chance gives, but never less than the patch size allows
                table[s, f] = c[i, j] / max(np.sqrt((c * c).mean()), 2 / np.sqrt(size)), j - REACH, i - REACH
        return table

    for turn in turns:
        tries = [turn + o for o in np.arange(-3, 3.1, 0.5)]
        tables = list(each(compare, tries, 4))
        means = np.array([t[..., 0].mean(0) for t in tables]) if spots else np.zeros((1, 2))
        i, f = np.unravel_index(means.argmax(), means.shape)
        if means[i, f] < SURE:
            continue
        # The squares say precisely where the subject lies: fit a turn and a shift to them.
        rot, R = tries[i], _rot(tries[i])
        good = tables[i][:, f, 0] > 0.6 * SURE
        src = np.array(spots)[good]
        dst = b[2] + (src - a[2] + tables[i][good, f, 1:]) @ R.T
        cs, cd = src.mean(0), dst.mean(0)
        if len(src) > 1:
            u, _, vt = np.linalg.svd((src - cs).T @ (dst - cd))
            fit = vt.T @ np.diag([1, np.sign(np.linalg.det(vt.T @ u.T))]) @ u.T
            off = np.degrees(np.arccos(np.clip((fit * R).sum() / 2, -1, 1)))
            if off < 2:
                R = fit
        return dict(rotation=float((rot + 180) % 360 - 180), strength=float(means[i, f]),
                    affine=np.hstack([R, (cd - R @ cs)[:, None]]))
    return None


def map_points(warp: Warp, points):
    """Where reference points (n, 2) land in the scan, full-resolution pixels."""
    p = np.asarray(points, np.float64)
    if warp.grid is not None:
        (h, w), (gh, gw) = warp.shape, warp.grid.shape[:2]
        x = np.clip((p[:, 0] + 0.5) * gw / w - 0.5, 0, gw - 1).astype(np.float32)[None]
        y = np.clip((p[:, 1] + 0.5) * gh / h - 0.5, 0, gh - 1).astype(np.float32)[None]
        p = p + cv2.remap(warp.grid.astype(np.float32), x, y, cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)[0]
    return p @ warp.affine[:, :2].T + warp.affine[:, 2]


BLOCK, NEAR = 128, 24        # detail squares for placing, and how far each may be off
CLEAR = 6.0                  # chance alone reaches about 5


def detail_offsets(first, second, warp, scale):
    """How far the fine detail of a placed scan sits from the reference, square by square.

    ``first`` and ``second`` are (image, mask) at ``scale``.  Returns rows of
    x, y, dx, dy in full-resolution pixels for the squares that match beyond doubt,
    and how many squares were compared.
    """
    h, w = first[0].shape
    mx, my = sample_map(warp, (h, w), scale)
    img = cv2.remap(second[0], mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    inside = cv2.remap(second[1].astype(np.float32), mx, my, cv2.INTER_LINEAR) > 0.5
    a, b = _detail(*first), _detail(img, inside)
    if a is None or b is None:
        return np.zeros((0, 4)), 0
    A, B = ([np.pad(f, NEAR) for f in d[0]] for d in (a, b))
    both = a[1] & b[1]
    spots = [(y, x) for y in range(0, max(1, h - BLOCK + 1), BLOCK // 2)
             for x in range(0, max(1, w - BLOCK + 1), BLOCK // 2)
             if both[y:y + BLOCK, x:x + BLOCK].sum() > 0.6 * BLOCK * BLOCK]

    def look(spot):
        y, x = spot
        best = (0.0, 0.0, 0.0)
        for f, g in zip(A, B):                             # detail itself, or only its strength
            patch = f[y + NEAR:y + NEAR + BLOCK, x + NEAR:x + NEAR + BLOCK]
            if patch.std() < 1e-3:
                continue
            c = cv2.matchTemplate(g[y:y + BLOCK + 2 * NEAR, x:x + BLOCK + 2 * NEAR], patch, cv2.TM_CCOEFF_NORMED)
            c = np.abs(c - np.median(c))
            i, j = np.unravel_index(c.argmax(), c.shape)
            clear = c[i, j] / max(np.sqrt((c * c).mean()), 0.02)
            if clear > best[0] and 0 < i < 2 * NEAR and 0 < j < 2 * NEAR:
                top = lambda l, m, r: 0.5 * (l - r) / min(l - 2 * m + r, -1e-6)
                best = clear, j - NEAR + top(c[i, j - 1], c[i, j], c[i, j + 1]), \
                    i - NEAR + top(c[i - 1, j], c[i, j], c[i + 1, j])
        return best
    found = [(x + BLOCK / 2, y + BLOCK / 2, dx, dy)
             for (y, x), (clear, dx, dy) in zip(spots, each(look, spots, 4)) if clear > CLEAR]
    out = np.array(found, float).reshape(-1, 4) / scale
    out[:, :2] -= 0.5
    return out, len(spots)


def place_by_detail(first, second, affine, shape, scale):
    """Lay a recognised scan on the reference by fine detail alone, stretch included.

    Overall brightness says nothing about where an evenly white sheet lies, so foam or
    paper would slide about in the refinement that follows.  Its fine detail does not.
    Returns (warp, matched points), or None if too few squares match.
    """
    warp = Warp(np.asarray(affine, float), None, tuple(shape))
    for _ in range(3):                                     # turn and position
        o, looked = detail_offsets(first, second, warp, scale)
        if len(o) < max(4, 0.4 * looked):
            return None
        src, dst, weight = o[:, :2], o[:, :2] + o[:, 2:], np.ones(len(o))
        for _ in range(15):
            q = weight / weight.sum()
            cs, cd = q @ src, q @ dst
            u, _, vt = np.linalg.svd(((src - cs) * q[:, None]).T @ (dst - cd))
            R = vt.T @ np.diag([1, np.sign(np.linalg.det(vt.T @ u.T))]) @ u.T
            off = np.linalg.norm((src - cs) @ R.T + cd - dst, axis=1) * scale
            weight = 1 / (1 + (off / 1.5) ** 2)
        a = warp.affine
        warp = Warp(np.hstack([a[:, :2] @ R, (a[:, :2] @ (cd - R @ cs) + a[:, 2])[:, None]]), None, warp.shape)
    H, W = shape
    cells = tuple(max(3, int(round(s * scale / (BLOCK / 2)))) for s in (H, W))
    warp.grid = np.zeros((*cells, 2), np.float32)
    for _ in range(3):                                     # then how it stretched
        o, looked = detail_offsets(first, second, warp, scale)
        if len(o) < max(4, 0.4 * looked):
            return None
        total, count = np.zeros((*cells, 2)), np.zeros(cells)
        iy = np.clip((o[:, 1] * cells[0] / H).astype(int), 0, cells[0] - 1)
        ix = np.clip((o[:, 0] * cells[1] / W).astype(int), 0, cells[1] - 1)
        now = cv2.remap(warp.grid, ((o[:, 0] + .5) * cells[1] / W - .5).astype(np.float32)[None],
                        ((o[:, 1] + .5) * cells[0] / H - .5).astype(np.float32)[None],
                        cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
        near = np.linalg.norm(o[:, 2:], axis=1) * scale < 6     # a stray match is no stretch
        np.add.at(total, (iy[near], ix[near]), (now + o[:, 2:])[near])
        np.add.at(count, (iy[near], ix[near]), 1)
        warp.grid = _solve_grid(count[..., None, None] * np.eye(2), total, 0.02, 0.3).astype(np.float32)
    return warp, o[:, :2]


def likely_turns(found):
    """Turns worth a closer look after a rough search, best first."""
    out = []
    for t in [found["rotation"] + d for d in (0, 180, 90, -90)] + found["peaks"]:
        if all(_apart(t, o) > 5 for o in out):
            out.append(t)
    return out


def rigid_search(images, masks, *, step_deg=3.0, distinct=0.0, known=None):
    """Find each scan's rotation/translation relative to scan 0.

    The whole circle is searched, so a subject turned the "wrong" way round, a
    different scan order or a careless quarter turn are all measured instead of
    being forced onto the nominal angle.

    ``distinct`` picks the best *combination* in which all scans are at least
    that many degrees apart; that settles near-symmetrical subjects, which match
    themselves almost as well upside down.  ``known`` maps scans to turns that
    are settled already.

    Returns a list of dicts with ``affine`` (ref -> scan, level pixels),
    ``score`` (0..1), ``best`` (score without the distinct rule), ``margin``
    over the best competing angle, ``rotation`` and all ``peaks`` tried.
    """
    small = min(1.0, 130 / max(max(i.shape) for i in images))
    coarse, _ = _searcher([_resize(i, small) for i in images],
                          [_resize(m.astype(np.float32), small) > 0.5 for m in masks])
    fine, Mref = _searcher(images, masks)
    cands = []
    for k in range(1, len(images)):
        if known and k in known:
            cands.append([(fine(k, known[k])[0], known[k])])
            continue
        angles = np.arange(0, 360, step_deg)
        order = sorted(((coarse(k, a)[0], float(a)) for a in angles), reverse=True)
        peaks = []
        for s, a in order:
            if all(_apart(a, b) > 20 for b in peaks):
                peaks.append(a)
            if len(peaks) == 5:
                break
        refined = []
        for rot in peaks:
            score, rot = max((fine(k, rot + o)[0], rot + o) for o in (-2, -1, 0, 1, 2))
            refined.append((score, rot))
        refined.sort(reverse=True)
        # only strong contenders deserve the last fraction of a degree
        out = []
        for score, rot in refined:
            if score > 0.6 * refined[0][0]:
                for d in (1.0, 0.5, 0.25):
                    score, rot = max((fine(k, rot + o)[0], rot + o) for o in (-d, 0, d))
            out.append((score, ((rot + 180) % 360) - 180))
        cands.append(sorted(out, reverse=True))
    pick = [0] * len(cands)
    if distinct:
        pick = _best_combination(cands, distinct) or pick
    results = [{"affine": np.array([[1., 0, 0], [0, 1., 0]]), "score": 1.0, "best": 1.0,
                "margin": 1.0, "rotation": 0.0, "peaks": []}]
    for k, (c, i) in enumerate(zip(cands, pick), 1):
        score, rot = c[i]
        _, sh, M = fine(k, rot)
        R = M[:, :2]                                    # ref -> frame -> (+shift) -> scan
        t = M[:, 2] + R @ (sh - Mref[:, 2])
        rest = max((x[0] for j, x in enumerate(c) if j != i), default=0.0)
        results.append({"affine": np.hstack([R, t[:, None]]), "score": score / 1.5,
                        "best": c[0][0] / 1.5, "margin": (score - rest) / max(score, 1e-6),
                        "rotation": float(rot), "peaks": [float(x[1]) for x in c]})
    return results


def _best_combination(cands, apart):
    """Indices of the best-scoring candidates that all lie ``apart`` degrees from each other."""
    ahead = [0.0]                                          # best still possible from each scan on
    for c in reversed(cands):
        ahead.append(ahead[-1] + c[0][0])
    ahead.reverse()
    best, pick = -1.0, None

    def walk(k, total, rots, chosen):
        nonlocal best, pick
        if total + ahead[k] <= best:
            return
        if k == len(cands):
            best, pick = total, chosen
            return
        for i, (score, rot) in enumerate(cands[k]):
            if all(_apart(rot, r) >= apart for r in rots):
                walk(k + 1, total + score, [*rots, rot], [*chosen, i])
    walk(0, 0.0, [0.0], [])
    return pick


def turned_over(images, masks):
    """Indices of scans showing the subject's other face (a list, usually empty).

    Such a scan matches a mirror image of the others better than the others
    themselves.  Only pairs about a quarter turn apart may vote: half a turn
    reverses the light exactly, which resembles a mirror image by itself.
    """
    n = len(images)
    pairs = list(itertools.combinations(range(n), 2))

    def vote(pair):
        i, j = pair
        plain = rigid_search([images[i], images[j]], [masks[i], masks[j]], step_deg=4.0)[1]
        mirror = rigid_search([images[i][:, ::-1].copy(), images[j]],
                              [masks[i][:, ::-1].copy(), masks[j]], step_deg=4.0)[1]
        gain = mirror["score"] - plain["score"]
        return gain, 45 < _apart((mirror if gain > 0 else plain)["rotation"], 0) < 135
    gain, valid = np.zeros((n, n)), np.zeros((n, n), bool)
    for (i, j), (g, ok) in zip(pairs, each(vote, pairs)):
        gain[i, j], valid[i, j] = g, ok
    best, faces = 0.0, None
    for side in itertools.product((0, 1), repeat=n - 1):
        side = np.array((0, *side))
        votes = gain[valid & (side[:, None] != side[None])]
        if votes.size >= 2 and votes.min() > 0.015 and votes.mean() > 0.03 and votes.sum() > best:
            best, faces = votes.sum(), side
    if faces is None:
        return []
    return list(np.flatnonzero(faces == (0 if faces.sum() > n / 2 else 1)))


# --------------------------------------------------------------------------- #
# Joint refinement
# --------------------------------------------------------------------------- #
@dataclass
class RegistrationResult:
    warps: list
    thetas: list                            # derotation per scan, degrees
    misfit_px: float                        # typical remaining misalignment
    residual_before: float
    residual_after: float
    search: list = field(default_factory=list)
    history: list = field(default_factory=list)


def _resize(img, scale):
    if scale >= 0.999:
        return img
    h, w = img.shape[:2]
    return cv2.resize(img, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                      interpolation=cv2.INTER_AREA)


def _quantisation_noise(level):
    """Std-dev of 8-bit sRGB rounding, in linear units, at a linear level."""
    s = np.where(level <= 0.0031308, level * 12.92,
                 1.055 * np.power(np.maximum(level, 1e-6), 1 / 2.4) - 0.055)
    slope = np.where(s <= 0.04045, 1 / 12.92, 2.4 / 1.055 * ((s + 0.055) / 1.055) ** 1.4)
    return slope / 255.0 * 0.6


_HIST = np.r_[np.linspace(0, 0.5, 2001), np.inf]


class _Level:
    """Accumulates Gauss-Newton normal equations at one pyramid level."""

    def __init__(self, images, masks, scale, azimuths, tilt_std, noise_std, robust=3.0,
                 blur=0.0):
        self.scale = scale
        self.img = [_resize(i, scale) for i in images]
        if blur > 0:
            self.img = [cv2.GaussianBlur(i, (0, 0), blur) for i in self.img]
        self.mask = [_resize(m.astype(np.float32), scale) for m in masks]
        self.shape = self.img[0].shape
        self.n = len(images)
        self.azimuths = azimuths
        rad = np.radians(np.asarray(azimuths, dtype=np.float64))
        self.B = np.stack([np.cos(rad), np.sin(rad)], axis=1)
        self.predicted = None
        self.null = lambertian_nullspace(azimuths)
        self.noise_std = noise_std
        self.robust = robust
        self.set_tilt(tilt_std)

    def warp(self, warps, rows):
        imgs, msks = [], []
        for k in range(self.n):
            mx, my = sample_map(warps[k], self.shape, self.scale, rows)
            imgs.append(cv2.remap(self.img[k], mx, my, cv2.INTER_CUBIC,
                                  borderMode=cv2.BORDER_REPLICATE))
            msks.append(cv2.remap(self.mask[k], mx, my, cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_CONSTANT, borderValue=0))
        return np.stack(imgs), np.stack(msks)

    def explain_shading(self, warps):
        """Estimate the shading a real surface would cause, given the warps.

        Shading is the gradient of a single height field, whereas misaligned
        texture almost never is.  Projecting the measured tilt onto curl-free
        fields therefore isolates genuine relief; :meth:`residuals` subtracts it
        so that relief cannot pull the alignment.
        """
        h, w = self.shape
        S, M = self.warp(warps, (0, h))
        self.predicted = None
        C, e, valid, _ = self.residuals(S, M)
        vf = cv2.erode(valid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
        sig = 0.03 * max(h, w)
        den = cv2.GaussianBlur(vf, (0, 0), sig) + 1e-3
        P = np.linalg.pinv(self.B)                      # (2, n)
        t = np.tensordot(P.astype(np.float32), np.clip(e, -1, 1), 1)
        for i in range(2):
            t[i] = (t[i] - cv2.GaussianBlur(t[i] * vf, (0, 0), sig) / den) * vf
        H2, W2 = sfft.next_fast_len(h + 32), sfft.next_fast_len(w + 32, real=True)
        fy = np.fft.fftfreq(H2)[:, None].astype(np.float32) * 2 * np.pi
        fx = np.fft.rfftfreq(W2)[None].astype(np.float32) * 2 * np.pi
        Fx = sfft.rfft2(t[0], s=(H2, W2), workers=-1)
        Fy = sfft.rfft2(-t[1], s=(H2, W2), workers=-1)            # y-up tilt -> row axis
        k2 = fx ** 2 + fy ** 2
        k2[0, 0] = 1
        dot = (fx * Fx + fy * Fy) / k2
        px = sfft.irfft2(fx * dot, s=(H2, W2), workers=-1)[:h, :w].astype(np.float32)
        py = -sfft.irfft2(fy * dot, s=(H2, W2), workers=-1)[:h, :w].astype(np.float32)
        inside = vf > 0
        if inside.any():
            left = np.hypot(t[0] - px, t[1] - py)[inside][::7]
            self.set_tilt(max(0.02, float(np.median(left)) / 1.18))
        self.predicted = np.stack([b[0] * px + b[1] * py for b in self.B.astype(np.float32)])

    def set_tilt(self, tilt_std):
        self.W = photometric_metric(self.azimuths, tilt_std, self.noise_std)

    def residuals(self, stack, mask, rows=None):
        C = np.maximum(stack.mean(0), 4e-3)
        e = stack / C - 1.0
        if self.predicted is not None:
            e -= self.predicted[:, rows[0]:rows[1]]
        valid = mask.min(0) > 0.98
        # Whitening is relative: dark pixels carry more relative noise.
        rel = np.sqrt((_quantisation_noise(C) * min(1.0, 2 * self.scale) / C) ** 2
                      + self.noise_std ** 2)
        gain = self.noise_std ** 2 / rel ** 2
        return C, e, valid, gain


def _solve_grid(H, b, lam, bend, iters=250, tol=1e-4):
    """Solve block-diagonal data + smoothness for the displacement update.

    H: (gh, gw, p, p), b: (gh, gw, p).  Jacobi-preconditioned CG.
    """
    p = b.shape[-1]
    lap = lambda u: _neg_laplacian(u)
    P = np.linalg.inv(H + (4 * lam + 20 * bend) * np.eye(p) + 1e-9 * np.eye(p))

    def A(u):
        L = lap(u)
        return np.einsum("...ij,...j->...i", H, u) + lam * L + bend * lap(L)

    x = np.zeros_like(b)
    r = b - A(x)
    z = np.einsum("...ij,...j->...i", P, r)
    d = z.copy()
    rz = (r * z).sum()
    r0 = np.sqrt((r * r).sum()) + 1e-30
    for _ in range(iters):
        q = A(d)
        a = rz / max((d * q).sum(), 1e-30)
        x += a * d
        r -= a * q
        if np.sqrt((r * r).sum()) < tol * r0:
            break
        z = np.einsum("...ij,...j->...i", P, r)
        rz2 = (r * z).sum()
        d = z + (rz2 / max(rz, 1e-30)) * d
        rz = rz2
    return x


def _neg_laplacian(u):
    out = np.zeros_like(u)
    dy = u[1:] - u[:-1]
    dx = u[:, 1:] - u[:, :-1]
    out[:-1] -= dy
    out[1:] += dy
    out[:, :-1] -= dx
    out[:, 1:] += dx
    return out


def _accumulate(level: _Level, warps, cells):
    """Per-cell normal equations. ``cells`` = (gh, gw); (1,1) is not special."""
    h, w = level.shape
    gh, gw = cells
    n = level.n
    P = 2 * (n - 1)
    H = np.zeros((gh, gw, P, P))
    b = np.zeros((gh, gw, P))
    hist = np.zeros(len(_HIST) - 1)
    col = np.minimum((np.arange(w) + 0.5) * gw / w, gw - 1e-3).astype(int)
    colstart = np.flatnonzero(np.r_[True, np.diff(col) > 0])
    rows_per_cell = h / gh
    offset_sigma = float(np.clip(rows_per_cell, 6, 24))
    pad = int(2 * offset_sigma) + 2
    tile_cells = max(1, int(np.ceil(256 / rows_per_cell)))

    def tile(g0):
        g1 = min(gh, g0 + tile_cells)
        y0, y1 = int(round(g0 * rows_per_cell)), int(round(g1 * rows_per_cell))
        a0, a1 = max(0, y0 - pad), min(h, y1 + pad)
        S, M = level.warp(warps, (a0, a1))
        C, e, valid, gain = level.residuals(S, M, (a0, a1))
        # A locally constant brightness offset (lamp falloff, broad curvature)
        # says nothing about alignment: remove it before measuring misfit.
        vf = valid.astype(np.float32)
        den = cv2.GaussianBlur(vf, (0, 0), offset_sigma) + 1e-3
        for k in range(n):
            ek = np.clip(e[k], -1, 1) * vf
            e[k] = (ek - cv2.GaussianBlur(ek, (0, 0), offset_sigma) / den) * vf
        We = np.einsum("jk,khw->jhw", level.W, e, optimize=True).astype(np.float32)
        r2 = (We * e).sum(0) * gain
        wgt = np.where(valid, gain / (1.0 + r2 / level.robust ** 2), 0).astype(np.float32)
        gx = np.empty_like(e)
        gy = np.empty_like(e)
        for k in range(1, n):
            gx[k] = cv2.Sobel(S[k], cv2.CV_32F, 1, 0, ksize=3, scale=1 / 8) / C
            gy[k] = cv2.Sobel(S[k], cv2.CV_32F, 0, 1, ksize=3, scale=1 / 8) / C
        # drop pixels next to the validity edge: their gradients are not texture
        vv = cv2.erode(valid.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        wgt *= vv
        s = slice(y0 - a0, y1 - a0)
        wgt = wgt[s]
        G = np.stack([g[k][s] for k in range(1, n) for g in (gx, gy)])
        We = We[:, s]
        nullr = np.abs(np.tensordot(level.null, e[:, s], 1))
        good = wgt > 0
        seen = 0
        if good.any():
            seen = np.histogram(nullr[:, good][:, ::5], _HIST)[0]
        row = np.minimum((np.arange(y0, y1) + 0.5) * gh / h, gh - 1e-3).astype(int)
        rowstart = np.flatnonzero(np.r_[True, np.diff(row) > 0])
        rr, cc = row[rowstart], col[colstart]
        rowend, colend = np.r_[rowstart[1:], len(row)], np.r_[colstart[1:], w]
        G *= np.sqrt(wgt)
        E = np.repeat(We[1:], 2, 0) * np.sqrt(wgt)
        pairs = np.repeat(np.repeat(level.W[1:, 1:], 2, 0), 2, 1)
        Ht = np.zeros((len(rr), len(cc), P, P))
        bt = np.zeros((len(rr), len(cc), P))
        for i, (r0, r1) in enumerate(zip(rowstart, rowend)):
            for j, (c0, c1) in enumerate(zip(colstart, colend)):
                part = G[:, r0:r1, c0:c1].reshape(P, -1)
                Ht[i, j] = (part @ part.T) * pairs
                bt[i, j] = -np.einsum("ip,ip->i", part, E[:, r0:r1, c0:c1].reshape(P, -1))
        return rr, cc, Ht, bt, seen

    for rr, cc, Ht, bt, seen in each(tile, range(0, gh, tile_cells)):
        H[np.ix_(rr, cc)] += Ht
        b[np.ix_(rr, cc)] += bt
        hist += seen
    # Median absolute null-space residual as a robust standard deviation.
    cum = np.cumsum(hist)
    rms = float(_HIST[1 + np.searchsorted(cum, cum[-1] / 2)] / 0.6745) if cum[-1] else 1.0
    return H, b, rms


def _rigid_update(H, b, cells, shape, scale):
    """Collapse per-cell equations onto (tx, ty, omega) for every scan."""
    gh, gw = cells
    h, w = shape
    y = (np.arange(gh) + 0.5) * h / gh - h / 2
    x = (np.arange(gw) + 0.5) * w / gw - w / 2
    X, Y = np.meshgrid(x, y)
    r = max(h, w) / 2
    n = b.shape[-1] // 2
    # d = (tx - om*Y/r, ty + om*X/r)
    J = np.zeros((gh, gw, 2 * n, 3 * n))
    for k in range(n):
        J[..., 2 * k, 3 * k] = 1
        J[..., 2 * k + 1, 3 * k + 1] = 1
        J[..., 2 * k, 3 * k + 2] = -Y / r
        J[..., 2 * k + 1, 3 * k + 2] = X / r
    A = np.einsum("yxia,yxij,yxjb->ab", J, H, J, optimize=True)
    g = np.einsum("yxia,yxi->a", J, b, optimize=True)
    A += np.eye(3 * n) * 1e-6 * np.trace(A) / (3 * n) + 1e-9 * np.eye(3 * n)
    s = np.linalg.solve(A, g).reshape(n, 3)
    return s, r


def _apply_rigid(warp: Warp, step, r, shape_full, scale):
    """Compose a small level-space rigid step into the affine."""
    tx, ty, om = step
    ang = om / r
    H, W = shape_full
    c = np.array([W / 2 - 0.5, H / 2 - 0.5])
    R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    t = c - R @ c + np.array([tx, ty]) / scale
    a = warp.affine
    return Warp(np.hstack([a[:, :2] @ R, (a[:, :2] @ t + a[:, 2])[:, None]]),
                warp.grid, warp.shape)


def _regrid(grid, cells):
    if grid is None:
        return None
    if grid.shape[:2] == tuple(cells):
        return grid
    return _upsample_grid(grid, cells)


def register(images, masks, initial, *, az_scanner_deg=270.0, elastic=True,
             tilt_std=0.12, noise_std=0.015, cell_px=48, strain=0.004,
             max_level=1.0, min_dimension=360, start=None, settle=4, log=None, check=None):
    """Refine ``initial`` affines (ref->scan, full-res px) into final warps.

    images : list of (h, w) float32 flat-fielded luminance, each scan's frame.
    masks  : list of (h, w) bool subject masks.
    cell_px: elastic control spacing at full resolution.
    strain : expected local stretch of the subject; higher allows more bending.
    settle : most stretching steps at the finest scale.
    start  : first pyramid scale, when ``initial`` holds warps that are right to within
             about a pixel there.  Their stretch then counts as the resting shape.
    """
    H0, W0 = images[0].shape
    warps = [Warp(a.affine, a.grid, a.shape) if isinstance(a, Warp) else
             Warp(np.asarray(a, float), None, (H0, W0)) for a in initial]
    rest = [w.grid for w in warps]
    top = min(1.0, float(max_level))
    s = min(top, start or min_dimension / max(H0, W0))
    scales = []
    while s < top * 0.6:
        scales.append(s)
        s *= 2
    scales.append(top)
    history = []
    first = None
    noise = noise_std
    for li, scale in enumerate(scales):
        az = [az_scanner_deg - w.theta_deg for w in warps]
        h, w = max(1, round(H0 * scale)), max(1, round(W0 * scale))
        coarse = (max(4, h // 24), max(4, w // 24))
        if li == 0 and not start:
            # Far from alignment, shading is a small part of the mismatch.  Act
            # as if the scans were brightness constant, blurred for a wide
            # capture range, then hand over to the photometric metric.
            for blur, tilt in ((4.0, 0.02), (2.0, 0.03), (1.0, 0.05)):
                pre = _Level(images, masks, scale, az, tilt, 0.02, robust=6.0, blur=blur)
                for _ in range(15):
                    HH, bb, rms = _accumulate(pre, warps, coarse)
                    if first is None:
                        first = rms
                    step, r = _rigid_update(HH, bb, coarse, pre.shape, scale)
                    for k in range(1, pre.n):
                        st = step[k - 1] * min(1.0, 4.0 / max(np.abs(step[k - 1]).max(), 1e-9))
                        warps[k] = _apply_rigid(warps[k], st, r, (H0, W0), scale)
                    history.append((scale, f"coarse{blur:.0f}", rms,
                                    float(np.abs(step).max() / scale)))
                    if np.abs(step).max() < 0.03:
                        break
            az = [az_scanner_deg - w.theta_deg for w in warps]
        level = _Level(images, masks, scale, az, tilt_std, noise)
        h, w = level.shape
        # --- rigid ---
        for it in range(8 if li == 0 else 5):
            if check:
                check()
            level.explain_shading(warps)
            HH, bb, rms = _accumulate(level, warps, coarse)
            step, r = _rigid_update(HH, bb, coarse, level.shape, scale)
            for k in range(1, level.n):
                st = step[k - 1]
                m = np.abs(st).max()
                st = st * min(1.0, 3.0 / max(m, 1e-9))
                warps[k] = _apply_rigid(warps[k], st, r, (H0, W0), scale)
            history.append((scale, "rigid", rms, float(np.abs(step).max() / scale)))
            if np.abs(step).max() < 0.02:
                break
            if warps[1].grid is not None and it >= 1:
                break                       # elastic already active: keep it brief
        # --- elastic ---
        if elastic:
            cell = max(cell_px * scale, 12.0)
            cells = (max(3, int(round(h / cell))), max(3, int(round(w / cell))))
            for k in range(1, level.n):
                g = _regrid(warps[k].grid, cells)
                warps[k].grid = np.zeros((*cells, 2), np.float32) if g is None else g
            iters = 10 if scale < top else settle
            for it in range(iters):
                if check:
                    check()
                level.explain_shading(warps)
                HH, bb, rms = _accumulate(level, warps, cells)
                # Pixels within a blur kernel are not independent evidence.
                HH *= 0.2
                bb *= 0.2
                cellw = w / cells[1]
                lam = 1.0 / (strain * cellw) ** 2 * 0.02
                bend = 1.0 / (strain * cellw) ** 2
                cur = np.concatenate([warps[k].grid - (0 if rest[k] is None else _regrid(rest[k], cells))
                                      for k in range(1, level.n)], -1) * scale
                bb = bb - lam * _neg_laplacian(cur) - bend * _neg_laplacian(_neg_laplacian(cur))
                du = _solve_grid(HH, bb, lam, bend)
                mag = np.abs(du).max()
                du = np.clip(du, -2.5, 2.5)
                for k in range(1, level.n):
                    warps[k].grid = (warps[k].grid
                                     + (du[..., 2 * k - 2:2 * k] / scale).astype(np.float32))
                history.append((scale, "elastic", rms, float(mag / scale)))
                if np.sqrt((du ** 2).mean()) < 0.015:
                    break
        if log:
            log(f"level {scale:.3f} ({w}x{h}): misfit {rms:.4f}, "
                f"last step {history[-1][3]:.2f}px")
    return RegistrationResult(
        warps=warps, thetas=[w.theta_deg for w in warps], misfit_px=float("nan"),
        residual_before=first, residual_after=history[-1][2], history=history)
