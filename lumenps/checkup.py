"""Quick check of a single scan right after it is captured or imported.

Everything said here is advice.  It never stops anyone from going on.
"""
from __future__ import annotations

import numpy as np

from .parallel import each
from .pipeline import APART, load_scan
from .registration import _resize, likely_turns, recognise, rigid_search
from .segment import analyse

UNRELATED = dict(ok=True, turn=None, sure=False, same=False, over=False, accepted=False, versus=[])


def _thumb(a, item=None):
    """Brightness and outline of everything on the glass, or of one item."""
    lab = a.labels > 0 if item is None else a.labels == item
    ys, xs = np.nonzero(lab)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    img = np.pad(np.exp(a.delta[y0:y1, x0:x1].mean(-1)), 4, mode="edge")
    return img, np.pad(lab[y0:y1, x0:x1], 4), (a.dpi / a.ds)


def _rough(first, second, size):
    """Likeness and turn of two thumbnails, the whole search, and the mirror image on request."""
    (ti, tm, td), (ci, cm, cd) = first, second
    f = min(1.0, size / max(ti.shape))
    g = f * td / cd
    one, two = _resize(ti, f), _resize(ci, g)
    m1, m2 = _resize(tm.astype(np.float32), f) > 0.5, _resize(cm.astype(np.float32), g) > 0.5
    s = rigid_search([one, two], [m1, m2], step_deg=4.0)[1]
    mirrored = lambda: rigid_search([one[:, ::-1].copy(), two], [m1[:, ::-1].copy(), m2], step_deg=4.0)[1]["score"]
    return s["score"], float((s["rotation"] + 180) % 360 - 180), s, mirrored


def _match(first, second, size):
    """How ``second`` is turned against ``first``.

    Returns the likeness, the turn, whether that turn is certain, whether it is at
    least clearly the best, and the likeness of the mirror image on request.
    """
    score, turn, s, mirrored = _rough(first, second, size)
    seen = recognise(first[:2], second[:2], likely_turns(s))
    return score, seen["rotation"] if seen else turn, bool(seen), bool(seen) or s["margin"] > 0.1, mirrored


def _same_angle(sure):
    return f"{'Looks like' if sure else 'Might be'} the same angle as the first scan of this side."


def check_scan(path, dpi, reference=None, scans=4):
    """What the scan shows, and how it relates to scan 1 (``reference`` = path, dpi).

    ``scans`` is how many the session is made of, 4 or 8."""
    a = analyse(load_scan(path), dpi)
    out = dict(UNRELATED, subjects=a.count, messages=[])
    if a.count == 0:
        out.update(ok=False, messages=["Nothing was found on the glass."])
        return out
    lab = a.labels > 0
    if lab[0].any() or lab[-1].any() or lab[:, 0].any() or lab[:, -1].any():
        out["messages"].append("The subject touches the edge of the scan and may be cut off.")
    if a.clipped > 0.02:
        out["messages"].append(f"{a.clipped:.0%} of the subject is pure white, so relief is lost there.")
    if reference:
        out.update(_compare(analyse(load_scan(reference[0]), reference[1]), a, scans))
    return out


def recheck(others, reference, scans=4):
    """Compare the later scans with a new scan 1.  ``others`` = {role: (path, dpi)}."""
    if not others:
        return {}
    r = analyse(load_scan(reference[0]), reference[1])
    found = each(lambda o: _compare(r, analyse(load_scan(o[0]), o[1]), scans), others.values(), 3)
    return dict(zip(others, found))


def _compare(r, a, scans):
    """Turn of ``a`` against scan 1 (``r``), and whether both show the same face."""
    out = dict(UNRELATED, versus=[])
    if not r.count or not a.count:
        return out
    if min(r.count, a.count) > 1:
        return _compare_items(r, a, out, scans)
    score, turn, sure, clear, mirrored = _match(_thumb(r), _thumb(a), 220)
    out.update(score=round(score, 3), sure=sure)
    # A flipped subject matches its mirror image clearly better.  Half a turn apart the
    # light comes from opposite sides, which alone can favour the mirror image a little.
    if not sure and score < 0.55 and a.count == r.count == 1:
        out["over"] = mirrored() > score + (0.15 if abs(turn) < 135 else 0.25)
    if clear or out["over"]:                                 # otherwise it fits several ways: say nothing
        out["turn"] = round(turn, 1)
    if out["over"]:
        out.update(ok=False, versus=["This might be the other side of the subject."])
    elif clear and abs(turn) < APART[scans]:
        out.update(ok=False, same=True, versus=[_same_angle(sure)])
    elif not sure and score < 0.35:
        out["versus"].append("Not sure this is the subject from the first scan of this side.")
    return out


def _compare_items(r, a, out, scans):
    """Several items may each have been turned where they lay, so judge them one by one."""
    from scipy.optimize import linear_sum_assignment
    if a.count != r.count:
        out["versus"].append(f"The first scan of this side shows {r.count} items, this one {a.count}. "
                             "Items missing from any scan are skipped.")
    one = [_thumb(r, i) for i in range(1, r.count + 1)]
    two = [_thumb(a, i) for i in range(1, a.count + 1)]
    area = lambda t: t[1].sum() / t[2] ** 2
    pairs = [(i, j) for i in range(len(one)) for j in range(len(two))
             if abs(np.log(area(one[i]) / area(two[j]))) < 0.45]
    score, turn = np.full((len(one), len(two)), -1.0), np.zeros((len(one), len(two)))
    for (i, j), (sc, t) in zip(pairs, each(lambda p: _rough(one[p[0]], two[p[1]], 110)[:2], pairs, 6)):
        score[i, j], turn[i, j] = sc, t
    sure = [(i, j) for i, j in zip(*linear_sum_assignment(-score)) if score[i, j] > 0.4]
    if not sure:
        out["versus"].append("Not sure these are the items from the first scan of this side.")
        return out
    turns = np.array([turn[i, j] for i, j in sure])
    if (np.abs(turns) < APART[scans]).mean() > 0.5:          # look closer before saying so
        close = [_match(one[i], two[j], 220) for i, j in sure]
        turns = np.array([c[1] for c in close])
        if (np.abs(turns) < APART[scans]).mean() > 0.5:
            out.update(ok=False, same=True, versus=[_same_angle(all(c[2] for c in close))])
    # One figure only if everything was turned together, as on a sheet of paper.
    middle = np.degrees(np.angle(np.exp(1j * np.radians(turns)).mean()))
    if (np.abs((turns - middle + 180) % 360 - 180) < 20).all():
        out["turn"] = round(float(middle), 1)
    out["score"] = round(float(np.median([score[i, j] for i, j in sure])), 3)
    return out
