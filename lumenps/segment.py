"""Find the subjects on the glass and the paper-white background."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .color import to_linear

DS_TARGET_DPI = 150          # analysis resolution


@dataclass
class ScanAnalysis:
    ds: int                  # downsample factor of the arrays below
    dpi: float
    background: np.ndarray   # (h, w, 3) log paper white
    delta: np.ndarray        # (h, w, 3) log scan minus log paper white
    labels: np.ndarray       # (h, w) int32, 0 = background
    count: int
    clipped: float           # fraction of subject pixels at full white


def _poly(h, w):
    y, x = np.mgrid[:h, :w].astype(np.float32)
    u, v = x / w * 2 - 1, y / h * 2 - 1
    return np.stack([np.ones_like(u), u, v, u * u, u * v, v * v], -1)


def fit_background(lin):
    """Robust smooth fit of the lid colour.  Returns (log_bg, log_delta, sigma)."""
    lg = np.log(np.maximum(lin, 1e-3))
    h, w, _ = lin.shape
    A = _poly(h, w)
    lum = lg.mean(-1)
    hist, edge = np.histogram(lum, bins=200, range=(-1.5, 0.05))
    hist = np.convolve(hist, np.ones(5), "same")
    peaks = [i for i in range(2, 198)
             if hist[i] == hist[i - 2:i + 3].max() and hist[i] > 0.03 * lum.size]
    centre = edge[peaks[-1]] if peaks else np.percentile(lum, 95)
    sel = np.abs(lum - centre) < 0.06
    if sel.sum() < 50:
        sel = lum >= np.percentile(lum, 90)
    for _ in range(6):
        idx = np.flatnonzero(sel)
        idx = idx[::max(1, idx.size // 20000)]
        a = A.reshape(-1, A.shape[-1])[idx]
        reg = np.diag([0] + [1e-3 * len(idx)] * (a.shape[1] - 1))
        bg = A @ np.linalg.solve(a.T @ a + reg, a.T @ lg.reshape(-1, 3)[idx]).astype(np.float32)
        d = lg - bg
        s = np.maximum(1.4826 * np.median(np.abs(d[sel] - np.median(d[sel], 0)), 0), 0.004)
        new = (np.abs(d) < 4 * s + 0.01).all(-1)
        if new.sum() < 50:
            break
        sel = new
    return bg, d, s


def _ellipse(r):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _fill_holes(m):
    f = np.pad(m.astype(np.uint8), 1)
    cv2.floodFill(f, None, (0, 0), 2)
    return f[1:-1, 1:-1] != 2


def _chroma(d):
    return np.abs(d - d.mean(-1, keepdims=True)).max(-1)


def _pale_texture(rough, lid_rough, d, mm):
    """Mask of a subject about as light as the lid but strongly textured all over, or None."""
    strong = (rough > max(0.04, 5 * lid_rough)).astype(np.uint8)
    # Outlines, shadows and dust are strong too, but only a few millimetres wide.
    solid = _drop_frame(cv2.morphologyEx(strong, cv2.MORPH_OPEN, _ellipse(3 * mm)) > 0, mm)
    if solid.sum() < 100 * mm * mm:
        return None
    # As light as the lid right around it, since a lid that stands off the glass varies.
    grow = lambda r: cv2.dilate(solid.astype(np.uint8), _ellipse(r * mm)) > 0
    ring = grow(8) & ~grow(2) & (strong == 0)
    if not ring.any():
        return None
    soft = cv2.GaussianBlur(d, (0, 0), 1.0 * mm)
    tone = soft[solid] - np.median(soft[ring], 0)
    if np.median(tone.mean(-1)) < -0.25 or np.percentile(_chroma(tone), 90) > 0.1:
        return None
    # The measure is blurred, so it passes half its strength a little outside the outline.
    level = (rough > 0.5 * np.median(rough[solid])).astype(np.uint8)
    pad = int(4 * mm) + 2                                  # so that closing cannot stick to the border
    level = cv2.morphologyEx(np.pad(level, pad), cv2.MORPH_CLOSE, _ellipse(3 * mm))[pad:-pad, pad:-pad]
    level = cv2.morphologyEx(level, cv2.MORPH_OPEN, _ellipse(3 * mm))
    return cv2.erode(level, _ellipse(0.7 * mm)) > 0


def _drop_frame(m, mm, lum=None):
    """Remove scan-border artefacts (lid edge, platen edge, stray light)."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    h, w = m.shape
    keep = np.zeros(n, bool)
    big = st[1:, 4].max() if n > 1 else 0
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        keep[i] = True
        # a strip may stop a hair short of the border, so allow a small gap
        t = 1.5 * mm
        for touches, depth, length, side in ((x <= t, x + bw, bh, h), (x + bw >= w - t, w - x, bh, h),
                                             (y <= t, y + bh, bw, w), (y + bh >= h - t, h - y, bw, w)):
            if not touches:
                continue
            mean_depth = a / max(1, length)
            if depth < 3 * mm or (length > 0.6 * side and mean_depth < 14 * mm
                                  and mean_depth < 0.12 * (w if side == h else h)):
                keep[i] = False
            elif lum is not None and a < 0.25 * big \
                    and np.median(lum[y:y + bh, x:x + bw][lab[y:y + bh, x:x + bw] == i]) > -0.35:
                keep[i] = False
    return keep[lab]


