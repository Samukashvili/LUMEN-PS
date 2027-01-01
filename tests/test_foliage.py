import cv2
import numpy as np
import pytest

from lumenps.config import Options
from lumenps.errors import LumenError
from lumenps.foliage import TISSUE, backlight
from lumenps.pipeline import Pipeline, run_pipeline
from lumenps.sides import FacePair, _orient_normals
from synthetic import leaf_scene


def test_backlight_prefers_veins_of_either_polarity_over_flat_tissue():
    assert not Options().backlit
    alpha = np.zeros((200, 240), np.float32)
    alpha[10:-10, 10:-10] = 1
    color = np.full((*alpha.shape, 3), .15, np.float32)
    color[:, 160:166] = .35
    z = np.zeros_like(alpha)
    z[:, 60:66] = .12
    for height in (z, -z):
        mask = backlight(color, height, alpha, 600)
        assert not mask[alpha == 0].any()
        assert np.isfinite(mask).all() and 0 <= mask.min() <= mask.max() <= 1
        flat = mask[100, 115]
        assert flat > .75
        assert mask[100, 63] < flat - .35
        assert mask[100, 163] < flat - .20
        assert mask[100, 11] == flat  # no dark line around the silhouette


@pytest.mark.parametrize("dpi", [300, 600, 1200])
def test_flat_leaf_has_no_false_veins_at_cutout_or_holes(dpi):
    alpha = np.zeros((303, 431), np.float32)
    cv2.ellipse(alpha, (207, 155), (170, 102), 19, 0, 360, 1, -1)
    cv2.circle(alpha, (254, 166), 18, 0, -1)
    colour = np.where(alpha[..., None] > 0, np.float32([.08, .21, .03]), 1.)
    mask = backlight(colour, .55 * alpha, alpha, dpi)
    assert not mask[alpha == 0].any()
    assert np.ptp(mask[alpha > 0]) < .001
    assert mask[155, 207] > .75


def test_one_midrib_has_no_dark_echoes_and_a_pigment_boundary_is_not_a_vein():
    alpha = np.ones((220, 420), np.float32)
    colour = np.full((*alpha.shape, 3), .12, np.float32)
    colour[:, 105:] = .35
    x = np.indices(alpha.shape, dtype=np.float32)[1] - 210
    ridge = .08 * np.exp(-.5 * (x / 9)**2)
    for z in (ridge, -ridge):
        row = backlight(colour, z, alpha, 600)[110]
        assert row[210] < .4
        assert row[85:125].min() > .8
        assert row[np.abs(x[110]) > 22].min() > .8


@pytest.mark.parametrize("turn", [0, 1, 2, 3])
def test_back_maps_and_normal_components_follow_the_same_transform(turn):
    leaf = leaf_scene((410, 310))
    pair = FacePair()
    front = dict(alpha=leaf.mask.astype(np.float32), albedo=leaf.albedo)
    pair.align(front, 600, False, pytest.fail)
    flip = lambda v: np.rot90(v[:, ::-1], turn).copy()
    normal = flip(leaf.normal)
    x, y = -normal[..., 0].copy(), normal[..., 1].copy()
    for _ in range(turn):
        x, y = -y, x
    normal[..., 0], normal[..., 1] = x, y
    back = dict(alpha=flip(front["alpha"]), albedo=flip(leaf.albedo) * .75,
                normal=normal, height_mm=flip(leaf.height))
    pair.align(back, 600, False, pytest.fail)
    assert pair.stats["outline_iou"] > .99
    assert np.array_equal(back["alpha"], front["alpha"])
    assert np.mean(np.abs(back["height_mm"][leaf.mask] - leaf.height[leaf.mask])) < .05
    assert np.mean(np.abs(back["normal"][leaf.mask] - leaf.normal[leaf.mask])) < .01
    assert np.mean(np.abs(back["albedo"] - leaf.albedo * .75)) < .005


