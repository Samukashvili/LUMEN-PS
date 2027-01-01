"""Session library: one folder per subject.

    sessions/<id>/session.json    name, scans, options, last result
    sessions/<id>/scans/k0..k3.png    up to k7 with eight scans
    sessions/<id>/out/            finished maps
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import Options
from .errors import LumenError

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = Path(os.environ.get("LUMENPS_SESSIONS") or ROOT / "sessions")
ROLES = tuple(f"k{i}" for i in range(8))
COUNTS = (4, 8)                                            # scans per session
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")
_lock = threading.RLock()

STANDARD_DPI = (75, 100, 150, 200, 300, 400, 600, 800, 1200, 2400, 4800)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def folder(sid):
    if not _ID.match(sid or ""):
        raise LumenError("Session not found.")
    return SESSIONS / sid


def scan_path(sid, role):
    if role not in ROLES:
        raise LumenError("Unknown scan slot.")
    return folder(sid) / "scans" / f"{role}.png"


def roles(m):
    """The scan slots this session uses."""
    return ROLES[:m["scan_count"]]


def face_roles(m, role):
    """Only compare angles within one face, even when importing out of order."""
    if m["double_sided"]:
        return ROLES[:4] if role in ROLES[:4] else ROLES[4:]
    return roles(m)


def comparisons(m, role):
    group = face_roles(m, role)
    def source(r):
        return str(scan_path(m["id"], r)), m["capture_dpis"].get(r) or 1200
    first = group[0]
    if role == first:
        return None, {r: source(r) for r in group[1:] if m["scans"][r]}, len(group)
    return source(first) if m["scans"][first] else None, {}, len(group)


def check_slot(m, role):
    if role not in roles(m):
        raise LumenError("Unknown scan slot.")


def out_dir(sid):
    return folder(sid) / "out"


def load(sid):
    p = folder(sid) / "session.json"
    with _lock:
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise LumenError("Session not found.") from None
        except json.JSONDecodeError:
            raise LumenError("This session's record is damaged. Its scans are still on disk.") from None
    return _upgrade(meta)


def _upgrade(m):
    """Read sessions written by older versions without rewriting them on disk."""
    scans = m.get("scans") or {}
    m.setdefault("name", m.get("id", "Untitled"))
    m.setdefault("double_sided", False)
    if m.get("scan_count") not in COUNTS:
        m["scan_count"] = 4
    m["scans"] = {r: bool(scans.get(r)) and scan_path(m["id"], r).exists() for r in roles(m)}
    m.setdefault("options", {})
    old = (m.get("config_overrides") or {}).get("capture") or {}
    m.setdefault("capture", {"dpi": int(old.get("dpi") or 1200),
                             "auto_area": bool((old.get("smart_roi") or {}).get("enabled", True))})
    m.setdefault("capture_dpis", {})
    m.setdefault("capture_sources", {})
    m.setdefault("checks", {})
    m.setdefault("output_dir", None)
    r = m.get("result")
    if r and "subjects" not in r:
        m["result"], m["outdated"] = None, True              # maps from the old engine
    # A run or scan that was cut short by closing the app is not "processing".
    ready = all(m["scans"].values())
    m["status"] = "done" if m.get("result") and ready else "ready" if ready else "capturing"
    return m


def save(meta):
    meta = {k: v for k, v in meta.items() if k not in ("status", "busy", "thumb")}
    meta["updated"] = _now()
    p = folder(meta["id"]) / "session.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with _lock:
        tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    return load(meta["id"])


def listing():
    out = []
    if SESSIONS.exists():
        for d in SESSIONS.iterdir():
            if (d / "session.json").exists() and _ID.match(d.name):
                try:
                    out.append(load(d.name))
                except (LumenError, KeyError, OSError):
                    continue
    return sorted(out, key=lambda m: m.get("created") or "", reverse=True)


def _clean_name(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise LumenError("Enter a name.")
    if len(name) > 80:
        raise LumenError("Use 80 characters or fewer for the name.")
    return name


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-") or "scan"


def export_name(m):
    """Name for downloads and copies: the current name plus the session's time stamp."""
    stamp = re.search(r"\d{8}-\d{6}(-\d+)?$", m["id"])
    return f"{_slug(m['name'])}-{stamp.group(0)}" if stamp else m["id"]


