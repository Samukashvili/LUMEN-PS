"""The cut-out: a smooth edge at the right place, thin parts kept, no lid left over."""
import types

import cv2
import numpy as np

from lumenps.pipeline import Pipeline, onto_edge, smooth_edge

MM = 1200 / 25.4


def coverage(inside, size, n=8):
    """True share of every pixel covered by a shape given as a function of x and y."""
    t = (np.arange(size * n) + 0.5) / n - 0.5
    big = inside(*np.meshgrid(t, t)).astype(np.float32)
    return big.reshape(size, n, size, n).mean((1, 3))


def edge_wobble(alpha, distance):
    """How far the half-covered line strays from the true edge, in pixels."""
    y, x = np.nonzero((alpha[:, :-1] > 0.5) != (alpha[:, 1:] > 0.5))
    a, b = alpha[y, x], alpha[y, x + 1]
    return np.abs(distance(x + (0.5 - a) / (b - a), y.astype(float)))


def scanned(true, noise=0.06, seed=0):
    soft = cv2.GaussianBlur(true, (0, 0), 0.8)
    share = np.clip(soft + np.random.default_rng(seed).normal(0, noise, true.shape), 0, 1).astype(np.float32)
    return share > 0.5, share


def test_edges_are_smooth_and_in_place():
    cx, cy, r = 100.3, 99.6, 70.4
    slope = 0.13
    shapes = {
        "disc": (lambda x, y: np.hypot(x - cx, y - cy) < r, lambda x, y: np.hypot(x - cx, y - cy) - r),
        "line": (lambda x, y: x + slope * y < 110, lambda x, y: (x + slope * y - 110) / np.hypot(1, slope)),
    }
    for name, (inside, distance) in shapes.items():
        true = coverage(inside, 200)
        solid, share = scanned(true)
        new = smooth_edge(solid, share, solid, 0.05 * MM)
        old = cv2.GaussianBlur(solid.astype(np.float32), (0, 0), 0.7)
        w = edge_wobble(new, distance)
        assert w.mean() < 0.08 and w.max() < 0.4, name            # a hundredth of a millimetre at most
        assert w.mean() < 0.4 * edge_wobble(old, distance).mean(), name
        assert abs(new.sum() - true.sum()) / 440 < 0.1, name      # neither wider nor narrower
        assert new[90:110, 60:85].min() == 1, name


def test_thin_hair_survives():
    solid = np.zeros((120, 200), bool)
    solid[30:90, 20:80] = True
    solid[59:61, 80:170] = True                                    # two pixels wide
    a = smooth_edge(solid, solid.astype(np.float32), solid, 0.05 * MM)
    assert (a[58:62, 90:165].max(0) > 0.5).all()
    assert a[:20].max() == 0 and a[35:85, 25:75].min() == 1


def cut(lit, agreed):
    me = Pipeline.__new__(Pipeline)
    me._agreed, me.opt, me.log = agreed.astype(np.float32), types.SimpleNamespace(holes=False), lambda s: None
    return me.cut_out(lit, lit.shape[:2], 1200.0)


def test_lid_in_a_wide_shadow_is_not_kept_but_white_parts_are():
    lit = np.ones((900, 1100, 3), np.float32) * 0.99
    leaf = np.zeros(lit.shape[:2], bool)
    leaf[150:750, 150:950] = True
    lit[leaf] = (0.10, 0.25, 0.08)
    inner_white = np.s_[380:520, 450:650]
    lit[inner_white] = 0.99                                        # a white spot in the middle
    rough = leaf.copy()
    rough[750:750 + int(2.4 * MM), 350:750] = True                 # shadow taken for subject
    a = cut(lit, rough)
    assert a[760:, :].max() == 0
    assert a[inner_white].min() == 1
    assert abs((a > 0.5).sum() - leaf.sum()) < 0.002 * leaf.sum()


def test_edge_pixels_get_the_slope_beside_them():
    inside = np.zeros((40, 40), bool)
    inside[:, :20] = True
    alpha = inside.astype(np.float32)
    alpha[:, 20] = 0.4
    v = onto_edge(np.where(inside, 0.3, 0).astype(np.float32), inside, alpha)
    assert np.allclose(v[:, 20], 0.3, atol=1e-3) and v[:, 21:].max() == 0
