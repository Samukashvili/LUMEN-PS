"""Pack several subjects onto one square sheet, all at the same scale.

Every map uses the same layout, so one set of UVs fits them all, and heights
share one range, so relief stays comparable between subjects.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .errors import LumenError
from .export import write_maps


def pack(sizes, side):
    """Skyline packing.  Returns [(x, y)] in input order, or None if they do not fit."""
    line = [(0, 0, side)]                                  # x, height, width: the filled-up front
    spots = [None] * len(sizes)
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0])):
        w, h = sizes[i]
        best = None
        for k, (x, _, _) in enumerate(line):
            if x + w > side:
                break
            y = max(t for a, t, b in line[k:] if a < x + w)
            if y + h <= side and (best is None or (y, x) < best):
                best = (y, x)
        if best is None:
            return None
        y, x = best
        spots[i] = (x, y)
        front = [(x, y + h, w)]
        for a, t, b in line:
            if a < x:
                front.append((a, t, min(b, x - a)))
            if a + b > x + w:
                s = max(a, x + w)
                front.append((s, t, a + b - s))
        line = sorted(front)
    return spots


def layout(boxes_mm, side, gutter, max_dpi):
    """Largest shared resolution at which every box fits: (dpi, sizes px, spots)."""
    def attempt(dpi):
        px = [(max(1, round(w * dpi / 25.4)), max(1, round(h * dpi / 25.4))) for w, h in boxes_mm]
        spots = pack([(w + 2 * gutter, h + 2 * gutter) for w, h in px], side)
        return spots and (dpi, px, [(x + gutter, y + gutter) for x, y in spots])
    best = attempt(max_dpi)
    if best:
        return best
    lo, hi = 0.0, max_dpi
    for _ in range(24):
        mid = (lo + hi) / 2
        got = attempt(mid)
        if got:
            best, lo = got, mid
        else:
            hi = mid
    if not best or best[0] < 10:
        raise LumenError("There are too many subjects for one sheet of this size.")
    return best


def _read(path):
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise LumenError(f"{path.name} could not be read back.")
    if img.dtype.kind == "u":
        img = img.astype(np.float32) / np.iinfo(img.dtype).max
    return img[..., ::-1] if img.ndim == 3 else img


def build_atlas(root: Path, subjects, side, *, base_roughness, cutout, check=lambda: None):
    gutter = max(4, side // 256)
    boxes, crops = [], []
    for s in subjects:
        ys, xs = np.nonzero(_read(root / s["folder"] / "alpha.png") > 0.004)
        crops.append((slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1)))
        boxes.append(((np.ptp(xs) + 1) * 25.4 / s["dpi"], (np.ptp(ys) + 1) * 25.4 / s["dpi"]))
    dpi, sizes, spots = layout(boxes, side, gutter, min(s["dpi"] for s in subjects))

    def sheet(name, empty, post=lambda v: v):
        depth = np.ndim(empty) and len(empty)
        out = np.empty((side, side, depth) if depth else (side, side), np.float32)
        out[:] = empty
        for s, c, (w, h), (x, y) in zip(subjects, crops, sizes, spots):
            check()
            img = np.ascontiguousarray(_read(root / s["folder"] / name)[c])
            img = post(cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA))
            # repeat the rim into the gutter so texture filtering stays clean
            mode = cv2.BORDER_REPLICATE if name == "albedo.png" else cv2.BORDER_CONSTANT
            value = [float(v) for v in (empty if depth else (empty,))]
            img = cv2.copyMakeBorder(img, gutter, gutter, gutter, gutter, mode, value=value)
            out[y - gutter:y + h + gutter, x - gutter:x + w + gutter] = img
        return out

    def unit(v):
        v = v * 2 - 1
        return v / np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)
    files, meta = write_maps(
        root / "atlas", normal=sheet("normal_gl.png", (0.0, 0.0, 1.0), unit),
        albedo=sheet("albedo.png", (0.5, 0.5, 0.5)), alpha=sheet("alpha.png", 0.0),
        height_mm=sheet("height_mm.tif", 0.0), roughness=sheet("roughness.png", base_roughness),
        backlit=sheet("backlit.png", 0.0) if "backlit.png" in subjects[0]["files"] else None,
        cutout=cutout)
    return dict(folder="atlas", files=files, width=side, height=side, dpi=round(dpi, 1),
                places=[dict(subject=s["folder"], x=x, y=y, width=w, height=h)
                        for s, (w, h), (x, y) in zip(subjects, sizes, spots)],
                **{k: round(v, 4) for k, v in meta.items()})
