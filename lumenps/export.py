"""Write the finished maps.  File names are stable; other tools rely on them."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .color import srgb_encode
from .errors import LumenError
from .parallel import each


def _quant(a, bits):
    m = (1 << bits) - 1
    return (np.clip(a, 0, 1) * m + 0.5).astype(np.uint16 if bits == 16 else np.uint8)


def save(path, img, bits=8):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    a = _quant(img, bits) if img.dtype.kind == "f" else img
    if a.ndim == 3:
        a = a[..., [2, 1, 0, 3][:a.shape[2]] if a.shape[2] == 4 else [2, 1, 0]]
    ok, buf = cv2.imencode(".png", a, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise LumenError(f"Could not encode {path.name}.")
    path.write_bytes(buf.tobytes())
    return path.name


def bleed(img, mask):
    """Extend colours outward so texture filtering never picks up background."""
    m = mask.astype(np.float32)
    levels = [(img * m[..., None], m)]
    while min(levels[-1][1].shape) > 2:
        a, w = levels[-1]
        s = (max(1, (a.shape[1] + 1) // 2), max(1, (a.shape[0] + 1) // 2))
        levels.append((cv2.resize(a, s, interpolation=cv2.INTER_AREA),
                       cv2.resize(w, s, interpolation=cv2.INTER_AREA)))
    a, w = levels[-1]
    fill = a / np.maximum(w, 1e-4)[..., None]
    for a, w in reversed(levels[:-1]):
        up = cv2.resize(fill, (w.shape[1], w.shape[0]), interpolation=cv2.INTER_LINEAR)
        k = np.clip(w, 0, 1)[..., None]
        fill = a + up * (1 - k)
    return fill


def write_maps(out: Path, *, normal, albedo, alpha, height_mm, roughness, cutout, backlit=None, tag=""):
    """normal: unit vectors (GL); albedo linear; height in mm.  Returns (files, meta)."""
    out = Path(out)
    n = normal * 0.5 + 0.5

    def dx():
        flipped = n.copy()
        flipped[..., 1] = 1 - flipped[..., 1]
        return flipped
    s = srgb_encode(albedo)
    inside = alpha > 0.5
    v = height_mm[inside]
    lo, hi = (float(v.min()), float(v.max())) if v.size else (0.0, 1.0)
    span = max(hi - lo, 1e-6)
    level = np.where(alpha > 0, np.clip((height_mm - lo) / span, 0, 1), np.clip((0 - lo) / span, 0, 1))
    maps = [("normal_gl.png", n, 16), ("normal_dx.png", dx, 16), ("albedo.png", albedo, 16),
            ("albedo_srgb.png", s, 8), ("alpha.png", alpha, 8), ("height.png", level, 16),
            ("roughness.png", roughness, 16), ("height_mm.tif", height_mm, 32)]
    if backlit is not None:
        # Match the support of the exported 8-bit alpha, including on sheets.
        maps.append(("backlit.png", lambda: np.where(alpha >= .5 / 255, backlit, 0), 16))
    if cutout:
        maps[5:5] = [("albedo_srgb_rgba.png", lambda: np.dstack([s, alpha]), 8),
                     ("normal_gl_rgba.png", lambda: np.dstack([n, alpha]), 16)]
    out.mkdir(parents=True, exist_ok=True)

    def write(item):
        name, img, bits = item
        img = img() if callable(img) else img                # copies are made only when their turn comes
        if bits < 32:
            return save(out / name, img, bits)
        import tifffile
        tifffile.imwrite(out / name, img.astype(np.float32), compression="zlib")
        return name
    files = list(each(write, maps, 4))
    return files, dict(height_min_mm=lo, height_max_mm=hi, height_range_mm=span)
