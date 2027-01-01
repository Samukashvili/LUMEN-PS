"""Four or eight turned scans in, texture maps out."""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from . import __version__, lamp
from .atlas import build_atlas
from .color import LUMA, LUT8, LUT16, luminance, srgb_encode
from .config import Options
from .errors import LumenError
from .export import bleed, save, write_maps
from .foliage import backlight
from .height import best_plane, integrate, slopes_from_height
from .parallel import each
from .registration import (DETAIL_DPI, Warp, _apart, _resize, likely_turns, recognise, map_points,
                           place_by_detail, register,
                           rigid_search, sample_map, turned_over)
from .segment import analyse
from .sides import FacePair
from .solve import design, limit_slopes, solve, slopes_to_normal
from .verify import alignment_check, integrability

COUNTS = {4: "quarter", 8: "eighth"}     # scans per session: how far to turn between them
APART = {4: 45.0, 8: 20.0}               # two scans closer than this repeat an angle
MAX_PIXELS = 60e6            # largest map solved at once
DARK_LID = 0.7                # a lid on the glass reads 0.9 to 1.0 of the scanner's white
REG_PIXELS = 3.2e6           # registration working size
NEAR_FULL = 0.965            # linear light; an 8-bit value of 251 of 255
IMAGE_TYPES = {".png", ".tif", ".tiff", ".jpg", ".jpeg", ".bmp"}


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_scan(path):
    path = Path(path)
    if not path.exists():
        raise LumenError(f"Scan file is missing: {path.name}")
    buf = np.fromfile(str(path), np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED | cv2.IMREAD_IGNORE_ORIENTATION) if buf.size else None
    if img is None:
        raise LumenError(f"{path.name} is not a readable image. Scan or import it again.")
    if img.dtype not in (np.uint8, np.uint16):
        raise LumenError(f"{path.name} uses an unsupported pixel format ({img.dtype}).")
    if img.ndim == 2:
        img = np.repeat(img[..., None], 3, 2)
    img = img[..., :3][..., ::-1]
    return np.ascontiguousarray(img)


def shrink(img, factor):
    """Reduce a scan by averaging light, not encoded values.  Returns 16-bit sRGB."""
    h, w = img.shape[:2]
    size = (max(1, round(w * factor)), max(1, round(h * factor)))
    out = np.empty((size[1], size[0], 3), np.uint16)
    for c in range(3):
        small = cv2.resize(_linear(img[..., c]), size, interpolation=cv2.INTER_AREA)
        out[..., c] = srgb_encode(small) * 65535 + 0.5
    return out


def _linear(img):
    return (LUT8 if img.dtype == np.uint8 else LUT16)[img]


# --------------------------------------------------------------------------- #
@dataclass
class Placement:
    """Where one subject sits in one scan."""

    box: tuple               # x0, y0, x1, y1 in scan pixels
    mask: np.ndarray         # analysis-resolution mask of the whole scan
    cut: bool = False        # touches the edge of the scan


@dataclass
class Aligned:
    """One subject with its scans lined up, before the light is known."""

    places: list
    ratio: list              # working px per scan px, per scan
    wdpi: float
    warps: list
    thetas: list
    gains: np.ndarray
    match: list
    shape: tuple
    check: dict              # leftover shift, working px
    agreed: np.ndarray       # how surely each pixel is subject, stray shadow excluded
    lid: np.ndarray = field(default_factory=lambda: np.zeros(0, complex))
    surface: tuple = (np.zeros(0, complex), np.zeros(0))


