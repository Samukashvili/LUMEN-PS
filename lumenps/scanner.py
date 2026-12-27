"""Windows (WIA) flatbed capture, for any brand.

Only what a driver says it offers is asked of it, and what it reports back is
what counts: resolutions differ, areas get rounded, some settings are missing.
Verified on an HP LaserJet M1132, which snaps areas to multiples of 8 pixels.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np

from . import wia2
from .errors import LumenError

XRES, YRES, XPOS, YPOS, XEXT, YEXT = "6147", "6148", "6149", "6150", "6151", "6152"
BRIGHTNESS, CONTRAST = "6154", "6155"
DATATYPE, DEPTH, INTENT = "4103", "4104", "6146"
ITEM_NAME, CATEGORY = "4098", "4125"
HANDLING_CAPS, HANDLING = "3086", "3088"         # paper feeder or glass, on devices with both
FEEDER, FLATBED = 1, 2
GLASS_ITEM = "FB607B1F-43F3-488B-855B-FB703EC342A6"
FEEDER_ITEM = "FE131934-F84C-42AD-8DA4-6129CDDD7288"
COLOR, COLOR_BITS = 3, 24
FORMAT_BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
COMMON_DPI = (75, 100, 150, 200, 300, 600, 1200, 2400, 4800)
CHOICE = Path(__file__).resolve().parents[1] / ".lumen-ps" / "scanner.txt"   # when several are connected
BUSY, WARMING_UP = 0x80210006, 0x80210007
WAIT_S = 60                  # how long to wait for a busy or warming scanner
WIA_ERRORS = {
    0x80210002: "Paper is jammed in the scanner. Clear it, then scan again.",
    0x80210005: "The scanner is switched off or disconnected. Switch it on, then scan again.",
    BUSY: "The scanner is busy. Wait for it to finish and close other scanning software, then scan again.",
    WARMING_UP: "The scanner is still warming up. Wait a moment, then scan again.",
    0x80210008: "The scanner needs attention. Check its display and lid, then scan again.",
    0x80210009: "The scanner was disconnected. Check the cable, then scan again.",
    0x8021000A: "The connection to the scanner was lost. Check the cable, then scan again.",
    0x8021000D: "Another program is using the scanner. Close it, then scan again.",
    0x80210015: "No scanner found. Check that it is switched on and connected.",
    0x80210016: "The scanner reports an open cover. Close it, then scan again.",
}


def _com():
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except ImportError:
        raise LumenError("Scanning needs the pywin32 package on Windows. "
                         "You can still import scans from files.") from None


def _prop(item, pid):
    for p in item.Properties:
        if str(p.PropertyID) == pid:
            return p
    raise KeyError(pid)


def _set(item, pid, value):
    p = _prop(item, pid)
    p.Value = value
    return p.Value


def _get(item, pid):
    return _prop(item, pid).Value


def _max(item, pid):
    p = _prop(item, pid)
    try:
        return int(p.SubTypeMax)
    except Exception:
        return int(p.Value)


def _maybe(item, pid):
    try:
        return _get(item, pid)
    except Exception:
        return None


def _name(dev):
    return next((str(p.Value) for p in dev.Properties if p.Name in ("Name", "Description")), "Flatbed scanner")


def _scanners():
    """[(id, name, device info)] of every connected scanner; cameras are left out."""
    import win32com.client

    infos = win32com.client.Dispatch("WIA.DeviceManager").DeviceInfos
    found = []
    for i in range(1, infos.Count + 1):
        d = infos.Item(i)
        if int(getattr(d, "Type", 1)) == 1:                  # 1 = scanner
            found.append((str(getattr(d, "DeviceID", i)), _name(d), d))
    if not found:
        raise LumenError("No scanner found. Check that it is switched on and connected.")
    return found


def _chosen(found):
    """The scanner picked earlier if it is there, otherwise the first one."""
    try:
        sid, name = CHOICE.read_text(encoding="utf-8").splitlines()[:2]
    except (OSError, ValueError):
        return found[0]
    # Windows may renumber a scanner on another USB port, so the name counts too.
    return next((f for f in found if f[:2] == (sid, name)), None) \
        or next((f for f in found if f[1] == name), found[0])


def choose(sid):
    """Use this scanner from now on."""
    _com()
    got = next((f for f in _scanners() if f[0] == sid), None)
    if not got:
        raise LumenError("That scanner is no longer connected.")
    CHOICE.parent.mkdir(parents=True, exist_ok=True)
    CHOICE.write_text(f"{got[0]}\n{got[1]}\n", encoding="utf-8")


def _glass(dev):
    """The flatbed part of a device.  Office machines may also have a paper feeder."""
    caps = _maybe(dev, HANDLING_CAPS)
    no_glass = LumenError("This scanner only has a paper feeder. LUMEN-PS needs one with a glass plate.")
    if isinstance(caps, int) and caps & FEEDER and not caps & FLATBED:
        raise no_glass
    try:
        _set(dev, HANDLING, FLATBED)
    except Exception:
        pass                                                 # nothing to choose on this device

    def rank(item):
        kind = f"{_maybe(item, CATEGORY) or ''} {_maybe(item, ITEM_NAME) or ''}".upper()
        return 0 if GLASS_ITEM in kind or "FLATBED" in kind else 2 if FEEDER_ITEM in kind or "FEEDER" in kind else 1
    items = [dev.Items.Item(i) for i in range(1, dev.Items.Count + 1)]
    best = min(items, key=rank, default=None)
    if best is None or rank(best) == 2:
        raise no_glass
    return best


def dpi_choices(p):
    """Resolutions offered by a WIA resolution property (list or range)."""
    try:
        if int(p.SubType) == 1:
            lo, hi, step = int(p.SubTypeMin), int(p.SubTypeMax), int(p.SubTypeStep)
            if lo > hi or step <= 0:
                return []
            return sorted(v for v in {*COMMON_DPI, lo, hi, int(p.Value)}
                          if lo <= v <= hi and (v - lo) % step == 0)
        return sorted(int(v) for v in p.SubTypeValues)
    except Exception:
        try:
            return [int(p.Value)]
        except Exception:
            return []


def _resolutions(item):
    """Resolutions offered in both directions."""
    x, y = (dpi_choices(_prop(item, p)) for p in (XRES, YRES))
    return [d for d in x if d in y] or x


def nearest(dpi, offered):
    return min(offered, key=lambda d: (abs(math.log(d / dpi)), d)) if offered and dpi not in offered else dpi


def status():
    """Scanner state for the UI.  Never raises."""
    devices, sid = [], None
    off = lambda note: dict(connected=False, name=None, dpi=[], note=note, id=sid, devices=devices)
    try:
        _com()
        found = _scanners()
        devices = [dict(id=f[0], name=f[1]) for f in found]
        sid, name, info = _chosen(found)
        return dict(connected=True, name=name, dpi=_resolutions(_glass(info.Connect())), note=None,
                    id=sid, devices=devices)
    except LumenError as e:
        return off(str(e))
    except Exception as e:
        if _code(e) in WIA_ERRORS:
            return off(WIA_ERRORS[_code(e)])
        return off(f"The scanner is not responding ({_short(e)}). Close other scanning "
                         "software, then check again.")


def _code(e):
    """The WIA error number inside a COM error, or None."""
    info = getattr(e, "excepinfo", None)
    for c in ((info[5] if info and len(info) > 5 else None), getattr(e, "hresult", None)):
        if isinstance(c, int) and (c & 0xFFFFFFFF) >> 16 == 0x8021:
            return c & 0xFFFFFFFF
    return None


def _short(e):
    code = _code(e)
    if code:
        return f"scanner error {code:08X}"
    text = " ".join(str(e).split())
    return text[:140] or type(e).__name__


def scan(out_path, dpi, area_mm=None, progress=None):
    """Scan to a lossless PNG with driver enhancements at their neutral values.

    ``area_mm`` is (x, y, w, h) on the glass or None for everything.  A dpi the
    scanner does not offer becomes the nearest one.  Returns the true dpi, the
    scanned rectangle and the scanner's name.  Waits while the scanner is busy, for
    example while its head returns from the quick look.  ``progress`` is told how
    much has arrived, from 0 to 1.
    """
    until = time.monotonic() + WAIT_S
    while True:
        try:
            return _scan(out_path, dpi, area_mm, progress)
        except LumenError:
            raise
        except Exception as e:
            code = _code(e)
            if code in (BUSY, WARMING_UP) and time.monotonic() < until:
                time.sleep(2)
                continue
            if code:
                raise LumenError(WIA_ERRORS.get(code) or f"The scan failed ({_short(e)}). Switch the "
                                 "scanner off and on, then scan again.") from e
            raise


def _transfer(sid, item, path, progress):
    """Fetch the picture and return the final settings by property number."""
    wanted = (INTENT, DATATYPE, DEPTH, XRES, YRES, XPOS, YPOS, XEXT, YEXT, BRIGHTNESS, CONTRAST)
    values = {int(p): v for p in wanted if isinstance(v := _maybe(item, p), int)}
    try:
        return wia2.download(sid, values, path, progress)
    except Exception as e:
        if _code(e):                                         # the scanner itself has a problem
            raise
        first = e
    path.unlink(missing_ok=True)
    try:
        item.Transfer(FORMAT_BMP).SaveFile(str(path))        # the older way
    except Exception as e:
        if _code(e):
            raise
        raise LumenError(f"Windows could not fetch the picture ({_short(first)}; {_short(e)}). Restart the "
                         "computer, then scan again. You can also scan with another program and import "
                         "the files.") from e
    return values


def _scan(out_path, dpi, area_mm, progress):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _com()
    sid, name, info = _chosen(_scanners())
    item = _glass(info.Connect())
    # Drivers differ in which of these they listen to: the HP reports 24-bit colour
    # and still sends grey until the intent says colour.  The picture is checked below.
    for pid, v in ((INTENT, 1), (DATATYPE, COLOR), (DEPTH, COLOR_BITS)):
        try:
            _set(item, pid, v)
        except Exception:
            pass
    dpi = nearest(dpi, _resolutions(item))
    # Resolution first: positions and sizes are pixels at the current dpi.
    _set(item, XRES, dpi)
    _set(item, YRES, dpi)
    _set(item, XPOS, 0)
    _set(item, YPOS, 0)
    xmax, ymax = _max(item, XEXT), _max(item, YEXT)
    if area_mm:
        px = [int(round(v / 25.4 * dpi)) for v in area_mm]
        x, y = min(max(px[0], 0), xmax - 8), min(max(px[1], 0), ymax - 8)
        place = [(XPOS, x), (YPOS, y)]
        # whole blocks of 8, so the driver's own rounding can never run off the glass
        fit = lambda want, room: max(8, min(-(-want // 8), room // 8) * 8)
        size = [(XEXT, fit(px[2], xmax - x)), (YEXT, fit(px[3], ymax - y))]
        try:                                                 # the order proven on the HP M1132
            for pid, v in place + size:
                _set(item, pid, v)
        except Exception:                                    # stricter drivers: shrink, then move
            for pid, v in size + place:
                _set(item, pid, v)
    else:
        _set(item, XEXT, xmax)
        _set(item, YEXT, ymax)
    for pid in (BRIGHTNESS, CONTRAST):
        # The driver's own default is neutral; without one, the middle of its range.
        try:
            p = _prop(item, pid)
            try:
                p.Value = int(p.SubTypeDefault)
            except Exception:
                p.Value = (int(p.SubTypeMin) + int(p.SubTypeMax)) // 2
        except Exception:
            pass                                             # not offered by every driver
    bmp = out_path.with_suffix(".bmp")
    bmp.unlink(missing_ok=True)
    try:
        got = _transfer(sid, item, bmp, progress)
        rx, ry = float(got[int(XRES)]), float(got[int(YRES)])
        rect = [got[int(p)] * 25.4 / r for p, r in ((XPOS, rx), (YPOS, ry), (XEXT, rx), (YEXT, ry))]
        with Image.open(bmp) as im:
            if im.mode in ("1", "L"):
                raise LumenError("The scanner sent a picture without colour. "
                                 "Set it to colour in its own settings, then scan again.")
            arr = np.asarray(im.convert("RGB"))
        Image.fromarray(arr).save(out_path, format="PNG", compress_level=1, dpi=(rx, ry))
    finally:
        bmp.unlink(missing_ok=True)
    return dict(dpi=int(rx), area_mm=[float(v) for v in rect], width=arr.shape[1], height=arr.shape[0],
                scanner=name)


def find_area(path, dpi, padding_mm=10.0):
    """Rectangle around everything on the glass, from a quick low-resolution scan.

    Returns (x, y, w, h) in mm, or None when the whole bed should be scanned.
    """
    from .pipeline import load_scan
    from .segment import analyse

    img = load_scan(path)
    a = analyse(img, dpi)
    ys, xs = np.nonzero(a.labels)
    if not ys.size:
        return None
    k = a.ds * 25.4 / dpi
    h, w = img.shape[0] * 25.4 / dpi, img.shape[1] * 25.4 / dpi
    x0, y0 = max(0.0, xs.min() * k - padding_mm), max(0.0, ys.min() * k - padding_mm)
    x1, y1 = min(w, (xs.max() + 1) * k + padding_mm), min(h, (ys.max() + 1) * k + padding_mm)
    if (x1 - x0) * (y1 - y0) > 0.92 * w * h:
        return None
    return x0, y0, x1 - x0, y1 - y0