def create(name, capture=None):
    name = _clean_name(name)
    base = f"{_slug(name)}-{time.strftime('%Y%m%d-%H%M%S')}"
    sid, n = base, 2
    while folder(sid).exists():
        sid, n = f"{base}-{n}", n + 1
    (folder(sid) / "scans").mkdir(parents=True)
    return save(dict(id=sid, name=name, created=_now(), scans={}, options={}, result=None,
                     capture=capture or {"dpi": 1200, "auto_area": True}))


def update(sid, patch):
    with _lock:
        m = load(sid)
        if "name" in patch:
            m["name"] = _clean_name(patch["name"])
        if "options" in patch:
            defaults = Options().to_dict()
            chosen = Options.from_dict(patch["options"]).to_dict()
            m["options"] = {k: v for k, v in chosen.items() if v != defaults[k]}
        if "capture" in patch:
            c = patch["capture"] or {}
            try:
                dpi = int(c.get("dpi", m["capture"]["dpi"]))
            except (TypeError, ValueError):
                raise LumenError("Choose a valid resolution.") from None
            if not 50 <= dpi <= 9600:
                raise LumenError("Choose a valid resolution.")
            m["capture"] = dict(dpi=dpi, auto_area=bool(c.get("auto_area", m["capture"]["auto_area"])))
        both = patch.get("double_sided", m["double_sided"])
        if not isinstance(both, bool):
            raise LumenError("Double-sided scanning must be on or off.")
        changed = both != m["double_sided"]
        default_count = (8 if both else 4) if changed else m["scan_count"]
        n = patch.get("scan_count", default_count)
        if type(n) is not int or n not in COUNTS:
            raise LumenError("Choose 4 or 8 scans.")
        if both and n != 8:
            raise LumenError("Double-sided scanning takes four scans per side.")
        if changed or n != m["scan_count"]:
            if any(m["scans"][r] for r in roles(m)[4:]):
                raise LumenError("Remove scans 5 to 8 first, then change the scanning mode.")
            m["double_sided"] = both
            m["scan_count"] = n
            for c in m["checks"].values():                 # what counts as the same angle has changed
                if c and (c.get("same") or any(t.startswith("Same angle") for t in c.get("versus", []))):
                    c.update(ok=True, same=False, versus=[])
        if "output_dir" in patch:
            raw = str(patch["output_dir"] or "").strip().strip('"')
            if raw:
                p = Path(os.path.expandvars(raw)).expanduser()
                if not p.is_absolute():
                    raise LumenError("Use a full folder path, such as D:\\Textures.")
                if p.resolve() == SESSIONS.resolve() or SESSIONS.resolve() in p.resolve().parents:
                    raise LumenError("Choose a folder outside the LUMEN-PS sessions folder.")
                raw = str(p)
            m["output_dir"] = raw or None
        return save(m)


def store_scan(sid, role, temp, *, dpi, area=None, source="scanner", check=None, others=None,
               scanner=None):
    """Swap a finished scan into place.  The old one survives until this moment.

    ``others`` updates the checks when the first scan of a side has changed.
    """
    dest = scan_path(sid, role)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        os.replace(temp, dest)
        m = load(sid)
        m["scans"][role] = True
        m["capture_dpis"][role] = dpi
        m.setdefault("capture_rois", {})[role] = area
        m["capture_sources"][role] = source
        if source == "scanner":
            m["scanner"] = scanner
        m["checks"][role] = check
        for r, new in (others or {}).items():
            m["checks"][r] = {**(m["checks"].get(r) or {"messages": []}), **new}
        m["result"] = None
        return save(m)


