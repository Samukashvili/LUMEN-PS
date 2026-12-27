"""Compare finished maps with the synthetic surface they came from."""
import cv2
import numpy as np

from lumenps.height import best_plane


def read(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_UNCHANGED)


def _texture(v):
    g = np.log(np.maximum(v.mean(-1), .01)).astype("f4")
    return cv2.GaussianBlur(g, (0, 0), 1.2) - cv2.GaussianBlur(g, (0, 0), 8)


def _peak(a, b, c):
    d = a - 2 * b + c
    return 0.0 if d == 0 else 0.5 * (a - c) / d


def compare(folder, scene):
    """Angles in degrees; the maps are placed on the truth by their printed detail."""
    n = read(folder / "normal_gl.png")[..., ::-1].astype("f4") / 65535 * 2 - 1
    h = cv2.imdecode(np.fromfile(str(folder / "height_mm.tif"), np.uint8), cv2.IMREAD_UNCHANGED)
    a = read(folder / "albedo.png")[..., ::-1].astype("f4") / 65535
    H, W = scene.mask.shape
    # Overall tilt is unobservable, so both surfaces are compared lying level.
    gx, gy = best_plane(scene.height, scene.mask)
    yy, xx = np.mgrid[:H, :W]
    truth_h = scene.height - gx * xx - gy * yy
    ty, tx = np.gradient(truth_h)
    truth_n = np.dstack([-tx, ty, np.ones_like(tx)])
    truth_n /= np.linalg.norm(truth_n, axis=2, keepdims=True)
    core = cv2.erode(scene.mask.astype("u1"), np.ones((31, 31)))
    ys, xs = np.nonzero(core)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    pad = 200
    big = cv2.copyMakeBorder(_texture(a), pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    R = cv2.matchTemplate(big, _texture(scene.albedo)[y0:y1, x0:x1], cv2.TM_CCORR_NORMED,
                          mask=core[y0:y1, x0:x1].astype("f4"))
    R = np.where(np.isfinite(R), R, -1)
    _, match, _, (px, py) = cv2.minMaxLoc(R)
    sx = _peak(R[py, px - 1], match, R[py, px + 1])
    sy = _peak(R[py - 1, px], match, R[py + 1, px])
    M = np.float32([[1, 0, px + sx - pad - x0], [0, 1, py + sy - pad - y0]])
    warp = lambda v: cv2.warpAffine(v, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    alpha = warp(read(folder / "alpha.png").astype("f4") / 255)
    solid = scene.mask.astype("u1")
    rim = (cv2.dilate(solid, np.ones((3, 3))) - solid).sum()
    n, h, a, m = warp(n), warp(h), warp(a), core > 0
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-6)
    angle = np.degrees(np.arccos(np.clip((n * truth_n).sum(2), -1, 1)))[m]
    lg = lambda v: np.log(np.maximum(v, .004))
    d = (lg(a) - lg(scene.albedo))[m]
    d -= np.median(d, 0)
    return dict(match=match, normal_deg=float(angle.mean()), normal_p95=float(np.percentile(angle, 95)),
                height_corr=float(np.corrcoef(h[m], truth_h[m])[0, 1]),
                albedo_log=float(np.abs(d).mean()),
                edge_px=float((alpha.sum() - scene.mask.sum()) / rim),      # + means too wide
                stray=float(np.abs(alpha - scene.mask).sum() / rim))
