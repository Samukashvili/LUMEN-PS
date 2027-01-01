"""The maps must match surfaces whose true shape is known."""
import json
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from conftest import blank, write_png
from truth import compare, read

from lumenps.atlas import pack
from lumenps.config import Options
from lumenps.errors import Cancelled, LumenError
from lumenps.pipeline import run_pipeline
from synthetic import Scene, leaf_scene, render_scans, texture_scene


EIGHTHS = tuple(range(0, 360, 45))


def build(tmp_path, scans, options=None, dpis=None, name="out", **kw):
    files = [write_png(tmp_path / f"s{i}.png", s) for i, s in enumerate(scans)]
    return run_pipeline(files, tmp_path / name, options or Options(), list(dpis or [1200] * len(files)), **kw)


@pytest.fixture(scope="module")
def built(leaf_files, tmp_path_factory):
    out = tmp_path_factory.mktemp("built")
    return run_pipeline(leaf_files, out, Options(), [1200] * 4), out


def test_normals_height_and_colour_match_the_truth(built, leaf):
    r = compare(built[1], leaf.scene)
    assert r["match"] > 0.95
    assert r["normal_deg"] < 1.5 and r["normal_p95"] < 5
    assert r["height_corr"] > 0.95                       # also proves bumps are up, not down
    assert r["albedo_log"] < 0.03


def test_outline_excludes_the_cast_shadow(built, leaf):
    r = compare(built[1], leaf.scene)
    assert abs(r["edge_px"]) < 1.0 and r["stray"] < 1.5      # 1 px is 0.02 mm


def test_real_holes_are_cut_out_only_on_request(tmp_path):
    scene = leaf_scene((760, 560), seed=4)
    yy, xx = np.mgrid[:760, :560]
    for cy, cx in ((250, 200), (480, 350)):
        scene.mask &= (yy - cy) ** 2 + (xx - cx) ** 2 > 28 ** 2
    ss = render_scans(scene, seed=6)
    build(tmp_path, ss.scans, options=Options(holes=True))
    q = compare(tmp_path / "out", scene)
    assert abs(q["edge_px"]) < 1.5 and q["stray"] < 2 and q["normal_deg"] < 1.5
    build(tmp_path, ss.scans, name="solid")
    assert compare(tmp_path / "solid", scene)["stray"] > q["stray"] + 1


def test_packing_never_overlaps_and_rejects_what_cannot_fit():
    rng = np.random.default_rng(1)
    for _ in range(40):
        sizes = [tuple(int(v) for v in rng.integers(10, 400, 2)) for _ in range(rng.integers(2, 20))]
        spots = pack(sizes, 1200)
        if spots:
            used = np.zeros((1200, 1200), int)
            for (x, y), (w, h) in zip(spots, sizes):
                assert x + w <= 1200 and y + h <= 1200
                used[y:y + h, x:x + w] += 1
            assert used.max() == 1
    assert pack([(700, 700), (700, 700)], 1200) is None


def test_turns_are_measured_not_assumed(built, leaf):
    got = built[0]["subjects"][0]["turns"]
    for k in range(4):
        m = leaf.maps[k].astype("f8")                    # where scan k shows each scene point
        gx = (m[:, -1] - m[:, 0]).mean(0)
        turn = np.degrees(np.arctan2(gx[1], gx[0]))
        assert abs((got[k] + turn + 180) % 360 - 180) < 0.4 or abs((got[k] - turn + 180) % 360 - 180) < 0.4


def test_dx_map_is_gl_with_green_flipped(built):
    gl, dx = read(built[1] / "normal_gl.png"), read(built[1] / "normal_dx.png")
    assert np.array_equal(gl[..., 0], dx[..., 0]) and np.array_equal(gl[..., 2], dx[..., 2])
    assert np.abs(gl[..., 1].astype(int) + dx[..., 1] - 65535).max() <= 1


def test_every_listed_file_exists_and_sizes_agree(built):
    s = built[0]["subjects"][0]
    for f in s["files"]:
        img = read(built[1] / f)
        assert img.shape[:2] == (s["height"], s["width"]), f
    json.loads((built[1] / "result.json").read_text(encoding="utf-8"))