class Pipeline:
    def __init__(self, paths, out_dir, options: Options | None = None, dpis=None,
                 log=None, progress=None, check=None, usual_lamp=None, pair=None):
        self.pair = pair
        # Messages use the same slot numbers as the capture screen.
        self.first_scan = 5 if pair and pair.alpha is not None else 1
        self.paths = [Path(p) for p in paths]
        self.n = len(self.paths)
        if self.n not in COUNTS:
            raise LumenError("Four scans are needed, one per quarter turn, or eight, one per eighth.")
        self.all = "all four" if self.n == 4 else "all eight"
        self.turn = COUNTS[self.n] + " turn"
        self.out = Path(out_dir)
        self.opt = options or Options()
        self.dpis = [float(d or 1200) for d in (dpis or [1200] * self.n)]
        self.log = log or (lambda s: None)
        self._progress = progress or (lambda f, s: None)
        self.check = check or (lambda: None)
        self.warnings = []
        self._last_stage = None
        self.who = ""                                      # prefix while several subjects run
        self.usual_lamp = usual_lamp                       # side this scanner showed before

    def warn(self, text):
        text = self.who + text
        if text not in self.warnings:
            self.warnings.append(text)
        self.log("Note: " + text)

    def stage(self, frac, text):
        self.check()
        self._progress(float(frac), text)
        if text != self._last_stage:
            self.log(text)
        self._last_stage = text

    # ------------------------------------------------------------------ #
    def run(self):
        t0 = time.time()
        self.stage(0.01, "Reading the scans")
        self.images = list(each(load_scan, self.paths, 4))
        for i in range(self.n):
            for j in range(i):
                if self.images[i].shape == self.images[j].shape and \
                        np.array_equal(self.images[i][::16, ::16], self.images[j][::16, ::16]):
                    self.warn(f"Scans {j + self.first_scan} and {i + self.first_scan} are the same image, "
                              "so one of them adds nothing.")
        # A sharp scan beside a soft one would turn printed detail into relief.
        low = min(self.dpis)
        if max(self.dpis) > 1.05 * low:
            self.warn(f"The scans have different resolutions, so all were reduced to the lowest, "
                      f"{low:.0f} dpi. Rescan at one resolution for finer maps.")
            for i, dpi in enumerate(self.dpis):
                if dpi > 1.05 * low:
                    self.images[i] = shrink(self.images[i], low / dpi)
                    self.dpis[i] = low
        self.stage(0.06, "Finding the subject")
        self.info = []
        single = self.opt.objects == "single"
        for a in each(lambda k: analyse(self.images[k], self.dpis[k], single=single), range(self.n), 4):
            self.check()
            self.info.append(a)
        for i, a in enumerate(self.info):
            if a.count == 0:
                raise LumenError(f"Nothing was found on the glass in scan {i + self.first_scan}.")
        # A lid resting on the glass is white, and doubles as the reference for uneven light.
        # One held up by a thick subject is dark and fades across the glass, which would turn
        # into false slopes and burnt-out colour.  The scanner's own white is right then.
        self.lids = None
        if min(np.exp(np.median(a.background.mean(-1))) for a in self.info) < DARK_LID:
            self.log("The lid stands off the glass, so brightness is measured against the scanner's own white")
            if self.opt.flatten < 0.5:
                self.warn("The lid stood off the glass. Light coming in from the side can bend the broad shape "
                          "of the relief, but not its detail. If it looks bent, raise Flatten.")
            self.lids = [a.background for a in self.info]
            for a in self.info:
                a.background = np.zeros_like(a.background)
        white = max(a.clipped for a in self.info)
        if white > 0.02:
            self.warn(f"Up to {white:.0%} of the subject is pure white in the scans. "
                      "Relief cannot be measured there.")
        self.stage(0.12, "Matching subjects between scans")
        subjects = self.match_subjects()
        if self.pair and len(subjects) != 1:
            raise LumenError("Scan one leaf at a time in double-sided mode.")
        self.log(f"{len(subjects)} subject{'s' if len(subjects) != 1 else ''} found")
        self.color_shift = None
        self.done_after = False                              # set for the last subject
        self.out.mkdir(parents=True, exist_ok=True)
        # First line everything up, then read the lamp from all subjects together:
        # it is the same for all, and small subjects alone say little about it.
        self.lamp = None
        ready = [self.attempt(i, subjects, 0.14, lambda step, sub, p: self.prepare(p, step))
                 for i in range(len(subjects))]
        results = []
        if any(ready):
            self.find_lamp([a for a in ready if a])
            last = max(i for i, a in enumerate(ready) if a)
            for i, a in enumerate(ready):
                if a:
                    self.done_after = i == last
                    results.append(self.attempt(i, subjects, 0.555, lambda step, sub, p: self.process(a, sub, step)))
            results = [r for r in results if r]
        self.who = ""
        if not results:
            raise LumenError(self.warnings[-1])
        atlas = None
        if len(results) > 1 and self.opt.atlas != "off":
            self.stage(0.98, "Packing the shared sheet")
            try:
                atlas = build_atlas(self.out, results, int(self.opt.atlas), check=self.check,
                                    base_roughness=self.opt.roughness, cutout=self.opt.cutout)
            except LumenError as e:
                self.warn(f"The shared sheet was skipped. {e}")
        summary = dict(
            version=__version__, created=time.strftime("%Y-%m-%dT%H:%M:%S"),
            seconds=round(time.time() - t0, 1), options=self.opt.to_dict(), scans=self.n, lamp=self.lamp,
            warnings=self.warnings, subjects=results, atlas=atlas)
        if not self.pair:
            _write_summary(self.out, summary)
            self.stage(1.0, "Finished")
        return summary

    def attempt(self, i, subjects, start, work):
        """Run one half of the work on one subject.  One bad item must not sink the rest."""
        n, places = len(subjects), subjects[i]
        lo, span = start + 0.415 * i / n, 0.415 / n
        self.who = name = f"Subject {i + 1} of {n}: " if n > 1 else ""
        sub = self.out if n == 1 else self.out / f"subject_{i + 1:02d}"
        try:
            return work(lambda f, s: self.stage(lo + span * f, name + s), sub, places)
        except LumenError as e:
            if self.merged:
                raise LumenError(
                    f"The items sit too close together in scan {self.merged} to tell apart. "
                    "Leave at least 5 mm between them, or set Subjects to Single if it is "
                    "one piece.") from None
            cut = [str(k) for k, p in enumerate(places, self.first_scan) if p.cut]
            if cut:
                e = LumenError(
                    f"Scan {', '.join(cut)} cuts off part of the subject, so the "
                    "scans could not be matched. Rescan it with the whole subject in view.")
            if n == 1:
                raise e from None
            shutil.rmtree(sub, ignore_errors=True)
            self.warn(f"Skipped. {e}")
            return None
        finally:
            self.who = ""

    def find_lamp(self, ready):
        """Settle where the light comes from, using every subject."""
        lid = np.concatenate([a.lid for a in ready])
        axis = lamp.find_axis(np.concatenate([a.surface[0] for a in ready]),
                              np.concatenate([a.surface[1] for a in ready]))
        self.lamp = got = lamp.decide(lid, axis, wanted=self.opt.lamp_side, usual=self.usual_lamp)
        self.log(f"Lamp side: {got['side']} ({got['mode']}, confidence {got['confidence']:.0%}), "
                 f"skew {got['skew']:+.1f} degrees")
        if got["mode"] == "usual":
            self.warn(f"The lid shows too little shadow to tell the lamp side, so the side found in "
                      f"your earlier scans ({got['side']}) was used.")
        elif got["mode"] == "assumed":
            self.warn(f"The lamp side could not be read from the shadows, so {got['side']} was assumed. "
                      "If bumps look like dents, choose the opposite Lamp side.")
        elif got["crossed"]:
            self.warn(f"Lamp side is set to {got['side']}, but the relief only fits a lamp at the "
                      f"{'left or right' if got['side'] in ('top', 'bottom') else 'top or bottom'}.")
        elif got["mode"] == "manual" and got["confidence"] > 0.6 and got["detected"] != got["side"]:
            self.warn(f"Lamp side is set to {got['side']}, but the shadows point to {got['detected']}.")

    # ------------------------------------------------------------------ #
    def match_subjects(self):
        """Pair every subject of scan 1 with the same subject in the other scans."""
        counts = [a.count for a in self.info]
        self.merged = None
        if min(counts) == 1 and max(counts) > 1:
            self.merged = counts.index(1) + self.first_scan
            for a in self.info:
                a.labels = (a.labels > 0).astype(np.int32)
                a.count = 1
            counts = [1] * self.n

        def describe(a, i):
            m = a.labels == i
            ys, xs = np.nonzero(m)
            mm = 25.4 * a.ds / a.dpi
            return dict(mask=m, area=m.sum() * mm * mm, tone=np.median(a.delta[m], 0),
                        box=(xs.min(), ys.min(), xs.max() + 1, ys.max() + 1), mm=mm)

        items = [[describe(a, i) for i in range(1, a.count + 1)] for a in self.info]
        if max(counts) == 1:
            groups = [[0] * self.n]
        else:
            from scipy.optimize import linear_sum_assignment
            thumbs = [[self._thumb(a, it) for it in its] for a, its in zip(self.info, items)]
            groups = [[i] for i in range(counts[0])]
            for k in range(1, self.n):
                cost = np.full((counts[0], counts[k]), 10.0)
                for i, a in enumerate(items[0]):
                    for j, b in enumerate(items[k]):
                        ratio = abs(np.log(a["area"] / b["area"]))
                        tone = np.abs(a["tone"] - b["tone"]).max()
                        if ratio > 0.45 or tone > 0.8:
                            continue
                        self.check()
                        r = rigid_search([thumbs[0][i][0], thumbs[k][j][0]],
                                         [thumbs[0][i][1], thumbs[k][j][1]], step_deg=4.0)[1]
                        cost[i, j] = 1 - r["score"] + ratio + 0.3 * tone
                rows, cols = linear_sum_assignment(cost)
                found = {r: c for r, c in zip(rows, cols) if cost[r, c] < 2}
                for i in range(counts[0]):
                    groups[i].append(found.get(i))
            lost = sum(None in g for g in groups)
            groups = [g for g in groups if None not in g]
            if not groups:
                raise LumenError("The subjects in the scans do not match each other. "
                                 "Check that every scan shows the same items.")
            if lost or max(counts) != min(counts):
                self.warn(f"{len(groups)} of {max(counts)} items appear in {self.all} scans; "
                          "the rest were skipped.")
        out = []
        for g in groups:
            places = []
            for k, i in enumerate(g):
                it, a = items[k][i], self.info[k]
                h, w = self.images[k].shape[:2]
                pad = 3.0 / it["mm"]
                x0, y0, x1, y1 = it["box"]
                box = (int(max(0, (x0 - pad) * a.ds)), int(max(0, (y0 - pad) * a.ds)),
                       int(min(w, (x1 + pad) * a.ds)), int(min(h, (y1 + pad) * a.ds)))
                edge = x0 == 0 or y0 == 0 or x1 >= it["mask"].shape[1] or y1 >= it["mask"].shape[0]
                if edge:
                    self.warn(f"The subject touches the edge of scan {k + self.first_scan}. "
                              "Anything outside the scan is lost.")
                places.append(Placement(box, it["mask"], edge))
            out.append(places)
        # reading order: top to bottom in rows, left to right
        rows = sorted(out, key=lambda p: (p[0].box[1] + p[0].box[3]) / 2)
        ordered, row = [], []
        for p in rows:
            if row and (p[0].box[1] + p[0].box[3]) / 2 > row[0][0].box[3]:
                ordered += sorted(row, key=lambda q: q[0].box[0])
                row = []
            row.append(p)
        return ordered + sorted(row, key=lambda q: q[0].box[0])

    def _thumb(self, a, it, size=140):
        x0, y0, x1, y1 = it["box"]
        img = np.exp(a.delta[y0:y1, x0:x1].mean(-1))
        m = it["mask"][y0:y1, x0:x1]
        ref = self.info[0]
        big = max(max(i[2] - i[0], i[3] - i[1]) for i in [it["box"]])
        f = min(1.0, size / big)
        img, m = np.pad(img, 4, mode="edge"), np.pad(m, 4)
        # equal physical scale for every scan
        f *= (ref.dpi / ref.ds) / (a.dpi / a.ds)
        f0 = getattr(self, "_thumb_scale", None)
        if f0 is None or f < f0:
            self._thumb_scale = f0 = f
        return _resize(img, f0), _resize(m.astype(np.float32), f0) > 0.5

    # ------------------------------------------------------------------ #
    def _channels(self, places):
        """Brightness mix for aligning this subject, leaving out channels at their limit.

        A vivid petal can max out red and green completely; what is left of its
        shading is then only in blue.  The mix must be the same for every scan.
        """
        full = np.zeros(3)
        for k, p in enumerate(places):
            x0, y0, x1, y1 = p.box
            src, a = self.images[k][y0:y1:5, x0:x1:5], self.info[k]
            rows = np.minimum(np.arange(y0, y1, 5) // a.ds, p.mask.shape[0] - 1)
            cols = np.minimum(np.arange(x0, x1, 5) // a.ds, p.mask.shape[1] - 1)
            v = _linear(src[p.mask[np.ix_(rows, cols)]])
            if len(v):
                full = np.maximum(full, (v > NEAR_FULL).mean(0))
        worst = [n for n, f in zip(("red", "green", "blue"), full) if f > 0.2]
        if 0 < len(worst) < 3:
            self.warn(f"The subject is too vivid for the scanner's {' and '.join(worst)} over "
                      f"{full.max():.0%} of its area. Relief was read from the other colours; "
                      "the colour map may look a little flat there.")
        mix = LUMA * np.maximum(1 - full, 0.03) ** 4
        return (mix / mix.sum()).astype(np.float32)

    def _working(self, k, place, wdpi, mix):
        """Flat-fielded brightness crop at the registration resolution."""
        x0, y0, x1, y1 = place.box
        a = self.info[k]
        f = wdpi / self.dpis[k]
        w, h = max(8, int(round((x1 - x0) * f))), max(8, int(round((y1 - y0) * f)))
        rows, step = [], 512
        src = self.images[k][y0:y1, x0:x1]
        lum = np.empty(src.shape[:2], np.float32)
        for y in range(0, src.shape[0], step):
            lum[y:y + step] = _linear(src[y:y + step]) @ mix
        lum = cv2.resize(lum, (w, h), interpolation=cv2.INTER_AREA) if f < 1 else \
            cv2.resize(lum, (w, h), interpolation=cv2.INTER_CUBIC) if f > 1 else lum
        sx, sy = w / (x1 - x0), h / (y1 - y0)
        mx, my = np.meshgrid(((np.arange(w, dtype=np.float32) + 0.5) / sx + x0) / a.ds - 0.5,
                             ((np.arange(h, dtype=np.float32) + 0.5) / sy + y0) / a.ds - 0.5)
        bg = cv2.remap(a.background, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        m = cv2.remap(place.mask.astype(np.float32), mx, my, cv2.INTER_LINEAR,
                      borderMode=cv2.BORDER_REPLICATE) > 0.5
        return lum / (np.exp(bg) @ mix), m, (sx, sy)

    def _coords(self, k, X, Y, scale=1.0):
        """Working-crop coordinates (times ``scale``) -> full scan pixels."""
        x0, y0, _, _ = self.places[k].box
        sx, sy = self.ratio[k][0] * scale, self.ratio[k][1] * scale
        return ((X + 0.5) / sx - 0.5 + x0).astype(np.float32), \
            ((Y + 0.5) / sy - 0.5 + y0).astype(np.float32)

    def _tile(self, warps, shape, scale, rows, extra=(0.0, 0.0, 0.0)):
        """Sample every scan once, straight from the original pixels.

        ``extra`` shifts each colour towards the lamp (native px).  Returns
        the colours and how far each channel may be trusted: a channel at its
        limit in any one scan carries no shading, so all scans then do without it.
        """
        h, w = shape
        y0, y1 = rows
        rgb = np.empty((self.n, y1 - y0, w, 3), np.float32)
        dx, dy = lamp.TOWARDS[self.lamp["side"]]
        trust = np.ones((y1 - y0, w, 3), np.float32)
        for k in range(self.n):
            X, Y = sample_map(warps[k], shape, scale, rows)
            mx, my = self._coords(k, X, Y, scale)
            H, W = self.images[k].shape[:2]
            a = self.info[k]
            cx0, cx1 = max(0, int(mx.min()) - 6), min(W, int(mx.max()) + 8)
            cy0, cy1 = max(0, int(my.min()) - 6), min(H, int(my.max()) + 8)
            if cx1 - cx0 < 2 or cy1 - cy0 < 2:
                rgb[k] = 1.0
                continue
            src = self.images[k][cy0:cy1, cx0:cx1]
            bg = np.exp(cv2.remap(a.background, (mx + 0.5) / a.ds - 0.5, (my + 0.5) / a.ds - 0.5,
                                  cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
            sgn = self.dpis[k] / self.dpis[0]
            for c in range(3):
                e = extra[c] * sgn
                v = cv2.remap(_linear(src[..., c]), mx - cx0 + e * dx, my - cy0 + e * dy,
                              cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                trust[..., c] = np.minimum(trust[..., c], (NEAR_FULL + 0.02 - v) / 0.05)
                rgb[k, ..., c] = v / bg[..., c]
        return np.maximum(rgb, 0), np.maximum(trust, 1e-3)

    # ------------------------------------------------------------------ #
    def prepare(self, places, stage):
        """Line up the scans of one subject and collect what they say about the lamp."""
        self.places = places
        x0, y0, x1, y1 = places[0].box
        stage(0.04, "Aligning the scans")
        dpi = self.dpis[0]
        wdpi = dpi * min(1.0, np.sqrt(REG_PIXELS / ((y1 - y0) * (x1 - x0))))
        mix = self._channels(places)
        work = list(each(lambda k: self._working(k, places[k], wdpi, mix), range(self.n), 4))
        I, M = [w[0] for w in work], [w[1] for w in work]
        self.ratio = [w[2] for w in work]
        # The alignment only needs the axis the light runs along, not the side.
        side = self.opt.lamp_side
        if side == "auto":
            side = getattr(self, "_axis", "bottom")
        found, stack, valid = self.align(I, M, lamp.SIDES[side], wdpi, stage)
        found.surface = self._surface(stack, valid, found.thetas)
        angle, clear, err = lamp.find_axis(*found.surface)
        across = "left" if side in ("top", "bottom") else "bottom"
        if self.opt.lamp_side == "auto" and clear > 0.3 and err < 5 \
                and abs((angle - lamp.SIDES[side] + 90) % 180 - 90) > 45:
            self.log("  The light runs across the scan; aligning again with that in mind")
            self._axis = across
            found, stack, valid = self.align(I, M, lamp.SIDES[across], wdpi, stage)
            found.surface = self._surface(stack, valid, found.thetas)
        found.lid = self._lid(found)
        return found

    @staticmethod
    def _surface(stack, valid, thetas, size=900):
        f = min(1.0, size / max(valid.shape))
        small = np.stack([_resize(s, f) for s in stack])
        return lamp.surface_votes(small, _resize(valid.astype(np.float32), f) > 0.98, thetas)

    def _lid(self, a):
        """What the lid around this subject says about the lamp."""
        f = min(1.0, 150 / a.wdpi)
        shape = tuple(max(1, round(v * f)) for v in a.shape)
        lid, inside, seen = [], [], np.ones(shape, bool)
        for k, w in enumerate(a.warps):
            X, Y = sample_map(w, shape, f)
            mx, my = self._coords(k, X, Y, f)
            i = self.info[k]
            mx, my = (mx + 0.5) / i.ds - 0.5, (my + 0.5) / i.ds - 0.5
            h, wd = i.labels.shape
            seen &= (mx >= 1) & (my >= 1) & (mx <= wd - 2) & (my <= h - 2)
            lid.append(cv2.remap(i.delta.mean(-1), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
            inside.append(cv2.remap((i.labels > 0).astype(np.float32), mx, my, cv2.INTER_LINEAR))
        return lamp.lid_votes(np.stack(lid), np.stack(inside), seen, a.thetas, a.wdpi * f / 25.4)

    def process(self, a, out, stage):
        self.places, self.ratio, self._agreed = a.places, a.ratio, a.agreed
        opt, wdpi, shape, warps, thetas, gains = self.opt, a.wdpi, a.shape, a.warps, a.thetas, a.gains
        places, search = a.places, a.match
        out.mkdir(parents=True, exist_ok=True)
        x0, y0, x1, y1 = places[0].box
        W, dpi = x1 - x0, self.dpis[0]
        az_lamp = lamp.SIDES[self.lamp["side"]] + self.lamp["skew"]
        # --- full-resolution frame, rounded so both pyramids share corners ---
        scale = W / shape[1]
        full = (int(round(shape[0] * scale)), W)
        shift = self.color_shift
        if shift is None:
            stage(0.00, "Measuring the sensor's colour offset")
            shift = self.measure_color_shift(warps, full, scale, thetas, az_lamp, places)
            if shift[1] and shift[2]:                        # the same for every subject in these scans
                self.color_shift = shift
        c, rg, bg = shift
        extra = [-(c + rg), -c, -(c + bg)]
        # --- solve, tile by tile ---
        ds = max(1, int(round(1 / opt.output_scale)))
        while full[0] * full[1] / ds ** 2 > MAX_PIXELS:
            ds *= 2
        if ds > round(1 / opt.output_scale):
            self.warn("The subject is very large, so its maps were saved at reduced size.")
        full = (full[0] // ds * ds, full[1] // ds * ds)
        oh, ow = full[0] // ds, full[1] // ds
        az = [az_lamp - t for t in thetas]
        p = np.empty((oh, ow), np.float32)
        q = np.empty_like(p)
        misfit = np.empty_like(p)
        fixed = np.empty_like(p)
        alb = np.empty((oh, ow, 3), np.float32)
        lit = np.empty((oh, ow, 3), np.float32)            # brightest view: free of cast shadow
        step = max(ds, 256 // ds * ds)
        down = lambda a: cv2.resize(a, (ow, a.shape[0] // ds), interpolation=cv2.INTER_AREA) if ds > 1 else a
        g = np.asarray(gains, np.float32)[:, None, None, None]
        tan_el = float(opt.relief)

        def measure(r0):
            r1 = min(full[0], r0 + step)
            rgb, trust = self._tile(warps, full, scale, (r0, r1), extra)
            rgb /= g
            trust *= LUMA
            trust /= trust.sum(-1, keepdims=True)
            S = (rgb * trust).sum(-1)
            s = solve(S, az, repair=opt.highlights)
            o = slice(r0 // ds, r1 // ds)
            pp, qq = limit_slopes(s["a"] * tan_el, s["b"] * tan_el)
            w = s["weights"]
            if w is None:
                col = rgb.mean(0)
                fx = np.zeros(S.shape[1:], np.float32)
            else:
                # Same trust per scan for colour, rescaled to the solved brightness.
                col = (rgb * w[..., None]).sum(0) / np.maximum(w.sum(0), 1e-3)[..., None]
                fx = 1 - w.min(0)
            col *= (s["c"] / np.maximum((col * trust).sum(-1), 1e-4))[..., None]
            p[o], q[o] = down(pp), down(qq)
            misfit[o], fixed[o] = down(np.minimum(s["misfit"], 1)), down(fx)
            alb[o] = down(col)
            if self.lids:                                  # the outline is judged against the lid
                for k in range(self.n):
                    rgb[k] /= self._lid_at(k, warps, full, scale, (r0, r1))
            lit[o] = down(rgb.max(0))
            return r1
        stage(0.04, "Measuring surface tilt")
        for r1 in each(measure, range(0, full[0], step), 6):
            stage(0.04 + 0.48 * r1 / full[0], "Measuring surface tilt")
        if self.done_after:
            self.images = []                                 # large, and not needed any more
        odpi = dpi * scale * shape[1] / W / ds
        stage(0.54, "Cutting out the subject")
        alpha = self.cut_out(lit, (oh, ow), odpi)
        del lit
        inside = alpha > 0.5
        if inside.sum() < 100:
            raise LumenError("The subject could not be separated from the background.")
        rim = 2 * max(2, int(0.12 / 25.4 * odpi)) + 1
        core = cv2.erode(inside.astype(np.uint8), np.ones((rim, rim), np.uint8)) > 0
        core = core if core.sum() > 1000 else inside
        # A subject lying on the glass is level on average.
        p -= np.median(p[core][::7])
        q -= np.median(q[core][::7])
        consistency = integrability(p, q, inside)
        stage(0.60, "Building the height map")
        z = integrate(p * inside, q * inside, inside, check=self.check)
        # Tilt as a whole cannot be measured (it looks like uneven exposure), so
        # the best-fit plane is made level, in the heights and slopes alike.
        gx, gy = best_plane(z, inside)
        yy, xx = np.ogrid[:oh, :ow]
        z = np.where(inside, z - (gx * xx + gy * yy).astype(np.float32), 0)
        z[inside] -= z[inside].mean()
        p, q = p + gx, q - gy                              # dz/dx = -p, dz/drow = +q
        if opt.clean > 0:
            zp, zq = slopes_from_height(z, inside)
            p = np.where(inside, zp * opt.clean + p * (1 - opt.clean), 0)
            q = np.where(inside, zq * opt.clean + q * (1 - opt.clean), 0)
            del zp, zq
        if opt.flatten > 0:
            z, p, q = self.flatten(z, p, q, inside, odpi)
        p, q, z = (onto_edge(v * inside, inside, alpha) for v in (p, q, z))
        stage(0.80, "Building colour and roughness")
        alb *= np.sqrt(1 + p * p + q * q)[..., None]       # undo foreshortening
        alb = np.clip(bleed(alb, core), 0, 1)
        n = slopes_to_normal(p, q)
        rough = self.roughness_map(p, q, inside, odpi)
        z_mm = z * 25.4 / odpi
        del p, q, z, core, inside
        # --- frame ---
        pad = int(round(opt.margin_mm / 25.4 * odpi))
        ys, xs = np.nonzero(alpha > 0.004)
        fr = (ys.min() - pad, ys.max() + 1 + pad, xs.min() - pad, xs.max() + 1 + pad)
        crop = lambda a, v=0.0: _crop(a, fr, v)
        n = crop(n)
        n[..., 2] = np.where(np.abs(n).sum(-1) == 0, 1, n[..., 2])
        alb = crop(alb, None)
        alpha, z_mm = crop(alpha), crop(z_mm)
        maps = dict(normal=n, albedo=alb, alpha=alpha, height_mm=z_mm,
                    roughness=crop(rough, opt.roughness), misfit=crop(misfit), fixed=crop(fixed))
        del n, alb, alpha, z_mm, rough, misfit, fixed
        if opt.backlit:
            # Measure each face against its own outline. The shared cut-out
            # can otherwise expose a height step along the back's edge.
            stage(0.82, "Estimating leaf backlight")
            maps["backlit"] = backlight(maps["albedo"], maps["height_mm"], maps["alpha"], odpi)
        if self.pair:
            stage(0.84, "Matching the two sides" if self.pair.alpha is not None else "Keeping the front outline")
            self.pair.align(maps, odpi, opt.elastic, self.warn)
            odpi = self.pair.dpi
        alpha = maps["alpha"]
        stage(0.92, "Saving the maps")
        misfit, fixed = maps.pop("misfit"), maps.pop("fixed")
        files, meta = write_maps(out, **maps, cutout=opt.cutout)
        inside_c = alpha > 0.5
        self.write_checks(out / "checks", misfit, fixed, inside_c)
        mf = misfit[inside_c][::11]
        res = dict(
            folder="" if out == self.out else out.name, files=files,
            width=int(alpha.shape[1]), height=int(alpha.shape[0]), dpi=round(odpi, 1),
            size_mm=[round(np.ptp(xs) * 25.4 / odpi, 1), round(np.ptp(ys) * 25.4 / odpi, 1)],
            turns=[round(-t, 2) for t in thetas], alignment=self.check_px(a.check, wdpi, dpi),
            bend_px=[round(float(w.max_displacement()) * dpi / wdpi, 1) for w in warps],
            color_shift_px=[round(rg, 3), round(bg, 3)],
            match=[round(s["score"], 3) for s in search],
            misfit_median=round(float(np.median(mf)), 4),
            repaired=round(float((fixed[inside_c] > 0.3).mean()), 4),
            inconsistency=None if consistency is None else round(consistency, 4),
            **{k: round(v, 4) for k, v in meta.items()})
        res["quality"], res["quality_note"] = grade(res, self.n)
        return res

    # ------------------------------------------------------------------ #
    def recognise_all(self, I, M, wdpi, small):
        """Scans whose turn from scan 1 is certain: {scan: rotation and affine}."""
        g = min(1.0, DETAIL_DPI / wdpi)
        views = [(_resize(i, g), _resize(m.astype(np.float32), g) > 0.5) for i, m in zip(I, M)]
        sure, tried = {0: dict(rotation=0.0, affine=np.eye(2, 3))}, set()
        for _ in range(2):                                   # a second round may go through other scans
            for k in range(1, self.n):
                for j in [] if k in sure else [j for j in sure if (j, k) not in tried]:
                    self.check()
                    tried.add((j, k))
                    rough = rigid_search([small[0][j], small[0][k]], [small[1][j], small[1][k]], step_deg=4.0)[1]
                    got = recognise(views[j], views[k], likely_turns(rough))
                    if got:
                        A, B = got["affine"], sure[j]["affine"]
                        turn = sure[j]["rotation"] + got["rotation"]
                        sure[k] = dict(rotation=float((turn + 180) % 360 - 180), affine=np.hstack(
                            [A[:, :2] @ B[:, :2], (A[:, :2] @ B[:, 2] + A[:, 2])[:, None]]))
                        self.log(f"  Scan {k + self.first_scan} recognised by its detail, "
                                 f"turned {sure[k]['rotation']:.0f} degrees")
                        break
        return sure

    def hold_to_detail(self, I, M, wdpi, init, sure, res, refine):
        """Undo a refinement that slid away from where the fine detail matches.

        An evenly white subject gives overall brightness nothing to hold on to.
        """
        g = min(1.0, DETAIL_DPI / wdpi)
        far = 1.0 / 25.4 * wdpi                              # shading alone moves the match by up to 0.4 mm
        away = lambda k, got, placed: float(np.median(np.linalg.norm(
            map_points(got.warps[k], placed[k][1]) - map_points(placed[k][0], placed[k][1]), axis=1)))
        view = lambda k: (_resize(I[k], g), _resize(M[k].astype(np.float32), g) > 0.5)
        placed = {}
        for k in sure:
            if k:
                self.check()
                got = place_by_detail(view(0), view(k), init[k], I[0].shape, g)
                if got:
                    placed[k] = got
        slid = {k: away(k, res, placed) for k in placed}
        self.log("  Distance from the matching detail: " + (", ".join(
            f"scan {k + self.first_scan} {d * 25.4 / wdpi:.2f} mm" for k, d in slid.items()) or "not known"))
        if not slid or max(slid.values()) < far:
            return res
        self.log("  Too far, so the scans are lined up from their detail instead")
        again = refine([placed[k][0] if k in placed else a for k, a in enumerate(init)],
                       start=g, strain=0.012, settle=16)
        slid = {k: away(k, again, placed) for k in placed}
        self.log("  Distance now: " + ", ".join(
            f"scan {k + self.first_scan} {d * 25.4 / wdpi:.2f} mm" for k, d in slid.items()))
        return again

    def align(self, I, M, az_lamp, wdpi, stage):
        n = self.n
        f = min(1.0, 300 / max(max(i.shape) for i in I))
        small = [_resize(i, f) for i in I], [_resize(m.astype(np.float32), f) > 0.5 for m in M]
        near = APART[n]
        sure = self.recognise_all(I, M, wdpi, small)
        turns = {k: s["rotation"] for k, s in sure.items() if k}
        search = rigid_search(*small, distinct=near, known=turns)
        # Two scans at one angle show up as angles that only fit when forced apart.
        if any(s["best"] - s["score"] > 0.12 for s in search):
            search = rigid_search(*small, known=turns)
        # What follows is an opinion, not a verdict: say it, and build what the scans allow.
        # A scan recognised by its detail shows the same side as scan 1, and vouches for it.
        doubt = [k for k in turned_over(*small) if k not in turns and (k or not turns)] if len(sure) < n else []
        if doubt:
            many = len(doubt) > 1
            numbers = " and ".join(str(k + self.first_scan) for k in doubt)
            message = f"Scan{'s' if many else ''} {numbers} may show the other side of the subject."
            self.warn(f"{message} If so, scan {'them' if many else 'it'} again with the same side "
                      "down, because the relief will be wrong.")
        for i, s in enumerate(search):
            for j, o in enumerate(search[:i]):
                if _apart(s["rotation"], o["rotation"]) < near:
                    self.warn(f"Scans {j + self.first_scan} and {i + self.first_scan} "
                              "seem to show the subject at the same angle. "
                              "The maps come out better when each scan has its own.")
        if np.linalg.cond(design([s["rotation"] for s in search])) > 6:
            raise LumenError("The scans seem to show fewer than three different angles, too few to tell relief "
                             f"from colour. Turn the subject {'a' if n == 4 else 'an'} {self.turn} between scans.")
        init = []
        for k, s in enumerate(search):
            a, g = (sure[k]["affine"].copy(), min(1.0, DETAIL_DPI / wdpi)) if turns and k in turns \
                else (s["affine"].copy(), f)
            R = a[:, :2]
            a[:, 2] = (a[:, 2] + 0.5 - R @ [0.5, 0.5]) / g - 0.5 + R @ [0.5, 0.5]
            init.append(a)
        weak = [i + self.first_scan for i, s in enumerate(search) if s["score"] < 0.45 and i not in sure]
        cell = max(24.0, 1.0 / 25.4 * wdpi)
        done = [0]

        def note(text):
            done[0] += 1
            self.log("  " + text)
            stage(0.10 + 0.88 * (1 - 0.72 ** done[0]), "Aligning the scans")
        refine = lambda first, **kw: register(I, M, first, az_scanner_deg=az_lamp, elastic=self.opt.elastic,
                                              cell_px=cell, check=self.check, log=note, **kw)
        res = refine(init)
        res = self.hold_to_detail(I, M, wdpi, init, sure, res, refine)
        # --- verify and balance on the aligned stack ---
        S, V = [], []
        for w, i, m in zip(res.warps, I, M):
            mx, my = sample_map(w, I[0].shape)
            S.append(cv2.remap(i, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
            V.append(cv2.remap(m.astype(np.float32), mx, my, cv2.INTER_LINEAR))
        S = np.stack(S)
        agreed = np.sort(np.stack(V), 0)[n // 4]            # inside in at least three of every four
        valid = np.min(V, 0) > 0.98
        if valid.sum() < 0.6 * M[0].sum():
            raise LumenError(f"The scans could not be lined up. Make sure {self.all} show the same "
                             f"subject, each turned {'a' if n == 4 else 'an'} {self.turn} from the last."
                             + (f" Scan {doubt[0] + self.first_scan} may show the other side." if doubt else ""))
        gains = np.ones(n)
        for _ in range(4):
            C = np.maximum((S / gains[:, None, None]).mean(0), 4e-3)
            gains = np.array([np.median((s / C)[valid][::5]) for s in S])
            gains /= gains.mean()
        if np.abs(gains - 1).max() > 0.15:
            self.warn("Brightness differs a lot between scans. Turn off automatic exposure "
                      "in the scanner driver.")
        S = (S / gains[:, None, None]).astype(np.float32)
        check = alignment_check(S, [az_lamp - t for t in res.thetas], valid)
        if n == 4 and np.linalg.cond(design(sorted(res.thetas))) > 2:
            check.update(median_px=None, p95_px=None)       # with an angle repeated, nothing is left to check with
        elif (check["alike"] if check["alike"] is not None else 1) < 0.08:
            # Tiny shifts between pictures that have nothing in common say nothing.
            # Scans that line up reach 0.2 on translucent foam and 0.5 to 1 on leaves, prints and boards.
            check.update(median_px=None, p95_px=None, doubt="The scans do not show the same detail in the same "
                         "places, so they are probably not lined up. Compare the maps with the subject.")
        # A hesitant first match only matters if the finished alignment is not convincing.
        if weak and (check["median_px"] is None or check["median_px"] > 0.6):
            self.warn(f"Scan {', '.join(map(str, weak))} matches the first scan poorly. "
                      "Check that it shows the same subject.")
        if doubt:
            check["doubt"] = message
        # Reversed scan order is fine; tell the solver the measured angles.
        return Aligned(self.places, self.ratio, wdpi, res.warps, res.thetas, gains, search,
                       I[0].shape, check, agreed), S, valid

    @staticmethod
    def check_px(check, wdpi, dpi):
        c = dict(check)
        for k in ("median_px", "p95_px"):
            if c[k] is not None:
                c[k] = round(float(c[k]) * dpi / wdpi, 3)
        return c

    def measure_color_shift(self, warps, full, scale, thetas, az_lamp, places):
        """Shift between the sensor's red/green/blue exposures, in native pixels.

        CIS scanners flash the three colours one after another while the head
        moves, so red and blue land a fraction of a line away from green.  The
        same measurement also catches the one misalignment that brightness alone
        can never reveal: every scan displaced equally along its lamp direction.
        Returns (common, red-green, blue-green).
        """
        h, w = full
        s = 1600
        r0, r1 = max(0, h // 2 - s // 2), min(h, h // 2 + s // 2)
        c0, c1 = max(0, w // 2 - s // 2), min(w, w // 2 + s // 2)
        rgb = self._tile(warps, full, scale, (r0, r1))[0][:, :, c0:c1]
        X, Y = sample_map(warps[0], full, scale, (r0, r1))
        mx, my = self._coords(0, X, Y, scale)
        a = self.info[0]
        m = cv2.remap(places[0].mask.astype(np.float32), (mx + .5) / a.ds - .5,
                      (my + .5) / a.ds - .5, cv2.INTER_LINEAR)[:, c0:c1] > 0.99
        m = cv2.erode(m.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
        if m.sum() < 5000:
            return 0.0, 0.0, 0.0
        lg = np.log(np.maximum(rgb, 4e-3))
        L = luminance(lg).mean(0)
        grad = lambda v: (cv2.Sobel(v, cv2.CV_32F, 1, 0, scale=1 / 8),
                          cv2.Sobel(v, cv2.CV_32F, 0, 1, scale=1 / 8))
        gl = grad(L)
        fits = []
        for ch in (0, 2):
            y = lg[..., ch] - lg[..., 1]
            mean = y.mean(0)
            gc = grad(mean)
            A, b, rss, n = np.zeros((2, 2)), np.zeros(2), 0.0, 0
            for k in range(self.n):
                az = np.radians(az_lamp - thetas[k])
                bx, by = np.cos(az), -np.sin(az)
                e = y[k] - mean
                e = (e - cv2.GaussianBlur(e, (0, 0), 12))[m]
                D = np.stack([(bx * gc[0] + by * gc[1])[m], (bx * gl[0] + by * gl[1])[m]], 1)
                wt = 1 / (1 + (e / 0.1) ** 2)
                A += D.T @ (D * wt[:, None])
                b += D.T @ (e * wt)
                rss += float((wt * e * e).sum())
                n += e.size
            A += np.eye(2) * 1e-6 * np.trace(A) + 1e-12 * np.eye(2)
            x = np.linalg.solve(A, b)
            # neighbouring pixels are correlated: inflate the error bar
            se = np.sqrt(np.diag(np.linalg.inv(A)) * rss / max(n, 1)) * 4
            fits.append((x, se))
        (x1, s1), (x2, s2) = fits
        shift = [float(x[1]) if abs(x[1]) < 0.55 and s[1] < 0.1 else 0.0 for x, s in fits]
        # The three flashes are evenly spaced, so one colour can stand in for the other.
        if bool(shift[0]) != bool(shift[1]):
            shift = [shift[0] or -shift[1], shift[1] or -shift[0]]
        w1, w2 = 1 / (s1[0] ** 2 + 1e-4), 1 / (s2[0] ** 2 + 1e-4)
        common = float((x1[0] * w1 + x2[0] * w2) / (w1 + w2))
        agree = abs(x1[0] - x2[0]) < 0.05 + 3 * np.hypot(s1[0], s2[0])
        if not agree or abs(common) > 1.0 or (w1 + w2) ** -0.5 > 0.05:
            common = 0.0
        self.log(f"Colour offset: red {shift[0]:+.2f} px, blue {shift[1]:+.2f} px, "
                 f"common {common:+.2f} px")
        return common, shift[0], shift[1]

    # ------------------------------------------------------------------ #
    def _lid_at(self, k, warps, shape, scale, rows):
        """Brightness of the raised lid behind every pixel of scan k."""
        a = self.info[k]
        mx, my = self._coords(k, *sample_map(warps[k], shape, scale, rows), scale)
        return np.exp(cv2.remap(self.lids[k], (mx + 0.5) / a.ds - 0.5, (my + 0.5) / a.ds - 0.5,
                                cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))

    def cut_out(self, lit, shape, odpi):
        """Fine silhouette.

        A cast shadow lands on a different side of the subject in every scan, so
        the outline three of every four aligned scans agree on is free of it.  The edge
        is then placed where the picture is half subject, half lid, to a fraction of
        a pixel, and drawn smooth.
        """
        h, w = shape
        mm = odpi / 25.4
        el = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(r) + 1,) * 2)
        soft = cv2.resize(self._agreed, (w, h), interpolation=cv2.INTER_LINEAR)
        coarse = cv2.GaussianBlur(soft, (0, 0), max(1.0, 0.1 * mm)) > 0.5
        # soft shadow of a thick subject can still widen the outline by over 1 mm
        depth = cv2.distanceTransform(np.pad(coarse.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
        inner = depth > 1.5 * mm
        outer = cv2.dilate(coarse.astype(np.uint8), el(max(2, 0.35 * mm))) > 0
        # local colour of the subject, from pixels clearly unlike the lid
        q = max(1, int(0.08 * mm))
        s = (max(1, w // q), max(1, h // q))
        small = cv2.resize(lit, s, interpolation=cv2.INTER_AREA)
        lg = np.log(np.maximum(small, 1e-3))
        lum = lg.mean(-1)
        sure = np.maximum(np.abs(lg - lum[..., None]).max(-1) / 0.10, -lum / 0.22) > 1
        sure &= cv2.resize(outer.astype(np.uint8), s, interpolation=cv2.INTER_NEAREST) > 0
        core = cv2.erode(sure.astype(np.uint8), el(1)).astype(np.float32) + 0.02 * sure
        near = lambda v: cv2.GaussianBlur(v, (0, 0), max(1.0, 0.5 * mm / q))
        F = near(small * core[..., None]) / np.maximum(near(core), 1e-5)[..., None]
        share = np.zeros((h, w), np.float32)                 # how much of a pixel is subject
        unlike = np.zeros((h, w), bool)                      # visibly not lid
        for r in range(0, h, 1024):
            part = slice(r, min(h, r + 1024))
            rows = np.arange(part.start, part.stop, dtype=np.float32)
            mx, my = np.meshgrid((np.arange(w, dtype=np.float32) + .5) * s[0] / w - .5,
                                 (rows + .5) * s[1] / h - .5)
            d = 1 - cv2.remap(F, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            size = (d * d).sum(-1)
            cover = ((1 - lit[part]) * d).sum(-1) / np.maximum(size, 1e-3)
            share[part] = np.where(size > 0.02, np.clip(cover, 0, 1), 0) * outer[part]
            unlike[part] = share[part] > 0.5
        ring = inner & (depth < 2.5 * mm)
        ring = ring if ring.sum() > 200 else coarse
        fine = (inner & ~self._bare_lid(inner & ~unlike, outer & ~unlike, coarse, depth, mm)) | unlike
        if unlike[ring].mean() < 0.85:
            # Parts are as pale as the lid.  Learn how much too wide the outline is
            # where the edge can be seen, and trim the rest by the same amount.
            rim = coarse & (depth < 1.5)
            gap = cv2.distanceTransform((~unlike).astype(np.uint8), cv2.DIST_L2, 3)[rim]
            seen = gap < 1.5 * mm
            trim = float(np.median(gap[seen])) if seen.mean() > 0.15 else 0.0
            fine = (coarse & (depth > trim)) | (unlike & coarse)
            self.log(f"  Pale subject: outline trimmed by {trim / mm:.2f} mm")
        n, lab, st, _ = cv2.connectedComponentsWithStats(fine.astype(np.uint8), connectivity=4)
        if n > 1:
            fine = lab == 1 + int(np.argmax(st[1:, 4]))
        f = np.pad(fine.astype(np.uint8), 1)
        cv2.floodFill(f, None, (0, 0), 2)
        holes = f[1:-1, 1:-1] == 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), connectivity=4)
        small = np.r_[False, st[1:, 4] < (0.6 * mm) ** 2]
        fine = fine | small[lab]
        if self.opt.holes:
            gone = cv2.morphologyEx((coarse & ~unlike).astype(np.uint8), cv2.MORPH_OPEN, el(0.15 * mm))
            n, lab, st, _ = cv2.connectedComponentsWithStats(gone, connectivity=4)
            fine &= ~np.r_[False, st[1:, 4] >= (0.6 * mm) ** 2][lab]
        return smooth_edge(fine, share, unlike, max(1.0, 0.05 * mm))

    @staticmethod
    def _bare_lid(pale, passable, coarse, depth, mm):
        """Lid that a wide shadow has put deep inside the rough outline.

        It is open to the outside and shallow. A white part of the subject reaches
        further in, or is closed off by the rest of it.
        """
        out = np.zeros(pale.shape, bool)
        n, lab, st, _ = cv2.connectedComponentsWithStats(pale.astype(np.uint8), connectivity=4)
        if n < 2:
            return out
        wide = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, int(0.05 * mm)) + 1,) * 2)
        way = cv2.morphologyEx((passable | ~coarse).astype(np.uint8), cv2.MORPH_OPEN, wide)
        _, reach = cv2.connectedComponents(way, connectivity=4)
        outside = np.unique(reach[~coarse & (way > 0)])
        open_ = np.isin(reach, outside[outside > 0])
        for i in range(1, n):
            x, y, bw, bh, _ = st[i]
            box = np.s_[y:y + bh, x:x + bw]
            here = lab[box] == i
            if depth[box][here].max() < 4 * mm and open_[box][here].any():
                out[box] |= here
        return out

    def flatten(self, z, p, q, inside, odpi):
        s = 4.0 / 25.4 * odpi
        f = min(1.0, 6 / s)
        m = inside.astype(np.float32)
        zs, ms = _resize(z * m, f), _resize(m, f)
        low = cv2.GaussianBlur(zs, (0, 0), s * f) / np.maximum(cv2.GaussianBlur(ms, (0, 0), s * f), 1e-3)
        low = cv2.resize(low, z.shape[::-1], interpolation=cv2.INTER_CUBIC) * self.opt.flatten
        lp, lq = slopes_from_height(low, inside)
        return z - low, p - lp, q - lq

    def roughness_map(self, p, q, inside, odpi):
        """Base roughness widened by relief too fine to shade individually."""
        s = 0.25 / 25.4 * odpi
        m = inside.astype(np.float32)
        b = lambda v: cv2.GaussianBlur(v * m, (0, 0), s) / np.maximum(cv2.GaussianBlur(m, (0, 0), s), 1e-3)
        var = np.maximum(b(p * p) - b(p) ** 2 + b(q * q) - b(q) ** 2, 0)
        if inside.any():
            var = np.maximum(var - np.percentile(var[inside][::17], 10), 0)
        alpha2 = self.opt.roughness ** 4 + np.minimum(0.5 * var, 0.5)
        r = np.clip(alpha2, 1e-4, 1) ** 0.25
        return np.where(inside, r, self.opt.roughness).astype(np.float32)

    def write_checks(self, folder, misfit, fixed, inside):
        folder.mkdir(exist_ok=True)
        f = min(1.0, 1600 / max(misfit.shape))
        ms = _resize(misfit * inside, f)
        heat = cv2.applyColorMap((np.clip(ms / 0.25, 0, 1) * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        save(folder / "misfit.png", heat[..., ::-1])
        save(folder / "repaired.png", _resize(fixed * inside, f))


def _crop(a, fr, value):
    """Crop with out-of-frame area filled by ``value`` (None repeats the edge)."""
    y0, y1, x0, x1 = (int(v) for v in fr)
    h, w = a.shape[:2]
    pads = (max(0, -y0), max(0, y1 - h), max(0, -x0), max(0, x1 - w))
    out = a[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
    if any(pads):
        mode = cv2.BORDER_REPLICATE if value is None else cv2.BORDER_CONSTANT
        v = 0 if value is None else value
        out = cv2.copyMakeBorder(out, *pads, mode, value=[v] * 4)
    return np.ascontiguousarray(out)


def onto_edge(v, inside, alpha):
    """Carry values from inside the outline to the partly covered pixels along it."""
    rim = (alpha > 0) & ~inside
    weight = cv2.blur(inside.astype(np.float32), (5, 5))
    return np.where(rim, cv2.blur(v, (5, 5)) / np.maximum(weight, 1e-3), v).astype(np.float32)


def smooth_edge(solid, share, seen, sigma, ramp=1.5):
    """Turn a yes-or-no outline into a smooth one that knows fractions of a pixel.

    solid: the outline.  share: how much of each pixel is subject, trusted where the
    edge itself was seen.  sigma evens out noise along the edge.  Returns 0 to 1,
    rising over `ramp` pixels across the edge.
    """
    k = np.ones((5, 5), np.uint8)
    u8 = solid.astype(np.uint8)
    band = (cv2.dilate(u8, k) > 0) & (cv2.erode(u8, k) == 0)
    trusted = cv2.erode((seen == solid).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    f = np.where(band & trusted, share, solid).astype(np.float32)
    f = cv2.GaussianBlur(f, (0, 0), sigma)
    slope = np.hypot(cv2.Scharr(f, cv2.CV_32F, 1, 0), cv2.Scharr(f, cv2.CV_32F, 0, 1)) / 32
    a = np.clip(0.5 + (f - 0.5) / np.maximum(slope * ramp, 1e-4), 0, 1)
    reach = np.ones((2 * int(np.ceil(2 * sigma)) + 3,) * 2, np.uint8)
    a[cv2.dilate(u8, reach) == 0] = 0
    a[cv2.erode(u8, reach, borderValue=1) > 0] = 1
    # hairs and tips too fine to survive the smoothing keep their own edge
    lost = solid & (cv2.dilate((a > 0.5).astype(np.uint8), np.ones((3, 3), np.uint8)) == 0)
    if lost.any():
        own = np.clip(cv2.GaussianBlur(solid.astype(np.float32), (0, 0), 0.7), 0, 1)
        a = np.where(cv2.dilate(lost.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0, np.maximum(a, own), a)
    return a


def grade(r, scans=4):
    """One plain word for the result, and the reason behind it."""
    # With eight scans a spoiled one is named by the others and leaves plenty to solve from.
    much = 0.15 if scans == 4 else 0.5
    a = r["alignment"]
    if a.get("doubt"):
        return "poor", a["doubt"]
    if a["median_px"] is None:
        return "fair", "Too little surface detail to double-check the alignment."
    if a["median_px"] <= 0.4 and (a["p95_px"] or 0) <= 1.2 and r["repaired"] < much:
        return "good", f"Scans line up to {a['median_px']:.2f} px."
    if a["median_px"] <= 1.0:
        why = (f"{r['repaired']:.0%} of the surface needed glare or shadow repair."
               if r["repaired"] >= much else
               f"Scans line up to {a['median_px']:.2f} px, with some areas off by {a['p95_px']:.1f} px.")
        return "fair", why
    return "poor", f"Scans are still {a['median_px']:.1f} px apart. Rescan without moving or bending the subject."


def report_text(s):
    lines = [f"LUMEN-PS {s['version']}   {s['created']}", "",
             f"Scans: {s['scans']}",
             f"Lamp side: {s['lamp']['side']} ({s['lamp']['mode']}, confidence {s['lamp']['confidence']:.0%}), "
             f"skew {s['lamp']['skew']:+.1f} deg",
             f"Time: {s['seconds']} s", ""]
    if s.get("double_sided"):
        lines += [f"Front/back outline overlap before sharing the cut-out: {s['pair']['outline_iou']:.2%}", ""]
    if s["options"].get("backlit"):
        lines += ["Backlit is an estimated transmission mask. White lets more light through.", ""]
    for r in s["subjects"]:
        a = r["alignment"]
        label = r["side"].title() if "side" in r else f"Subject {int(r['folder'][-2:] or 1)}"
        lines += [f"{label}: {r['size_mm'][0]} x {r['size_mm'][1]} mm, "
                  f"{r['width']} x {r['height']} px at {r['dpi']:.0f} dpi",
                  f"  Quality: {r['quality']}. {r['quality_note']}",
                  f"  Measured turns: {', '.join(f'{t:.2f}' for t in r['turns'])} deg clockwise",
                  f"  Alignment check: median {a['median_px']} px, 95% under {a['p95_px']} px",
                  f"  Bending corrected: up to {max(r['bend_px'])} px",
                  f"  Colour line offset removed: red {r['color_shift_px'][0]} px, blue {r['color_shift_px'][1]} px",
                  f"  Glare or shadow repaired: {r['repaired']:.1%} of the surface",
                  f"  Height range: {r['height_range_mm']:.3f} mm (at relief strength {s['options']['relief']})", ""]
    if s["warnings"]:
        lines += ["Notes:"] + [f"  - {w}" for w in s["warnings"]]
    return "\n".join(lines) + "\n"


def _write_summary(out, summary):
    (out / "result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out / "report.txt").write_text(report_text(summary), encoding="utf-8")


def run_pipeline(paths, out_dir, options=None, dpis=None, *, double_sided=False, progress=None, **kw):
    if not double_sided:
        return Pipeline(paths, out_dir, options, dpis, progress=progress, **kw).run()
    if len(paths) != 8:
        raise LumenError("Give four front scans followed by four back scans.")
    start = time.time()
    pair, out = FacePair(), Path(out_dir)
    sides, warnings = [], []
    for i, side in enumerate(("front", "back")):
        group = slice(4 * i, 4 * i + 4)

        def step(f, text):
            if progress:
                progress((i + f) / 2, f"{side.title()}: {text}")

        try:
            summary = Pipeline(paths[group], out / side, options, dpis[group] if dpis else None,
                               progress=step, pair=pair, **kw).run()
        except LumenError as e:
            raise LumenError(f"{side.title()} side: {e}") from None
        warnings.extend(f"{side.title()}: {w}" for w in summary["warnings"])
        sides.append(dict(summary["subjects"][0], folder=side, side=side, lamp=summary["lamp"]))
        if i == 0 and summary["lamp"]["mode"] == "auto" and summary["lamp"]["confidence"] >= .6:
            kw["usual_lamp"] = summary["lamp"]["side"]
    sides[1]["size_mm"] = sides[0]["size_mm"]
    if sides[0]["lamp"]["side"] != sides[1]["lamp"]["side"]:
        warnings.append("The lamp readings disagree. Check both faces for inverted relief and set Lamp side.")
    summary.update(scans=8, double_sided=True, subjects=sides, pair=pair.stats, warnings=warnings,
                   lamp=sides[0]["lamp"], seconds=round(time.time() - start, 1))
    _write_summary(out, summary)
    if progress:
        progress(1., "Finished")
    return summary