def test_curved_normal_transform_has_no_band_seams():
    # Non-constant Jacobian, including the final single-row band.
    y, x = np.indices((513, 180), dtype=np.float32)
    mx = 180 - x + .3 * np.sin(y * .7)
    my = y + .2 * np.cos(x * .45 + y * .9)
    v = leaf_scene(y.shape).normal
    dy, dx = np.gradient(mx)
    ey, ex = np.gradient(my)
    expected = np.dstack([dx * v[..., 0] - ex * v[..., 1],
                          ey * v[..., 1] - dy * v[..., 0], v[..., 2]])
    expected /= np.linalg.norm(expected, axis=2, keepdims=True)
    _orient_normals(v, mx, my, 1.)
    np.testing.assert_allclose(v, expected, atol=1e-6)


def test_backlight_does_not_copy_black_background_into_the_shared_outline():
    leaf = leaf_scene((310, 230))
    pair = FacePair()
    a = leaf.mask.astype(np.float32)
    pair.align(dict(alpha=a, albedo=leaf.albedo), 600, False, pytest.fail)
    b = a[:, ::-1].copy()
    cv2.circle(b, (115, 148), 9, 0, -1)
    back = dict(alpha=b, albedo=leaf.albedo[:, ::-1].copy(), backlit=b * TISSUE)
    pair.align(back, 600, False, pytest.fail)
    np.testing.assert_allclose(back["backlit"], TISSUE * a, atol=1e-6)


def test_back_error_uses_the_number_on_the_scan_screen(tmp_path):
    path = tmp_path / "empty.png"
    cv2.imwrite(str(path), np.full((400, 500, 3), 245, np.uint8))
    pair = FacePair()
    pair.alpha = np.ones((400, 500), np.float32)
    with pytest.raises(LumenError, match="Nothing.*scan 5"):
        Pipeline([path] * 4, tmp_path, pair=pair).run()


def test_require_a_complete_pair_and_matching_outlines(tmp_path):
    with pytest.raises(LumenError, match="four front"):
        run_pipeline(["a"] * 4, tmp_path, double_sided=True)
    leaf = leaf_scene((400, 300))
    pair = FacePair()
    pair.align(dict(alpha=leaf.mask.astype(np.float32), albedo=leaf.albedo), 600, True, pytest.fail)
    other = np.zeros_like(leaf.mask, np.float32)
    other[40:360, 40:260] = 1
    with pytest.raises(LumenError, match="outlines"):
        pair.align(dict(alpha=other, albedo=leaf.albedo), 600, True, pytest.fail)


def test_symmetric_outline_uses_detail_to_resolve_half_turn():
    leaf = leaf_scene((360, 260))
    alpha = np.zeros_like(leaf.mask, np.float32)
    cv2.ellipse(alpha, (130, 180), (100, 160), 0, 0, 360, 1, -1)
    pair = FacePair()
    pair.align(dict(alpha=alpha, albedo=leaf.albedo), 600, True, pytest.fail)
    back = dict(alpha=alpha[::-1].copy(), albedo=leaf.albedo[::-1].copy())
    warnings = []
    pair.align(back, 600, True, warnings.append)
    assert warnings and pair.stats["ambiguous"]
    assert np.mean(np.abs(back["albedo"] - leaf.albedo)) < .004


def test_follow_bending_improves_internal_alignment_after_a_flip():
    leaf = leaf_scene((640, 440))
    y, x = np.indices(leaf.mask.shape, dtype=np.float32)

    def bend(v):
        mx = x + 5 * np.sin(y / 88) * np.sin(x / 140)
        my = y + 2 * np.cos(x / 60)
        return cv2.remap(v, mx, my, cv2.INTER_LINEAR)[:, ::-1].copy()

    def error(elastic):
        pair = FacePair()
        front = dict(alpha=leaf.mask.astype(np.float32), albedo=leaf.albedo)
        back = dict(alpha=bend(front["alpha"]), albedo=bend(leaf.albedo) * 1.4)
        pair.align(front, 1200, elastic, pytest.fail)
        pair.align(back, 1200, elastic, pytest.fail)
        return np.mean(np.abs(leaf.albedo[leaf.mask] - back["albedo"][leaf.mask] / 1.4))

    assert error(True) < .5 * error(False)