def _group(m, gap):
    """Label components, joining pieces closer than ``gap`` pixels."""
    n, near = cv2.connectedComponents(cv2.dilate(m.astype(np.uint8), _ellipse(gap / 2)))
    lab = np.where(m, near, 0)
    # Pieces whose bounding boxes overlap heavily belong to one patterned subject.
    boxes = {i: cv2.boundingRect((lab == i).astype(np.uint8)) for i in range(1, n)}
    merged = True
    while merged:
        merged = False
        ids = list(boxes)
        for i in ids:
            for j in ids:
                if i >= j or i not in boxes or j not in boxes:
                    continue
                (ax, ay, aw, ah), (bx, by, bw, bh) = boxes[i], boxes[j]
                ox = min(ax + aw, bx + bw) - max(ax, bx)
                oy = min(ay + ah, by + bh) - max(ay, by)
                if ox > 0 and oy > 0 and ox * oy > 0.3 * min(aw * ah, bw * bh):
                    lab[lab == j] = i
                    x, y = min(ax, bx), min(ay, by)
                    boxes[i] = (x, y, max(ax + aw, bx + bw) - x, max(ay + ah, by + bh) - y)
                    del boxes[j]
                    merged = True
    for new, old in enumerate(boxes, 1):
        if new != old:
            lab[lab == old] = new
    return lab, len(boxes)


def analyse(img, dpi, *, single=False):
    """Segment one scan (uint8/uint16 RGB)."""
    ds = max(1, int(round(dpi / DS_TARGET_DPI)))
    h, w = img.shape[:2]
    size = (max(1, w // ds), max(1, h // ds))
    # decode in strips so a full 1200 dpi bed never exists in float
    rows = []
    step = ds * 256
    crop_h, crop_w = size[1] * ds, size[0] * ds
    for y in range(0, crop_h, step):
        part = to_linear(img[y:min(y + step, crop_h), :crop_w])
        rows.append(cv2.resize(part, (size[0], part.shape[0] // ds), interpolation=cv2.INTER_AREA))
    lin = np.vstack(rows)
    mm = dpi / ds / 25.4                                   # analysis px per mm
    bg, d, s = fit_background(lin)
    lum = d.mean(-1)
    chroma = np.abs(d - lum[..., None]).max(-1)
    cs = float(np.max(s))
    core = (chroma > max(0.05, 4 * cs)) | (lum < -max(0.13, 5 * cs))
    # Embossed white-on-white subjects show up as texture, not as tone.
    hp = lum - cv2.GaussianBlur(lum, (0, 0), 0.6 * mm)
    rough = np.sqrt(cv2.GaussianBlur(hp * hp, (0, 0), 0.8 * mm))
    base = np.median(rough[~core]) if (~core).any() else 0.0
    texture = (rough > max(0.02, 5 * base)) & (lum < -0.004)
    fg = _drop_frame(core, mm, lum)
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_CLOSE, _ellipse(0.5 * mm))
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    fg = _drop_frame(fg, mm, lum)
    textured = _drop_frame(cv2.morphologyEx(texture.astype(np.uint8), cv2.MORPH_OPEN,
                                            _ellipse(1.0 * mm)) > 0, mm)
    if textured.sum() > 1.5 * fg.sum():
        fg |= textured
    # The lid is the smoothest part, however much of the scan the subject fills.
    lid_rough = 1.3 * np.percentile(rough, 5)
    pale = _pale_texture(rough, lid_rough, d, mm)
    if pale is not None:
        # Foam, fleece and the like: the texture is the subject, and smooth grey around it
        # is a lid that does not lie flat.
        soft = cv2.GaussianBlur(d, (0, 0), 1.0 * mm)
        lid = (soft.mean(-1) > -0.35) & (_chroma(soft) < 0.08)
        rest = (fg & ~lid & ~(cv2.dilate(pale.astype(np.uint8), _ellipse(2 * mm)) > 0)).astype(np.uint8)
        n, parts = cv2.connectedComponents(cv2.morphologyEx(rest, cv2.MORPH_OPEN, _ellipse(1.5 * mm)))
        rim = parts * (cv2.erode((parts > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) == 0)
        fg = pale
        for i in range(1, n):                              # real things have a crisp outline, shading fades
            if np.median(rough[rim == i]) > 4 * lid_rough:
                fg = fg | (parts == i)
        fg = _drop_frame(fg, mm)
    lab, n = _group(fg, 4 * mm)
    areas = np.bincount(lab.ravel(), minlength=n + 1)
    areas[0] = 0
    big = areas.max() if n else 0
    keep = [i for i in range(1, n + 1) if areas[i] >= max(0.02 * big, 8 * mm * mm)]
    out = np.zeros_like(lab, np.int32)
    if single and keep:
        keep = [keep]
    for new, old in enumerate(keep, 1):
        part = np.isin(lab, old)
        frag, _ = cv2.connectedComponents(part.astype(np.uint8))
        if frag > 2:                                       # several fragments: bridge them
            pad = int(4 * mm) + 2
            p = np.pad(part, pad).astype(np.uint8)
            p = cv2.morphologyEx(p, cv2.MORPH_CLOSE, _ellipse(2.2 * mm))
            part = p[pad:-pad, pad:-pad] > 0
            pts = cv2.findNonZero(part.astype(np.uint8))
            hull = cv2.convexHull(pts)
            area = cv2.contourArea(hull)
            # Pale sheets still cast a thin shadow line that closes the outline.  Only
            # when that line is broken is the convex shape a better guess.
            solid = _fill_holes(part)
            if solid.sum() > 0.88 * area:
                part = solid
            elif part.sum() > 0.6 * area:
                filled = np.zeros(part.shape, np.uint8)
                cv2.fillConvexPoly(filled, hull, 1)
                part = filled > 0
        out[_fill_holes(part) & (out == 0)] = new
    subject = out > 0
    clipped = float((lin[subject].min(-1) > 0.995).mean()) if subject.any() else 0.0
    return ScanAnalysis(ds, dpi, bg, d, out, len(keep), clipped)