def test_normal_and_height_maps_agree_with_each_other(built):
    out, s = built[1], built[0]["subjects"][0]
    z = cv2.imdecode(np.fromfile(str(out / "height_mm.tif"), np.uint8), cv2.IMREAD_UNCHANGED) * s["dpi"] / 25.4
    n = read(out / "normal_gl.png")[..., ::-1].astype("f4") / 65535 * 2 - 1
    m = cv2.erode((read(out / "alpha.png") > 250).astype("u1"), np.ones((41, 41))) > 0
    blur = lambda v: cv2.GaussianBlur(v.astype("f4"), (0, 0), 2)
    zy, zx = np.gradient(z)
    slope = lambda i: blur(-n[..., i] / np.maximum(n[..., 2], .05))
    assert np.corrcoef(blur(zx)[m], slope(0)[m])[0, 1] > 0.95
    assert np.corrcoef(blur(-zy)[m], slope(1)[m])[0, 1] > 0.95    # y is up in a GL map


def test_turning_the_other_way_works(tmp_path):
    ss = render_scans(leaf_scene((760, 560), seed=5), turns=(0, 270, 180, 90), seed=3)
    build(tmp_path, ss.scans)
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 1.5


@pytest.mark.parametrize("edge", ["top", "left", "right"])
def test_lamp_on_any_other_edge_is_detected(tmp_path, edge):
    ss = render_scans(leaf_scene((760, 560), seed=7), lamp=edge, seed=4)
    r = build(tmp_path, ss.scans)
    assert (r["lamp"]["side"], r["lamp"]["mode"], r["lamp"]["confidence"]) == (edge, "auto", 1.0)
    q = compare(tmp_path / "out", ss.scene)
    assert q["normal_deg"] < 1.5 and q["height_corr"] > 0.95


def flipped(folder, axis):
    """Normals of a result with the picture, and so the surface, mirrored back."""
    n = read(folder / "normal_gl.png")[..., ::-1].astype("f4") / 65535 * 2 - 1
    n, a = np.flip(n, axis).copy(), np.flip(read(folder / "alpha.png"), axis)
    n[..., 1 - axis] *= -1
    return n, a


def test_a_mirrored_scanner_gives_the_mirrored_surface(tmp_path, built, leaf):
    """Scans flipped top to bottom are what a scanner with its lamp on the other side records."""
    r = build(tmp_path, [s[::-1].copy() for s in leaf.scans])
    assert built[0]["lamp"]["side"] == "bottom" and r["lamp"]["side"] == "top"
    n, a = flipped(tmp_path / "out", 0)
    n0 = read(built[1] / "normal_gl.png")[..., ::-1].astype("f4") / 65535 * 2 - 1
    h, w = min(n.shape[0], n0.shape[0]), min(n.shape[1], n0.shape[1])
    soft = lambda v: cv2.GaussianBlur(v[:h, :w], (0, 0), 3)
    m = cv2.erode((np.minimum(a[:h, :w], read(built[1] / "alpha.png")[:h, :w]) > 250).astype("u1"), np.ones((41, 41))) > 0
    for i in (0, 1):
        assert np.corrcoef(soft(n)[..., i][m], soft(n0)[..., i][m])[0, 1] > 0.98


def test_a_skewed_lamp_is_measured(tmp_path):
    ss = render_scans(leaf_scene((760, 560), seed=7), lamp=264.0, seed=4)
    r = build(tmp_path, ss.scans)
    assert r["lamp"]["side"] == "bottom" and r["lamp"]["skew"] == pytest.approx(-6, abs=0.8)
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 1


def test_without_any_shadow_the_side_seen_before_is_used_and_said(tmp_path):
    ss = render_scans(leaf_scene((760, 560), seed=7), lamp="top", seed=4, shadow=False)
    r = build(tmp_path, ss.scans, usual_lamp="top")
    assert (r["lamp"]["side"], r["lamp"]["mode"]) == ("top", "usual")
    assert any("earlier scans" in w for w in r["warnings"])
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 1.5


