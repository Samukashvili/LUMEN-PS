"""Fill examples/ from finished sessions: maps at a handy size, a preview for each, and one set of raw scans.

Only our own scans belong here: these files are given away.

    python docs/illustrations/examples.py [folder with finished sessions]
"""
import json
import math
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lumenps import pipeline as P  # noqa: E402
from lumenps.atlas import build_atlas  # noqa: E402

OUT = ROOT / "examples"
DONE = ROOT / "sessions"
SIZE, SHEET = 1536, 2048
PRINTED = {"napkin"}            # the print on it is somebody else's design, so no colour map is given away
SETS = {
    "dry-leaves": "dry-leaves*/out/atlas", "red-flower": "flower-1*/out/atlas",
    "yellow-flower": "flower-2*/out/atlas", "kiwi-leaf": "kiwi-leaf*/out",
    "karalioki-leaf": "karalioki*/out", "circuit-board": "pcb*/out", "napkin": "napkin*/out",
    "packing-foam": "untitled-20261227-163538/out",            # built with Flatten at 1
}


def load(path):
    a = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    a = a.astype(np.float32) / np.iinfo(a.dtype).max
    return a[..., ::-1] if a.ndim == 3 else a


def save(path, a, bits=8):
    top = 255 if bits == 8 else 65535
    a = (np.clip(a, 0, 1) * top + 0.5).astype(np.uint8 if bits == 8 else np.uint16)
    if a.ndim == 3:
        a = a[..., [2, 1, 0, 3][:a.shape[2]]]
    cv2.imencode(".png", a, [cv2.IMWRITE_PNG_COMPRESSION, 9])[1].tofile(str(path))


def relit(colour, n, az=135, el=32):
    a, e = math.radians(az), math.radians(el)
    light = np.float32([math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)])
    x = 1 - np.exp(-1.25 * colour * (0.12 + 1.75 * np.clip(n @ light, 0, None))[..., None])
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def one(item):
    name, where = item
    src = next(DONE.glob(where))
    r = json.loads(((src.parent if src.name == "atlas" else src) / "result.json").read_text())
    if all(s["quality"] != "poor" for s in r["subjects"]):
        return write(name, src, r)
    # a leaf that was turned over in one scan has wrong relief: make the sheet without it
    r["subjects"] = [s for s in r["subjects"] if s["quality"] != "poor"]
    with tempfile.TemporaryDirectory() as t:
        for s in r["subjects"]:
            shutil.copytree(src.parent / s["folder"], Path(t) / s["folder"])
        r["atlas"] = build_atlas(Path(t), r["subjects"], 4096, base_roughness=r["options"]["roughness"], cutout=True)
        return write(name, Path(t) / "atlas", r)


