"""Draw the explanatory figures and the map tiles. Needs the folder made by aligned.py.

    python docs/illustrations/figures.py <work folder> [figure ...]

"compare" and "known" also need the pictures made by compare.py.
"""
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
from examples import load, relit  # noqa: E402
from lumenps.color import srgb_encode  # noqa: E402
from lumenps.solve import design  # noqa: E402

BROWSERS = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"]
FIGURES = {"place": (400, 300), "turn": (400, 300), "build": (400, 300), "light": (840, 356), "turns": (840, 506),
           "wave": (840, 262), "align": (840, 312), "normal": (840, 270),
           "scanner": (840, 396), "shading": (840, 292), "aligning": (840, 230), "repair": (840, 238), "pixels": (840, 252),
           "stages": (840, 372), "scan": (840, 238), "mistakes": (840, 200), "shadow": (840, 238), "edge": (840, 252), "lamp": (840, 238), "eight": (840, 334), "outvoted": (840, 250), "colours": (840, 238),
           "raise": (840, 238), "check": (840, 238), "rough": (840, 238), "several": (840, 326), "difference": (840, 514), "coverage": (840, 314), "compare": (840, 652), "known": (840, 276)}
POINT = (387, 1759)                                        # row, column on the autumn leaf
GREY = 0.19


def png(path, a):
    Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)).save(path)


def scans(work, lum):
    """What the light alone changes: each scan against the mean of all four."""
    m = work / "maps"
    alpha, colour = load(m / "alpha.png"), load(m / "albedo.png").mean(-1).copy()
    detail = lambda a: cv2.GaussianBlur(a, (0, 0), 1.5) - cv2.GaussianBlur(a, (0, 0), 12)
    mid = slice(300, 800), slice(500, 1500)
    mean = lum.mean(0)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(
        detail(np.log(mean + 0.01)), detail(np.log(colour + 0.01))[mid], cv2.TM_CCOEFF_NORMED))
    assert score > 0.8, "the maps do not belong to these scans"
    y, x = y - 300, x - 500
    h, w = alpha.shape
    part = lum[:, y:y + h, x:x + w]
    change = np.stack([cv2.GaussianBlur(v, (0, 0), 1.2) for v in part / part.mean(0) - 1])
    top = np.percentile(np.abs(change[:, alpha > 0.9]), 98)
    base, up, down = np.float32([0.60, 0.60, 0.60]), np.float32([1.0, 0.62, 0.12]), np.float32([0.10, 0.28, 0.62])
    for i, c in enumerate(change):
        s = np.clip(c / top, -1, 1)[..., None]
        img = np.where(s > 0, base + s * (up - base), base - s * (down - base))
        png(work / f"diff-{i}.png", fit(np.dstack([img, alpha]), 824, 428))


def glare(work):
    """A glossy leaf, and the places where one scan was left out."""
    src = next((HERE.parents[1] / "sessions").glob("karalioki*/out"))
    alpha, n = load(src / "alpha.png"), load(src / "normal_gl.png") * 2 - 1
    look = relit(load(src / "albedo.png"), n)
    fixed = cv2.resize(load(src / "checks/repaired.png"), alpha.shape[::-1], interpolation=cv2.INTER_LINEAR)[..., None]
    grey = np.repeat(look.mean(-1, keepdims=True), 3, 2) * 0.9 + 0.08
    mark = grey * (1 - 0.85 * fixed) + 0.85 * fixed * np.float32([1.0, 0.66, 0.2])
    for f, img in (("leaf", look), ("fix", mark)):
        png(work / f"cover-{f}.png", fit(np.dstack([img, alpha]), 824, 512))


def fit(a, w, h):
    """Scale to fit inside w x h, on a transparent canvas."""
    a = a.astype(np.float32)
    a[..., :3] *= a[..., 3:]
    k = min(w / a.shape[1], h / a.shape[0])
    a = cv2.resize(a, (round(a.shape[1] * k), round(a.shape[0] * k)), interpolation=cv2.INTER_AREA)
    a[..., :3] /= np.maximum(a[..., 3:], 1e-3)
    out = np.zeros((h, w, 4), np.float32)
    y, x = (h - a.shape[0]) // 2, (w - a.shape[1]) // 2
    out[y:y + a.shape[0], x:x + a.shape[1]] = a
    return out


