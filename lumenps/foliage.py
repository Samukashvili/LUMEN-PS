"""Relative transmission for foliage, estimated from linear colour and relief."""
import cv2
import numpy as np

from .color import luminance

TISSUE = .86


def _ridges(image, sigma, floor, mask, support):
    """Strong curvature across a line, little along it. Either polarity counts."""
    # A cut-out sets the height to zero outside the leaf. Exclude that step
    # from the blur, including at holes, so it cannot become a false vein.
    smooth = cv2.GaussianBlur(image * mask, (0, 0), sigma) / np.maximum(support, 1e-6)

    def derivative(x, y):
        return cv2.Sobel(smooth, cv2.CV_32F, x, y, scale=sigma**2 / 4)

    xx, yy = derivative(2, 0), derivative(0, 2)
    trace = xx + yy
    gap = np.hypot(xx - yy, 2 * derivative(1, 1))
    # Difference of absolute Hessian eigenvalues suppresses spots and saddles.
    line = np.minimum(np.abs(trace), gap)
    valid = support > .98
    line[~valid] = 0
    sample = line[::3, ::3][valid[::3, ::3]]
    noise = max(floor, float(np.median(sample)) * 3) if sample.size else floor
    # Curvature also peaks on both shoulders of a vein and at a colour
    # boundary. Require a local peak or trough with the matching polarity.
    k = 2 * int(np.ceil(1.75 * sigma)) + 1
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    bright = cv2.morphologyEx(smooth, cv2.MORPH_TOPHAT, disk)
    dark = cv2.morphologyEx(smooth, cv2.MORPH_BLACKHAT, disk)
    line = np.minimum(line, np.where(trace < 0, bright, dark))
    signal = np.maximum(line - noise, 0)
    return signal / (signal + 3 * noise)


def backlight(albedo, height_mm, alpha, dpi):
    """A 0..1 shader weight. A scanner cannot measure transmitted light directly."""
    shape = alpha.shape[::-1]
    vein = np.zeros_like(alpha, dtype=np.float32)
    # Look for fine veins through broad midribs at the same physical widths at
    # every DPI. Reduce large kernels and high resolution scans together.
    for mm in (0.06, 0.16, 0.42):
        radius = max(0.9, mm * dpi / 25.4)
        scale = min(1., 2.5 / radius, 3000 / max(shape))
        size = tuple(max(1, round(v * scale)) for v in shape)
        sigma = max(0.8, radius * scale)
        def small(v):
            return cv2.resize(v, size, interpolation=cv2.INTER_AREA)
        # Only full-coverage samples survive area reduction without mixing in
        # background. Both cues use the same blur weights.
        mask = (small(alpha) > .9999).astype(np.float32)
        support = cv2.GaussianBlur(mask, (0, 0), sigma)
        # Height can show a groove on the upper face and a ridge underneath.
        relief = _ridges(small(height_mm), sigma, 0.0015, mask, support)
        tone = _ridges(np.log(luminance(small(albedo)) + 0.005), sigma, 0.012, mask, support)
        strength = np.minimum(1, 0.9 * relief + 0.55 * tone)
        np.maximum(vein, cv2.resize(strength, shape), out=vein)
    return np.where(alpha > 0, TISSUE - 0.78 * vein, 0).astype(np.float32)
