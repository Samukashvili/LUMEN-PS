"""Transfer functions between 8/16-bit sRGB scans and linear light."""
from __future__ import annotations

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def srgb_decode(s):
    s = np.asarray(s, np.float32)
    return np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4).astype(np.float32)


def srgb_encode(x):
    x = np.clip(np.asarray(x, np.float32), 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055).astype(np.float32)


LUT8 = srgb_decode(np.arange(256) / 255.0)
LUT16 = srgb_decode(np.arange(65536) / 65535.0)


def to_linear(img):
    """uint8/uint16 sRGB -> linear float32."""
    if img.dtype == np.uint8:
        return LUT8[img]
    if img.dtype == np.uint16:
        return LUT16[img]
    raise TypeError(f"unsupported pixel type {img.dtype}")


def luminance(rgb):
    return rgb @ LUMA
