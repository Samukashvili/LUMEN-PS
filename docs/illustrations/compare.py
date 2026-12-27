"""Pictures that set the previous version (commit 14e778f) beside this one.

    python docs/illustrations/compare.py scans <folder>
        writes <folder>/{truth,autumn}/scans: four scans of a computed surface, and one leaf cut out of a shared scan

    then, for truth, autumn, karalioki and pcb (the last two straight from sessions/), with the previous version:
        python -m leafscan.cli run --light-side right --scans <scans> --out <folder>/<name>/before
    and with this one:
        python -m lumenps build <the four scans in truth/scans> -o <folder>/truth/now --dpi 1200

    python docs/illustrations/compare.py pictures <folder> <work folder>

The previous version guessed the lamp side wrong on these scans, which turns bumps into dents. It is given the
right side here, so that the pictures show its best result.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "docs/illustrations")]
from examples import load  # noqa: E402
from lumenps import pipeline as P  # noqa: E402
from lumenps.height import best_plane  # noqa: E402
from synthetic import leaf_scene, render_scans  # noqa: E402

SIZE = 538, 400
# finished maps of this version, and the place to show: row, column, width
REAL = {"karalioki": ("karalioki*/out", 600, 1300, 700), "autumn": ("dry-leaves*/out/subject_08", 330, 1000, 440),
        "pcb": ("pcb*/out", 1200, 900, 600)}


def surface():
    return leaf_scene((1300, 920), seed=0)


def png(path, a):
    path.parent.mkdir(parents=True, exist_ok=True)
    a = a if a.dtype == np.uint8 else (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    Image.fromarray(a).save(path, dpi=(1200, 1200))


class Found(Exception):
    pass


class Look(P.Pipeline):
    def match_subjects(self):
        raise Found(self, super().match_subjects())


def scans(folder):
    for i, s in enumerate(render_scans(surface(), seed=0).scans):
        png(folder / f"truth/scans/k{i}.png", s)
    session = next((ROOT / "sessions").glob("dry-leaves*"))
    try:
        Look([session / f"scans/k{i}.png" for i in range(4)], folder / "tmp", dpis=[1200] * 4).run()
    except Found as f:
        pipe, subjects = f.args
    for i, p in enumerate(subjects[7]):
        x0, y0, x1, y1 = p.box
        png(folder / f"autumn/scans/k{i}.png", pipe.images[i][max(0, y0 - 60):y1 + 60, max(0, x0 - 60):x1 + 60])


def detail(colour, wide=12):
    g = np.log(colour.mean(-1) + 0.01).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 1.5) - cv2.GaussianBlur(g, (0, 0), wide)
    # Faint noise keeps empty background from matching anything.
    return g + np.random.default_rng(0).normal(0, 0.004, g.shape).astype(np.float32)


def real(name, folder, work):
    where, y, x, w = REAL[name]
    h = round(w * SIZE[1] / SIZE[0])
    now, before = next((ROOT / "sessions").glob(where)), folder / name / "before"
    # The same place is found by its colour, over a larger area than the picture shows.
    m = 150
    patch = load(now / "albedo.png")[y - m:y + h + m, x - m:x + w + m]
    _, score, _, (bx, by) = cv2.minMaxLoc(cv2.matchTemplate(
        detail(load(before / "albedo.png")), detail(patch), cv2.TM_CCOEFF_NORMED))
    print(name, "matched at", (bx + m, by + m), f"score {score:.2f}")
    for f, img, r, c in (("subject", load(now / "albedo_srgb.png"), y, x), ("now", load(now / "normal_gl.png"), y, x),
                         ("before", load(before / "normal_gl.png"), by + m, bx + m)):
        png(work / f"cmp-{name}-{f}.png", cv2.resize(img[r:r + h, c:c + w, :3], SIZE, interpolation=cv2.INTER_AREA))


def known(folder, work):
    s = surface()
    h, w = s.mask.shape
    core = cv2.erode(s.mask.astype(np.uint8), np.ones((31, 31))) > 0
    ys, xs = np.nonzero(core)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    gx, gy = best_plane(s.height, s.mask)
    yy, xx = np.mgrid[:h, :w]
    ty, tx = np.gradient(s.height - gx * xx - gy * yy)
    unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)
    truth = unit(np.dstack([-tx, ty, np.ones_like(tx)]))
    show = lambda n, f: png(work / f"known-{f}.png", cv2.resize(
        (n[390:390 + 360, 250:250 + 440] / 2 + 0.5).astype(np.float32), (538, 440), interpolation=cv2.INTER_CUBIC))
    show(truth, "truth")
    out = {}
    for f in ("before", "now"):
        d = folder / "truth" / f
        big = cv2.copyMakeBorder(detail(load(d / "albedo.png"), 8), *[200] * 4, cv2.BORDER_CONSTANT)
        r = cv2.matchTemplate(big, detail(s.albedo, 8)[y0:y1, x0:x1], cv2.TM_CCORR_NORMED,
                              mask=core[y0:y1, x0:x1].astype(np.float32))
        _, score, _, (px, py) = cv2.minMaxLoc(np.where(np.isfinite(r), r, -1))
        place = np.float32([[1, 0, px - 200 - x0], [0, 1, py - 200 - y0]])
        n = cv2.warpAffine((load(d / "normal_gl.png") * 2 - 1).astype(np.float32), place, (w, h),
                           flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        # Overall tilt cannot be measured by any version, so both are compared lying level.
        slope = n / np.maximum(n[..., 2:], 0.05)
        slope[..., :2] += (np.median((truth / truth[..., 2:])[core], 0) - np.median(slope[core], 0))[:2]
        n = unit(slope)
        angle = np.degrees(np.arccos(np.clip((n * truth).sum(2), -1, 1)))[core]
        out[f] = f"{angle.mean():.1f}"
        print(f, f"match {score:.2f}, mean error {angle.mean():.2f}, 95% below {np.percentile(angle, 95):.2f} degrees")
        show(n, f)
    (work / "known.json").write_text(json.dumps(out))


if __name__ == "__main__":
    todo, folder = sys.argv[1], Path(sys.argv[2])
    if todo == "scans":
        scans(folder)
    else:
        work = Path(sys.argv[3])
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(real, n, folder, work) for n in REAL] + [pool.submit(known, folder, work)]
            [j.result() for j in jobs]