def keep_scan(sid, role):
    """The user looked at a warned scan and says it is fine.  Their word counts."""
    with _lock:
        m = load(sid)
        check_slot(m, role)
        if not m["scans"][role]:
            raise LumenError("That scan is not there yet.")
        c = m["checks"].get(role) or {}
        group = face_roles(m, role)
        turns = [0.0 if r == group[0] else (m["checks"].get(r) or {}).get("turn")
                 for r in group if r != role and m["scans"][r]]
        near, mine = (45 if len(group) == 4 else 20), c.get("turn")
        if mine is not None and any(t is not None and abs((mine - t + 180) % 360 - 180) < near for t in turns):
            mine = None                                    # the measured angle was the mistake
        m["checks"][role] = {**c, "ok": True, "turn": mine, "same": False, "over": False,
                             "versus": [], "messages": [], "accepted": True}
        return save(m)


def remove_scan(sid, role):
    with _lock:
        m = load(sid)
        check_slot(m, role)
        scan_path(sid, role).unlink(missing_ok=True)
        m["scans"][role] = False
        for key in ("capture_dpis", "capture_rois", "capture_sources", "checks"):
            (m.get(key) or {}).pop(role, None)
        group = face_roles(m, role)
        if role == group[0]:
            for r in group[1:]:
                c = m["checks"].get(r)
                if c:
                    c.update(ok=True, turn=None, sure=False, same=False, over=False, versus=[])
        m["result"] = None
        return save(m)


def usual_lamp(m):
    """Lamp side this scanner showed most recently, for scans that cannot tell by themselves.

    Only scans taken by the app with the same scanner count: another one may have
    its lamp on the other side, and imported files may come from anywhere.
    """
    scanned = lambda s: all(s["capture_sources"].get(r) == "scanner" for r in roles(s))
    if not scanned(m):
        return None
    for s in listing():
        got = (s.get("result") or {}).get("lamp") or {}
        if s["id"] == m["id"] or not scanned(s) or s.get("scanner") != m.get("scanner"):
            continue
        if got.get("mode") == "manual" and not got.get("crossed"):
            return got["side"]
        if got.get("mode") == "auto" and got.get("confidence", 0) >= 0.6:
            return got["side"]
    return None


def set_result(sid, result):
    with _lock:
        m = load(sid)
        m["result"] = result
        m.pop("outdated", None)
        return save(m)


def delete(sid):
    """Delete a session's own folder.  Copies saved elsewhere are never touched."""
    root = folder(sid).resolve()
    if root.parent != SESSIONS.resolve() or not root.exists():
        raise LumenError("Session not found.")
    shutil.rmtree(root)


def guess_dpi(width, height, stated=None):
    """Resolution of an imported scan: file metadata, else recognise a full page."""
    if stated and stated > 96.5:                           # 72 and 96 are placeholders
        return int(round(stated)), "file"
    short, long = sorted((width, height))
    for page in ((8.268, 11.693), (8.5, 11.0), (8.5, 11.69), (8.5, 14.0), (11.693, 16.535)):
        for dpi in STANDARD_DPI:
            if abs(short / dpi - page[0]) < 0.06 and abs(long / dpi - page[1]) < 0.09:
                return dpi, "page size"
    return None, None


def import_scan(sid, role, source_path):
    """Normalise an external image to the session's PNG.  Returns (temp, dpi, note)."""
    import cv2
    from PIL import Image

    from .pipeline import load_scan
    m = load(sid)
    img = load_scan(source_path)
    h, w = img.shape[:2]
    if min(h, w) < 64:
        raise LumenError("That image is too small to be a scan.")
    stated = None
    try:
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(source_path) as im:
            stated = float((im.info.get("dpi") or (0,))[0]) or None
    except Exception:
        pass
    dpi, how = guess_dpi(w, h, stated)
    if dpi is None:
        known = [d for d in m["capture_dpis"].values() if d]
        dpi, how = (known[0], "other scans") if known else (int(m["capture"]["dpi"]), "session setting")
    temp = scan_path(sid, role).with_name(f".{role}.import.png")
    temp.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img[..., ::-1], [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise LumenError("The image could not be stored.")
    temp.write_bytes(buf.tobytes())
    return temp, dpi, how