def test_a_wrong_lamp_setting_is_pointed_out(tmp_path, leaf):
    r = build(tmp_path, leaf.scans, options=Options(lamp_side="top"))
    assert r["lamp"]["side"] == "top" and any("point to bottom" in w for w in r["warnings"])


def test_eight_scans_beat_four(tmp_path):
    scene = leaf_scene((760, 560), seed=7)
    ss = render_scans(scene, turns=EIGHTHS, seed=4, gloss=0.05, noise=0.008)
    r = build(tmp_path, ss.scans, name="eight")
    build(tmp_path, ss.scans[::2], name="four")
    eight, four = compare(tmp_path / "eight", scene), compare(tmp_path / "four", scene)
    assert r["scans"] == 8 and r["subjects"][0]["quality"] == "good" and len(r["subjects"][0]["turns"]) == 8
    assert eight["normal_deg"] < 0.8 * four["normal_deg"] and eight["normal_p95"] < 0.8 * four["normal_p95"]
    assert abs(eight["edge_px"]) < 1 and eight["height_corr"] > 0.99


def test_eight_scans_in_any_order(tmp_path):
    """Four quarter turns first, then the four in between, as when a session is extended."""
    ss = render_scans(leaf_scene((760, 560), seed=6), turns=(0, 90, 180, 270, 45, 135, 225, 315), seed=9)
    build(tmp_path, ss.scans)
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 1


def test_eight_scans_with_a_repeated_angle_are_built_with_a_warning(tmp_path):
    ss = render_scans(leaf_scene((560, 420), seed=2), turns=(0, 45, 90, 135, 135, 225, 270, 315), seed=5)
    r = build(tmp_path, ss.scans)
    assert any("Scans 4 and 5 seem to show the subject at the same angle" in w for w in r["warnings"])
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 2


def test_three_spoiled_scans_of_eight_are_left_out():
    """Glare in one scan and shadow in two neighbours, on a slope that is known."""
    from lumenps.solve import design, solve
    az = 270 - np.arange(8) * 45.0
    x = np.array([0.4, 0.4 * 0.2, -0.4 * 0.1])
    stack = np.repeat((design(az) @ x)[:, None, None], 50, 2).astype("f4")
    stack += np.random.default_rng(0).normal(0, 0.002, stack.shape).astype("f4")
    stack[1] += 0.2
    s = solve(stack, az)
    assert np.abs(s["a"] - 0.2).max() < 0.03 and np.abs(s["b"] + 0.1).max() < 0.03
    stack[1] -= 0.2
    stack[4:7] *= 0.6
    s = solve(stack, az)
    assert np.abs(s["a"] - 0.2).max() < 0.03 and np.abs(s["b"] + 0.1).max() < 0.03
    assert (s["weights"][4:7] < 0.1).all() and (s["weights"][[0, 1, 2, 3, 7]] > 0.9).all()


@pytest.mark.parametrize("n", [3, 5, 9])
def test_other_numbers_of_scans_are_refused(tmp_path, leaf, n):
    with pytest.raises(LumenError, match="Four scans"):
        build(tmp_path, (leaf.scans * 3)[:n])


def test_printed_colour_is_not_mistaken_for_relief(tmp_path):
    scene = texture_scene((620, 760))
    scene.height[:] = 0                                  # a perfectly flat print
    ss = render_scans(scene, seed=8, bend_px=0)
    build(tmp_path, ss.scans)
    n = read(tmp_path / "out" / "normal_gl.png")[..., ::-1].astype("f4") / 65535 * 2 - 1
    m = cv2.erode((read(tmp_path / "out" / "alpha.png") > 250).astype("u1"), np.ones((41, 41))) > 0
    assert np.degrees(np.arccos(np.clip(n[..., 2][m], -1, 1))).mean() < 1.5