def write(name, src, r):
    sheet = src.name == "atlas"
    dst = OUT / name
    dst.mkdir(parents=True, exist_ok=True)
    alpha = load(src / "alpha.png")
    k = min(1, (SHEET if sheet else SIZE) / max(alpha.shape))
    small = (round(alpha.shape[1] * k), round(alpha.shape[0] * k))
    sh = lambda a: cv2.resize(a, small, interpolation=cv2.INTER_AREA)
    a = sh(alpha)
    n = sh(load(src / "normal_gl.png") * 2 - 1)
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-6)
    if name not in PRINTED:
        save(dst / "colour.png", np.dstack([sh(load(src / "albedo_srgb.png")), a]))
    save(dst / "normal_gl.png", n / 2 + 0.5)
    save(dst / "height.png", sh(load(src / "height.png")), 16)
    save(dst / "roughness.png", sh(load(src / "roughness.png")))
    # preview: colour on the left, relief alone in the middle, both relit on the right
    lin = sh(load(src / "albedo.png"))
    look = [sh(load(src / "albedo_srgb.png")), n / 2 + 0.5, relit(lin, n)]
    h, w = a.shape
    places = r["atlas"]["places"] if sheet else [dict(x=0, y=0, width=w / k, height=h / k)]
    band = np.zeros((h, w), int)
    for p in places:                                   # every subject on a sheet gets its own three parts
        x0, y0, pw, ph = (p[v] * k for v in ("x", "y", "width", "height"))
        here = np.s_[max(0, int(y0) - 2):min(h, int(y0 + ph) + 3), max(0, int(x0) - 2):min(w, int(x0 + pw) + 3)]
        yy, xx = np.mgrid[here]
        band[here] = np.clip(((xx - x0 - (yy - y0 - ph / 2) * 0.22) / pw * 3).astype(int), 0, 2)
    img = np.choose(band[..., None], look)
    ys, xs = np.nonzero(a > 0.02)
    box = slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1)
    rgba = (np.dstack([img, a])[box].clip(0, 1) * 255 + 0.5).astype(np.uint8)
    im = Image.fromarray(rgba)
    cw, ch = (840, 760) if sheet else (560, 390)
    im.thumbnail((cw - 60, ch - 60), Image.LANCZOS)
    card = Image.new("RGBA", (cw, ch))
    card.paste(im, ((cw - im.width) // 2, (ch - im.height) // 2))
    card.save(dst / "preview.webp", quality=88, method=6)
    facts = "; ".join(f"{s['size_mm']} mm, {s['height_range_mm']:.2f} mm high, {s['quality']}, {s['alignment']['median_px']} px"
                      for s in r["subjects"])
    high = f", sheet {r['atlas']['height_range_mm']:.2f} mm high at {r['atlas']['dpi'] * k:.0f} dpi" if sheet else ""
    return f"{name}: {small[0]}x{small[1]}{high}, {sum(f.stat().st_size for f in dst.iterdir()) / 1e6:.1f} MB: {facts}"


def foam_picture(src, dst=ROOT / "docs/assets/foam.webp"):
    """The whole sheet in colour, normals and relit, and a piece of it enlarged."""
    alpha, n = load(src / "alpha.png"), load(src / "normal_gl.png") * 2 - 1
    lin, srgb = load(src / "albedo.png"), load(src / "albedo_srgb.png")
    ys, xs = np.nonzero(alpha[::8, ::8] > 0.5)
    box = slice(ys.min() * 8, ys.max() * 8), slice(xs.min() * 8, xs.max() * 8)
    unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)
    h = 900
    w = round(h * (box[1].stop - box[1].start) / (box[0].stop - box[0].start))
    sh = lambda a: cv2.resize(a[box], (w, h), interpolation=cv2.INTER_AREA)
    a, small = sh(alpha), unit(sh(n))
    sheets = [np.dstack([v, a]) for v in (sh(srgb), small / 2 + 0.5, relit(sh(lin), small))]
    # 12 mm across the dent, where cells and wrinkles show
    s = round(12 / 25.4 * 1200)
    y, x = box[0].start + round(0.245 * (box[0].stop - box[0].start)) - s // 2, \
        box[1].start + round(0.60 * (box[1].stop - box[1].start)) - s // 2
    cut, side = np.s_[y:y + s, x:x + s], (h - 20) // 2
    near = lambda a: cv2.resize(a[cut], (side, side), interpolation=cv2.INTER_AREA)
    close = unit(near(n))
    solid = np.ones((side, side), np.float32)
    zoom = np.vstack([np.dstack([close / 2 + 0.5, solid]), np.zeros((h - 2 * side, side, 4), np.float32),
                      np.dstack([relit(near(lin), close), solid])])
    gap = np.zeros((h, 28, 4), np.float32)
    row = [part for sheet in sheets for part in (sheet, gap)] + [zoom]
    Image.fromarray((np.hstack(row).clip(0, 1) * 255 + 0.5).astype(np.uint8)).save(dst, quality=86, method=6)


def try_it_picture(src, dst=ROOT / "docs/assets/try-it.webp"):
    """What the raw scans turn into: the whole leaf relit, and 12 mm of it at full detail."""
    alpha, n, lin = load(src / "alpha.png"), load(src / "normal_gl.png") * 2 - 1, load(src / "albedo.png")
    unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)
    side, gap = 560, 24
    w = round(side * alpha.shape[1] / alpha.shape[0])
    sh = lambda a: cv2.resize(a, (w, side), interpolation=cv2.INTER_AREA)
    s = round(12 / 25.4 * 1200)
    y, x = round(0.50 * alpha.shape[0]) - s // 2, round(0.60 * alpha.shape[1]) - s // 2
    near = lambda a: cv2.resize(a[y:y + s, x:x + s], (side, side), interpolation=cv2.INTER_AREA)
    close, solid = unit(near(n)), np.ones((side, side), np.float32)
    space = np.zeros((side, gap, 4), np.float32)
    row = [np.dstack([relit(sh(lin), unit(sh(n))), sh(alpha)]), space,
           np.dstack([relit(near(lin), close), solid]), space, np.dstack([close / 2 + 0.5, solid])]
    Image.fromarray((np.hstack(row).clip(0, 1) * 255 + 0.5).astype(np.uint8)).save(dst, quality=88, method=6)


class Found(Exception):
    pass


def raw_scans():
    """The four scans of the karalioki leaf at full size, each cropped to the leaf and a little glass around it."""
    class Look(P.Pipeline):
        def match_subjects(self):
            raise Found(self, super().match_subjects())
    folder = next((ROOT / "sessions").glob("karalioki*")) / "scans"
    try:
        Look([folder / f"k{i}.png" for i in range(4)], OUT / "tmp", dpis=[1200] * 4).run()
    except Found as f:
        pipe, subjects = f.args
    dst = OUT / "try-it"
    dst.mkdir(parents=True, exist_ok=True)
    for i, place in enumerate(subjects[0]):
        x0, y0, x1, y1 = place.box
        img = pipe.images[i]
        m = 120
        cut = img[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m]
        Image.fromarray(cut).save(dst / f"scan-{i + 1}.png", dpi=(1200, 1200), optimize=True)
        print("scan", i + 1, cut.shape, round((dst / f"scan-{i + 1}.png").stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    DONE = Path(sys.argv[1]) if len(sys.argv) > 1 else DONE
    with ThreadPoolExecutor(3) as pool:
        for line in pool.map(one, SETS.items()):
            print(line)
    foam_picture(next(DONE.glob(SETS["packing-foam"])))
    raw_scans()
    try_it_picture(next(DONE.glob(SETS["karalioki-leaf"])))
