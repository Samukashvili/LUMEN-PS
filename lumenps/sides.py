"""Put a flipped leaf into the front face's UV frame before encoding any maps."""
import cv2
import numpy as np

from .color import luminance
from .errors import LumenError
from .foliage import TISSUE
from .registration import Warp, rigid_search, sample_map

_BAND_ROWS = 256


def _view(alpha, albedo, scale):
    """Outline and unsigned vein contrast. Opposite faces can have very different colours."""
    size = tuple(max(1, round(n * scale)) for n in alpha.shape[::-1])
    mask = cv2.resize(alpha, size, interpolation=cv2.INTER_AREA)
    tone = np.log(luminance(cv2.resize(albedo, size, interpolation=cv2.INTER_AREA)) + 0.005)
    detail = np.abs(tone - cv2.GaussianBlur(tone, (0, 0), 4))
    return mask, np.minimum(detail * 4, 1) * mask


def _pixels(src, dst):
    """Pixel-centre transform between pyramid levels."""
    sx, sy = np.array(dst[::-1]) / src[::-1]
    return np.array([[sx, 0, (sx - 1) / 2], [0, sy, (sy - 1) / 2], [0, 0, 1]])


def _overlap(a, b):
    return float(np.count_nonzero((a > .5) & (b > .5)) / max(1, np.count_nonzero((a > .5) | (b > .5))))


def _fit(front, back, elastic):
    a, detail = front
    b, other = (np.ascontiguousarray(v[:, ::-1]) for v in back)
    # Search all turns using the outline. Photometric registration assumes the
    # same visible surface, which is only true *within* each set of four.
    f = min(1., 200 / max(*a.shape, *b.shape))
    masks = [cv2.resize(v, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) > .5 for v in (a, b)]
    flat = [np.ones_like(m, np.float32) for m in masks]
    match = rigid_search(flat, masks)[1]

    def full(result):
        return (_pixels(masks[1].shape, b.shape) @ np.vstack([result["affine"], [0, 0, 1]]) @
                _pixels(a.shape, masks[0].shape))

    def place(v, matrix):
        return cv2.warpAffine(v, matrix[:2], a.shape[::-1], flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)

    transform = full(match)
    ambiguous = match["margin"] < .01
    if ambiguous:
        # When an oval fits upside down, prefer matching internal structure.
        # With no distinctive marks, favour the orientation shown at the flip.
        views = [cv2.resize(v, m.shape[::-1], interpolation=cv2.INTER_AREA) + 1
                 for v, m in zip((detail, other), masks)]
        candidates = [match, rigid_search(views, masks)[1], rigid_search(flat, masks, known={1: 0})[1]]

        def score(candidate):
            matrix = full(candidate)
            mask = place(b, matrix)
            core = (a > .95) & (mask > .95)
            corr = 0
            if core.any():
                u, v = detail[core], place(other, matrix)[core]
                u, v = u - u.mean(), v - v.mean()
                corr = (u * v).mean() / max(1e-4, u.std() * v.std())
            return _overlap(a, mask) + .04 * corr + (.002 if candidate["rotation"] == 0 else 0)

        transform = full(max(candidates, key=score))
    # Refine to subpixel precision. Limit eccentricity so unrelated outlines
    # cannot be stretched into a convincing match.
    aligned = place(b, transform)
    try:
        _, delta = cv2.findTransformECC(a, aligned, np.eye(2, 3, dtype=np.float32),
                                       cv2.MOTION_AFFINE if elastic else cv2.MOTION_EUCLIDEAN,
                                       (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 50, 1e-6))
        refined = transform @ np.vstack([delta, [0, 0, 1]])
        candidate = place(b, refined)
        if (np.linalg.norm(delta[:, :2] - np.eye(2)) < .09 and
                _overlap(a, candidate) >= _overlap(a, aligned)):
            transform, aligned = refined, candidate
    except cv2.error:
        pass  # Degenerate silhouettes can still have a usable rigid match.
    iou = _overlap(a, aligned)
    if iou < .85:
        raise LumenError("The two outlines do not match. Check the leaf, flip and scan order.")
    flow = None
    if elastic:
        # Small, smooth corrections only where the local image agrees better.
        x = (a * 170 + detail * 85).astype(np.uint8)
        y = (aligned * 170 + place(other, transform) * 85).astype(np.uint8)
        d = cv2.calcOpticalFlowFarneback(x, y, None, .5, 3, 31, 4, 7, 1.5, 0)
        yy, xx = np.indices(a.shape, dtype=np.float32)
        moved = cv2.remap(y, xx + d[..., 0], yy + d[..., 1], cv2.INTER_LINEAR)
        error = lambda z: cv2.blur(cv2.absdiff(x, z).astype(np.float32), (25, 25))
        gain = error(y) - error(moved)
        d[(gain < .3) | (np.linalg.norm(d, axis=2) > .02 * max(a.shape))] = 0
        d = cv2.GaussianBlur(d, (0, 0), max(4, .012 * max(a.shape)))
        moved = cv2.remap(aligned, xx + d[..., 0], yy + d[..., 1], cv2.INTER_LINEAR)
        if _overlap(a, moved) >= iou - .0001:
            flow = d
            iou = _overlap(a, moved)
    transform[0] *= -1
    transform[0, 2] += b.shape[1] - 1
    return transform, flow, dict(outline_iou=round(iou, 4), ambiguous=ambiguous)