def prepare(work):
    fine = np.load(work / "fine.npy").astype(np.float32)
    rough = np.load(work / "rough.npy").astype(np.float32)
    az = json.loads((work / "lights.json").read_text())["azimuths"]
    r, c = POINT
    lum = fine @ np.float32([0.2126, 0.7152, 0.0722])
    seen = lum[:, r - 6:r + 7, c - 6:c + 7].mean((1, 2))
    fit = np.linalg.pinv(design(az)) @ seen
    known = work / "known.json"
    (HERE / "data.js").write_text("const D = " + json.dumps(dict(
        **(json.loads(known.read_text()) if known.exists() else dict(before="", now="")),
        az=az, point=[round(float(v), 4) for v in seen], fit=[round(float(v), 4) for v in fit])))
    box = slice(530, 800), slice(900, 1312)
    for n, s in (("fine", fine), ("rough", rough)):
        png(work / f"{n}.png", srgb_encode(np.clip(s.mean(0)[box], 0, 1)))
    scans(work, lum)
    glare(work)
    m = work / "maps"
    alpha = load(m / "alpha.png")[..., None]
    over = lambda a: a * alpha + GREY * (1 - alpha)
    grey = lambda a: np.repeat(a[..., None], 3, 2)
    n = load(m / "normal_gl.png") * 2 - 1
    colour, lin, height = load(m / "albedo_srgb.png"), load(m / "albedo.png"), load(m / "height.png")
    inside = alpha[..., 0] > 0.9
    lo, hi = np.percentile(height[inside], [0.5, 99.5])
    height = np.clip((height - lo) / (hi - lo), 0, 1)
    # normal map key
    y, x = np.mgrid[1:-1:510j, -1:1:510j]
    rr = x * x + y * y
    z = np.sqrt(np.clip(1 - rr, 0, 1))
    a = np.clip((1 - np.sqrt(rr)) * 255, 0, 1)
    for f, sign in (("gl", 1), ("dx", -1)):
        png(work / f"ball-{f}.png", np.dstack([x / 2 + 0.5, sign * y / 2 + 0.5, z / 2 + 0.5, a]))
    # map tiles for the README, one place on the leaf
    t = slice(230, 230 + 660), slice(1000, 1000 + 990)
    tiles = dict(colour=over(colour), normal=over(n / 2 + 0.5), height=over(grey(height)),
                 roughness=over(grey(load(m / "roughness.png"))), relit=over(relit(lin, n)))
    for name, img in tiles.items():
        img = cv2.resize(img[t].astype(np.float32), (840, 560), interpolation=cv2.INTER_AREA)
        Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)).save(ASSETS / f"map-{name}.webp", quality=86, method=6)
    cut = cv2.resize(np.dstack([colour, alpha])[t].astype(np.float32), (840, 560), interpolation=cv2.INTER_AREA)
    Image.fromarray((np.clip(cut, 0, 1) * 255 + 0.5).astype(np.uint8)).save(ASSETS / "map-cutout.webp", quality=86, method=6)


def shoot(job):
    work, fig, theme = job
    w, h = FIGURES[fig]
    exe = next(b for b in BROWSERS if Path(b).exists())
    out = work / f"{fig}-{theme}.png"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                        f"--user-data-dir={profile}", "--force-device-scale-factor=2", "--default-background-color=00000000",
                        "--virtual-time-budget=4000", f"--window-size={w},{h}", f"--screenshot={out}",
                        f"{(HERE / 'figures.html').as_uri()}?fig={fig}&theme={theme}&work={work.resolve().as_uri()}"],
                       check=True, capture_output=True, timeout=60)
    Image.open(out).save(ASSETS / f"{fig}-{theme}.webp", quality=88, method=6)


if __name__ == "__main__":
    work = Path(sys.argv[1])
    names = sys.argv[2:] or [f for f in FIGURES if f not in ("compare", "known") or (work / "known.json").exists()]
    prepare(work)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(shoot, [(work, f, t) for f in names for t in ("light", "dark")]))
    (HERE / "data.js").unlink()