def test_scans_at_different_resolutions(tmp_path):
    ss = render_scans(leaf_scene((760, 560), seed=2), seed=5)
    ss.scans[2] = cv2.resize(ss.scans[2], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    r = build(tmp_path, ss.scans, dpis=(1200, 1200, 600, 1200))
    assert r["subjects"][0]["dpi"] == 600 and "different resolutions" in r["warnings"][0]
    half = lambda v: cv2.resize(v, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    scene = Scene(half(ss.scene.height) / 2, half(ss.scene.albedo), half(ss.scene.mask.astype("f4")) > .5)
    q = compare(tmp_path / "out", scene)
    assert q["normal_deg"] < 1.5 and q["height_corr"] > 0.95


def test_several_subjects_are_paired_and_kept_apart(tmp_path):
    a = render_scans(leaf_scene((520, 380), seed=2), seed=1, shadow=False, drift=0, gain_spread=0)
    b = render_scans(leaf_scene((420, 380), seed=9), seed=2, shadow=False, drift=0, gain_spread=0)
    scans = []
    for i, (p, q) in enumerate(zip(a.scans, b.scans)):
        first, second = (p, q) if i % 2 == 0 else (q, p)     # they swap places on the glass
        h = max(first.shape[0], second.shape[0])
        fit = lambda s: cv2.copyMakeBorder(s, 0, h - s.shape[0], 0, 0, cv2.BORDER_REPLICATE)
        gap = np.full((h, 120, 3), 247, np.uint8)
        scans.append(np.hstack([fit(first), gap, fit(second)]))
    r = build(tmp_path, scans, options=Options(atlas="2048", backlit=True))
    assert [s["folder"] for s in r["subjects"]] == ["subject_01", "subject_02"]
    for folder, ss in zip(("subject_01", "subject_02"), (a, b)):
        q = compare(tmp_path / "out" / folder, ss.scene)
        assert q["match"] > 0.9 and q["normal_deg"] < 2.5
    sheet, at = r["atlas"], tmp_path / "out" / "atlas"
    assert "backlit.png" in sheet["files"]
    assert (sheet["width"], sheet["height"]) == (2048, 2048) and sheet["dpi"] <= r["subjects"][0]["dpi"]
    alpha, normal = read(at / "alpha.png"), read(at / "normal_gl.png")
    transmission = read(at / "backlit.png")
    assert transmission.shape == alpha.shape and not transmission[alpha == 0].any()
    height = cv2.imdecode(np.fromfile(str(at / "height_mm.tif"), np.uint8), cv2.IMREAD_UNCHANGED)
    outside = np.ones(alpha.shape, bool)
    for place, s in zip(sheet["places"], r["subjects"]):
        x, y, w, h = (place[k] for k in ("x", "y", "width", "height"))
        box = (slice(y, y + h), slice(x, x + w))
        assert outside[box].all()                          # subjects never overlap
        outside[box] = False
        own = read(tmp_path / "out" / place["subject"] / "alpha.png")
        k = sheet["dpi"] / s["dpi"]
        assert (alpha[box] > 127).sum() == pytest.approx((own > 127).sum() * k * k, rel=0.01)
        assert np.ptp(height[box]) == pytest.approx(s["height_range_mm"], rel=0.05)
    assert alpha[outside].max() == 0
    assert np.abs(normal[outside].astype(int) - [65535, 32768, 32768]).max() <= 1


@pytest.mark.parametrize("turns", [(0, 90, 270, 180), (0, 72, 196, 289)])
def test_any_order_and_careless_turns(tmp_path, turns):
    ss = render_scans(leaf_scene((760, 560), seed=6), turns=turns, seed=9)
    r = build(tmp_path, ss.scans)["subjects"][0]
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 2
    assert r["alignment"]["median_px"] < 0.1 and r["quality"] == "good"   # and it knows so


def test_a_crumb_in_one_scan_is_ignored(tmp_path):
    scene = leaf_scene((760, 560), seed=9)
    ss = render_scans(scene, seed=9)
    scans = [s.copy() for s in ss.scans]
    wide = [np.concatenate([s, np.repeat(s[:, -1:], 500, 1)], 1) for s in scans]
    cv2.circle(wide[1], (wide[1].shape[1] - 200, 300), 90, (60, 50, 40), -1)
    r = build(tmp_path, wide)
    assert len(r["subjects"]) == 1 and r["subjects"][0]["quality"] == "good"
    assert compare(tmp_path / "out", scene)["normal_deg"] < 1.5


def test_vivid_colour_that_maxes_out_a_channel_keeps_its_relief(tmp_path):
    scene = leaf_scene((760, 560), seed=11)                  # a yellow petal: red and green overflow
    grey = scene.albedo.mean(-1, keepdims=True)
    scene.albedo = np.clip(grey / np.median(grey) * np.float32([1.08, 1.02, 0.10]), 0.02, 1.15)
    ss = render_scans(scene, seed=11)
    core = cv2.erode(scene.mask.astype(np.uint8), np.ones((9, 9))) > 0
    assert (ss.scans[0][70:-70, 70:-70][core][:, 0] >= 254).mean() > 0.4
    notes = build(tmp_path, ss.scans)["warnings"]
    assert any("red and green" in n for n in notes)
    r = compare(tmp_path / "out", scene)
    assert r["normal_deg"] < 1.5 and r["height_corr"] > 0.95


@pytest.mark.parametrize("over, said", [((0,), "Scan 1 may show"), ((2,), "Scan 3 may show"),
                                        ((1, 3), "Scans 2 and 4 may show")])
def test_a_subject_turned_over_is_pointed_out(tmp_path, leaf, over, said):
    scans = [s[:, ::-1].copy() if i in over else s for i, s in enumerate(leaf.scans)]
    try:
        r = build(tmp_path, scans)
        told = " ".join(r["warnings"])
        assert r["subjects"][0]["quality"] == "poor"
    except LumenError as e:                                # nothing at all could be lined up
        told = str(e)
    assert said in told or f"Scan {over[0] + 1} may show the other side" in told


def test_the_same_scan_twice_is_pointed_out(tmp_path, leaf):
    r = build(tmp_path, [leaf.scans[0], leaf.scans[1], leaf.scans[1], leaf.scans[3]])
    assert any("same image" in w for w in r["warnings"])
    assert r["subjects"][0]["quality"] != "good"           # three angles leave nothing to check with


def test_same_angle_twice_is_built_with_a_warning(tmp_path):
    ss = render_scans(leaf_scene((760, 560), seed=2), turns=(0, 90, 90, 270), seed=5)
    r = build(tmp_path, ss.scans)
    assert any("Scans 2 and 3 seem to show the subject at the same angle" in w for w in r["warnings"])
    assert compare(tmp_path / "out", ss.scene)["normal_deg"] < 4


def test_two_angles_are_too_few(tmp_path):
    ss = render_scans(leaf_scene((560, 420), seed=2), turns=(0, 90, 90, 0), seed=5)
    with pytest.raises(LumenError, match="fewer than three"):
        build(tmp_path, ss.scans)


def test_empty_glass_is_refused(tmp_path, leaf):
    with pytest.raises(LumenError, match="Nothing was found"):
        build(tmp_path, [leaf.scans[0], leaf.scans[1], blank(), leaf.scans[3]])


def test_cancel_stops_the_work(tmp_path, leaf):
    calls = []

    def check():
        calls.append(1)
        if len(calls) > 4:
            raise Cancelled()
    with pytest.raises(Cancelled):
        build(tmp_path, leaf.scans, check=check)


def test_one_bad_subject_is_explained_and_the_rest_keep_their_numbers(tmp_path):
    """Leaf 1 only ever lies at two angles; leaf 2 runs off the edge of scan 3."""
    a = render_scans(leaf_scene((520, 380), seed=2), seed=1, shadow=False, drift=0, gain_spread=0).scans
    b = render_scans(leaf_scene((420, 380), seed=9), seed=2, shadow=False, drift=0, gain_spread=0).scans
    scans = []
    for i, (p, q) in enumerate(zip(a, b)):
        p = a[(0, 1, 1, 0)[i]]
        h = max(p.shape[0], q.shape[0])
        fit = lambda s: cv2.copyMakeBorder(s, 0, h - s.shape[0], 0, 0, cv2.BORDER_REPLICATE)
        row = np.hstack([fit(p), np.full((h, 120, 3), 247, np.uint8), fit(q)])
        if i == 2:
            dark = np.flatnonzero((row.min(-1) < 170).any(0)).max()
            row = row[:, :dark - 6]
        scans.append(np.ascontiguousarray(row))
    r = build(tmp_path, scans)
    assert [s["folder"] for s in r["subjects"]] == ["subject_02"]
    skipped = next(w for w in r["warnings"] if "Skipped" in w)
    assert skipped.startswith("Subject 1 of 2") and "fewer than three" in skipped
    assert any("touches the edge of scan 3" in w for w in r["warnings"])
    report = (tmp_path / "out" / "report.txt").read_text(encoding="utf-8")
    assert "\nSubject 2: " in report and "\nSubject 1: " not in report


def test_items_turned_one_by_one_pass_the_check_after_scanning(tmp_path):
    from lumenps.checkup import check_scan
    a, b, c = (render_scans(leaf_scene(size, seed=s), seed=s, shadow=False, drift=0, gain_spread=0).scans
               for size, s in (((520, 380), 2), ((420, 380), 9), ((470, 330), 5)))
    paths = []
    for i, items in enumerate(zip(a, b, c)):                 # each turned where it lies
        h = max(s.shape[0] for s in items)
        row = [np.full((h, 120, 3), 247, np.uint8)]
        for s in items:
            row += [cv2.copyMakeBorder(s, 0, h - s.shape[0], 0, 0, cv2.BORDER_REPLICATE), row[0]]
        paths.append(write_png(tmp_path / f"c{i}.png", np.hstack(row)))
    first = (paths[0], 1200)
    for p, turn in zip(paths[1:], (90, 180, 90)):
        r = check_scan(p, 1200, first)
        assert r["ok"] and not r["versus"] and r["subjects"] == 3
        assert abs(abs(r["turn"]) - turn) < 8
    again = check_scan(paths[0], 1200, first)
    assert not again["ok"] and "same angle" in again["versus"][0]


@pytest.mark.parametrize("crop", [False, True], ids=["whole glass", "cropped"])
def test_white_foam_under_a_lid_that_does_not_close(crop):
    """As light as the lid, which itself fades to grey where it stands off the glass."""
    from lumenps.segment import analyse
    rng, dpi = np.random.default_rng(3), 150
    h, w = 1500, 1200
    x, y = np.meshgrid(np.linspace(0, 1, w), np.linspace(0, 1, h))
    lid = 235 - 95 * np.clip(x - 0.35, 0, 1) - 45 * np.clip((x - 0.9) / 0.1, 0, 1) ** 2
    truth = np.zeros((h, w), bool)
    truth[350:1050, 560:900] = True
    foam = 198 + 45 * cv2.GaussianBlur(rng.normal(size=(h, w)), (0, 0), 1.2)
    img = np.where(truth, foam, lid + rng.normal(0, 1, (h, w)))
    img[340:350, 560:900] -= 70                            # the shadow at the far edge
    img = np.repeat(np.clip(img, 0, 255).astype(np.uint8)[..., None], 3, 2)
    if crop:
        img, truth = img[290:1110, 500:960], truth[290:1110, 500:960]
    a = analyse(img, dpi)
    got = cv2.resize(a.labels.astype(np.uint8), truth.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    assert a.count == 1
    assert (got & truth).sum() / (got | truth).sum() > 0.95


def _foam(turn, seed=4):
    """A nearly plain white rectangle of fine cells whose shading changes with the light."""
    rng = np.random.default_rng(seed)
    h, w, dpi = 900, 420, 150
    cells = cv2.GaussianBlur(rng.normal(size=(h, w)), (0, 0), 1.2)
    slope = cv2.GaussianBlur(rng.normal(size=(h, w)), (0, 0), 1.2) * np.cos(np.radians(turn))
    slope += cv2.GaussianBlur(rng.normal(size=(h, w)), (0, 0), 1.2) * np.sin(np.radians(turn))
    foam = 200 + 28 * cells + 40 * slope
    foam = np.rot90(foam, turn // 90)
    out = np.full((1100, 1100), 215.0) + rng.normal(0, 1, (1100, 1100))
    y, x = (1100 - foam.shape[0]) // 2, (1100 - foam.shape[1]) // 2
    out[y:y + foam.shape[0], x:x + foam.shape[1]] = foam
    return np.repeat(np.clip(out, 0, 255).astype(np.uint8)[..., None], 3, 2), dpi


def test_plain_foam_is_not_mistaken_for_the_same_angle(tmp_path):
    from lumenps.checkup import check_scan
    paths = [write_png(tmp_path / f"f{t}.png", _foam(t)[0]) for t in (0, 90, 180, 270)]
    first = (paths[0], 150)
    found = [check_scan(p, 150, first) for p in paths[1:]]
    assert all(r["ok"] and r["sure"] and not r["versus"] for r in found)
    a, b, c = (r["turn"] for r in found)
    assert abs(abs(b) - 180) < 4 and abs(abs(a) - 90) < 4 and abs(a + c) < 4
    again = check_scan(paths[2], 150, (paths[2], 150))
    assert again["same"] and again["sure"]


def _foam_scans():
    """Evenly white foam that holds the lid up, so the lid is dark and fades across the glass."""
    from synthetic import Scene, _noise
    rng = np.random.default_rng(8)
    h, w = 1000, 560
    y, x = np.mgrid[:h, :w]
    mask = (np.abs(x - w / 2) < w * 0.44) & (np.abs(y - h / 2) < h * 0.45)
    height = 1.1 * _noise((h, w), 2.6, rng) + 1.5 * _noise((h, w), 30, rng)
    white = np.clip(0.62 + 0.03 * _noise((h, w), 1.5, rng), 0, 0.8)
    ss = render_scans(Scene(height.astype(np.float32), np.repeat(white[..., None], 3, 2).astype(np.float32), mask),
                      seed=6, bend_px=4, shadow=False)
    out = []
    for s, m in zip(ss.scans, ss.maps):
        sh, sw = s.shape[:2]
        solid = np.zeros((sh, sw), np.uint8)               # where the foam lies in this scan
        q = np.round(m[mask]).astype(int).clip(0, [sw - 1, sh - 1])
        solid[q[:, 1], q[:, 0]] = 1
        solid = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
        yy, xx = np.mgrid[:sh, :sw]
        lid = 186 - 60 * xx / sw - 12 * yy / sh + rng.normal(0, 0.7, (sh, sw))
        out.append(np.where(solid[..., None], s, np.repeat(lid[..., None], 3, 2)).clip(0, 255).astype(np.uint8))
    return ss.scene, out


def test_white_foam_under_a_raised_lid_matches_the_truth(tmp_path):
    scene, scans = _foam_scans()
    r = build(tmp_path, scans, dpis=[300] * 4)
    got = compare(tmp_path / "out", scene)
    assert any("lid stood off" in w for w in r["warnings"])
    assert got["normal_deg"] < 4 and got["albedo_log"] < 0.06
    colour = cv2.imread(str(tmp_path / "out" / "albedo.png"), cv2.IMREAD_UNCHANGED) / 65535
    inside = cv2.imread(str(tmp_path / "out" / "alpha.png"), 0) > 250
    assert abs(np.median(colour[inside]) - 0.62) < 0.08    # neither burnt out nor scaled by the lid


def test_scans_that_do_not_line_up_are_never_called_good():
    from lumenps.verify import alignment_check
    rng = np.random.default_rng(1)
    same = cv2.GaussianBlur(rng.normal(size=(700, 700)), (0, 0), 1.5) + 2
    other = [cv2.GaussianBlur(rng.normal(size=(700, 700)), (0, 0), 1.5) + 2 for _ in range(4)]
    mask = np.ones((700, 700), bool)
    fits = alignment_check(np.float32([same] * 4), [0, 90, 180, 270], mask)
    slid = alignment_check(np.float32(other), [0, 90, 180, 270], mask)
    assert fits["alike"] > 0.9 and slid["alike"] < 0.08