def _orient_normals(normal, mx, my, ratio):
    """Pull slopes back with the local Jacobian. Image y points down, GL green up."""
    # One extra row on each side keeps central differences continuous across bands.
    for top in range(0, len(mx), _BAND_ROWS):
        lo = max(0, top - 1)
        rows = slice(lo, top + _BAND_ROWS + 1)
        core = slice(top - lo, top - lo + _BAND_ROWS)
        v = normal[top:top + _BAND_ROWS]
        x, y = v[..., 0].copy(), -v[..., 1]
        for axis, sign in ((0, 1), (1, -1)):
            dx = np.gradient(mx[rows], axis=1 - axis)[core]
            dy = np.gradient(my[rows], axis=1 - axis)[core]
            v[..., axis] = sign * (dx * x + dy * y) * ratio
        v /= np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)


class FacePair:
    """Keep only a mask and a reduced reference while solving the second side."""
    alpha = None

    def align(self, maps, dpi, elastic, warn):
        alpha = maps["alpha"]
        if self.alpha is None:
            self.alpha, self.dpi = alpha, dpi
            self.scale = min(1., 900 / max(alpha.shape))
            self.front = _view(alpha, maps["albedo"], self.scale)
            return
        ratio = np.sqrt(self.alpha.sum(dtype=np.float64) / alpha.sum(dtype=np.float64))
        if abs(ratio * dpi / self.dpi - 1) > .15:
            raise LumenError("The two sides differ in size. Check the leaf and scan resolution.")
        scale = self.scale * ratio
        if scale * max(alpha.shape) > 1400:
            raise LumenError("The two outlines are too different. Check that both sides show the same leaf.")
        back = _view(alpha, maps["albedo"], scale)
        matrix, flow, self.stats = _fit(self.front, back, elastic)
        if self.stats["outline_iou"] < .97:
            warn("The outlines differ. Check the edges and veins before using the maps.")
        if self.stats["ambiguous"]:
            warn("The outline fits more than one turn. Check that the stems and veins line up.")
        shape = self.alpha.shape
        matrix = _pixels(back[0].shape, alpha.shape) @ matrix @ _pixels(shape, self.front[0].shape)
        if flow is not None:
            flow *= np.array(shape[::-1]) / self.front[0].shape[::-1]
        warp = Warp(matrix[:2], flow, shape)
        # Retain one shared sampling grid. Keep temporary displacement arrays
        # bounded even when a high-DPI scan covers the whole bed.
        mx, my = np.empty(shape, np.float32), np.empty(shape, np.float32)
        for y in range(0, shape[0], _BAND_ROWS):
            stop = min(y + _BAND_ROWS, shape[0])
            mx[y:stop], my[y:stop] = sample_map(warp, shape, rows=(y, stop))
        for key in maps:
            if key == "alpha":
                maps[key] = self.alpha
                continue
            src = maps[key]
            if key == "backlit":
                # Continue thin tissue into small gaps between the outlines.
                # Sampling black background here would create a false dark rim.
                src = np.where(alpha > 0, src, TISSUE)
            v = cv2.remap(src, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            if key == "normal":
                _orient_normals(v, mx, my, self.dpi / dpi)
                v[self.alpha == 0] = (0, 0, 1)
            elif key in ("height_mm", "backlit"):
                v[self.alpha == 0] = 0
            maps[key] = v
