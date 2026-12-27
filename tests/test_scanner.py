"""Capture path against fake WIA drivers: one like the HP M1132, and others that differ from it."""
import sys
import types

import numpy as np
import pytest
from PIL import Image

from lumenps import scanner
from lumenps.errors import LumenError

BED_MM = (216.0, 297.0)


class Prop:
    def __init__(self, pid, value, lo=None, hi=None, on_set=None, values=None):
        self.PropertyID, self._v, self.Name = pid, value, str(pid)
        self.SubTypeMin, self.SubTypeMax, self._on, self._values = lo, hi, on_set, values
        self.SubType = 2 if values else 1
        self.SubTypeStep = 1

    @property
    def SubTypeValues(self):
        return self._values

    @property
    def Value(self):
        return self._v

    @Value.setter
    def Value(self, v):
        if self._values and v not in self._values:
            raise ValueError("not offered")
        if self.SubTypeMax is not None and not self.SubTypeMin <= v <= self.SubTypeMax:
            raise ValueError("The parameter is incorrect.")
        self._v = v
        if self._on:
            self._on()


class Item:
    """A bed with a dark square 60 mm from the left and 100 mm from the top."""

    def __init__(self, strict=False):
        self.strict = strict
        self.p = {}
        add = lambda pid, *a, **k: self.p.__setitem__(pid, Prop(pid, *a, **k))
        add(4103, 0), add(4104, 0)
        add(6147, 200, values=[75, 200, 600], on_set=self.bed)
        add(6148, 200, values=[75, 200, 600], on_set=self.bed)
        add(6149, 0, 0, 10 ** 6, on_set=self.snap), add(6150, 0, 0, 10 ** 6, on_set=self.snap)
        add(6151, 1, 1, 10 ** 6, on_set=self.snap), add(6152, 1, 1, 10 ** 6, on_set=self.snap)
        add(6154, 0, 0, 12), add(6155, 0, 0, 12)
        self.bed()
        self.Properties = list(self.p.values())

    def bed(self):
        for ext, res, mm in ((6151, 6147, BED_MM[0]), (6152, 6148, BED_MM[1])):
            self.p[ext].SubTypeMax = int(mm / 25.4 * self.p[res]._v) // 8 * 8
            self.p[ext]._v = self.p[ext].SubTypeMax

    def snap(self):
        for pos, ext in ((6149, 6151), (6150, 6152)):
            e = self.p[ext]
            e._v = -(-e._v // 8) * 8                         # the driver rounds sizes up to 8 px
            if self.p[pos]._v + e._v > e.SubTypeMax:
                if self.strict:
                    raise ValueError("The parameter is incorrect.")
                e._v = (e.SubTypeMax - self.p[pos]._v) // 8 * 8

    def Transfer(self, fmt):
        dpi = self.p[6147]._v
        y, x = np.mgrid[:self.p[6152]._v, :self.p[6151]._v]
        mx, my = (x + self.p[6149]._v) * 25.4 / dpi, (y + self.p[6150]._v) * 25.4 / dpi
        img = np.full((*x.shape, 3), 246, np.uint8)
        img[(mx > 60) & (mx < 100) & (my > 100) & (my < 130)] = (60, 90, 50)
        return types.SimpleNamespace(SaveFile=lambda path: Image.fromarray(img).save(path, format="BMP"))


@pytest.fixture(params=[False, True], ids=["hp", "strict"])
def driver(monkeypatch, request):
    items = []

    class Device:
        Properties = [types.SimpleNamespace(Name="Name", Value="HP LaserJet M1130 MFP")]

        @property
        def Items(self):
            if not items or items[-1].done:
                items.append(Item(request.param))
                items[-1].done = False
            it = items[-1]
            it.done = True
            return types.SimpleNamespace(Item=lambda i: it, Count=1)

    info = types.SimpleNamespace(Type=1, Properties=Device.Properties, Connect=Device)
    camera = types.SimpleNamespace(Type=2, Properties=[types.SimpleNamespace(Name="Name", Value="Webcam")],
                                   Connect=None)
    devices = [camera, info]
    mgr = types.SimpleNamespace(DeviceInfos=types.SimpleNamespace(
        Item=lambda i: devices[i - 1], Count=len(devices)))
    client = types.ModuleType("win32com.client")
    client.Dispatch = lambda name: mgr
    pkg = types.ModuleType("win32com")
    pkg.client = client
    com = types.ModuleType("pythoncom")
    com.CoInitialize = lambda: None
    for name, mod in (("win32com", pkg), ("win32com.client", client), ("pythoncom", com)):
        monkeypatch.setitem(sys.modules, name, mod)
    return types.SimpleNamespace(items=items, mgr=mgr)


@pytest.fixture(autouse=True)
def alone(monkeypatch, tmp_path):
    """No real scanner, and no choice remembered from the real app."""
    def refuse(*a):
        raise scanner.wia2.WiaError("Test", -2147024891)
    monkeypatch.setattr(scanner.wia2, "download", refuse)
    monkeypatch.setattr(scanner, "CHOICE", tmp_path / "prefs/scanner.txt")


def test_status_lists_resolutions_and_skips_cameras(driver):
    s = scanner.status()
    assert s["connected"] and s["name"].startswith("HP") and s["dpi"] == [75, 200, 600]


def test_no_scanner_is_explained(driver):
    driver.mgr.DeviceInfos.Count = 0
    s = scanner.status()
    assert not s["connected"] and "switched on" in s["note"]
    with pytest.raises(LumenError):
        scanner.scan("x.png", 200)


def test_quick_look_then_detail_scan_frames_the_subject(driver, tmp_path):
    quick = tmp_path / "quick.png"
    info = scanner.scan(quick, 75)
    area = scanner.find_area(quick, info["dpi"])
    x, y, w, h = area
    assert abs(x - 50) < 1.5 and abs(y - 90) < 1.5       # 10 mm of space around the square
    assert abs(w - 60) < 3 and abs(h - 50) < 3
    out = tmp_path / "k0.png"
    info = scanner.scan(out, 600, area)
    img = np.asarray(Image.open(out))
    assert img.shape[:2] == (info["height"], info["width"])
    dark = np.nonzero(img[..., 0] < 128)
    left = info["area_mm"][0] + dark[1].min() * 25.4 / 600
    top = info["area_mm"][1] + dark[0].min() * 25.4 / 600
    assert abs(left - 60) < 0.1 and abs(top - 100) < 0.1    # the reported position is true
    assert not list(tmp_path.glob("*.bmp"))


def test_driver_enhancements_are_neutral_and_colour_is_24_bit(driver, tmp_path):
    scanner.scan(tmp_path / "a.png", 75)
    p = driver.items[-1].p
    assert (p[6154].Value, p[6155].Value, p[4103].Value, p[4104].Value) == (6, 6, 3, 24)


def test_area_reaching_past_the_glass_is_trimmed(driver, tmp_path):
    info = scanner.scan(tmp_path / "a.png", 200, (180.0, 250.0, 90.0, 90.0))
    x, y, w, h = info["area_mm"]
    assert x + w <= BED_MM[0] + 1 and y + h <= BED_MM[1] + 1


def test_empty_glass_scans_everything(tmp_path):
    Image.fromarray(np.full((877, 638, 3), 246, np.uint8)).save(tmp_path / "q.png")
    assert scanner.find_area(tmp_path / "q.png", 75) is None


class ComError(Exception):
    """Shaped like pywintypes.com_error raised by the WIA automation layer."""

    def __init__(self, code):
        super().__init__(-2147352567, "Exception occurred.", (0, None, None, None, 0, code - 2 ** 32), None)
        self.hresult, self.excepinfo = -2147352567, self.args[2]


def failing(monkeypatch, *codes):
    """Transfers fail with these codes in turn, then work."""
    left, real = list(codes), Item.Transfer

    def transfer(self, fmt):
        if left:
            raise ComError(left.pop(0))
        return real(self, fmt)
    monkeypatch.setattr(Item, "Transfer", transfer)
    monkeypatch.setattr(scanner.time, "sleep", lambda s: None)
    return left


def test_busy_scanner_is_waited_for(driver, monkeypatch, tmp_path):
    left = failing(monkeypatch, scanner.BUSY, scanner.WARMING_UP, scanner.BUSY)
    info = scanner.scan(tmp_path / "a.png", 75)
    assert not left and info["width"] > 600 and (tmp_path / "a.png").exists()


def test_scanner_that_stays_busy_is_reported(driver, monkeypatch, tmp_path):
    failing(monkeypatch, *[scanner.BUSY] * 3)
    monkeypatch.setattr(scanner, "WAIT_S", 0)
    with pytest.raises(LumenError, match="busy"):
        scanner.scan(tmp_path / "a.png", 75)


@pytest.mark.parametrize("code, text", [(0x80210005, "switched off"), (0x80210016, "cover"),
                                        (0x80210001, "80210001")])
def test_driver_errors_are_in_plain_words(driver, monkeypatch, tmp_path, code, text):
    failing(monkeypatch, code)
    with pytest.raises(LumenError) as e:
        scanner.scan(tmp_path / "a.png", 75)
    assert text in str(e.value) and "Exception occurred" not in str(e.value)
    assert not (tmp_path / "a.png").exists() and not list(tmp_path.glob("*.bmp"))


# ---- scanners unlike the HP ------------------------------------------------ #
class Machine:
    """A device made of parts, as office machines report themselves."""

    def __init__(self, sid, name, parts, props=()):
        self.DeviceID, self.Type = sid, 1
        self.parts, self.opened = parts, 0
        self.p = {q.PropertyID: q for q in props}
        self.Properties = [types.SimpleNamespace(PropertyID=7, Name="Name", Value=name), *props]
        self.Items = types.SimpleNamespace(Item=lambda i: parts[i - 1], Count=len(parts))

    def Connect(self):
        self.opened += 1
        return self


def part(kind=None, dpis=(75, 200, 600), lacks=(), **changes):
    it = Item()
    for pid in (6147, 6148):
        it.p[pid]._values, it.p[pid]._v = list(dpis), dpis[0]
    it.bed()
    if kind:
        it.p[4125] = Prop(4125, "{" + kind + "}")
    for pid, prop in changes.items():
        it.p[int(pid[1:])] = prop
    for pid in lacks:
        del it.p[pid]
    it.Properties = list(it.p.values())
    return it


def plug(driver, *machines):
    driver.mgr.DeviceInfos.Item = lambda i: machines[i - 1]
    driver.mgr.DeviceInfos.Count = len(machines)


def test_glass_is_used_even_when_the_paper_feeder_is_preset(driver, tmp_path):
    feeder, glass = part(scanner.FEEDER_ITEM), part(scanner.GLASS_ITEM)
    feeder.Transfer = None
    m = Machine("a", "Office MFP", [feeder, glass], [Prop(3086, 3), Prop(3088, 1, values=[1, 2])])
    plug(driver, m)
    info = scanner.scan(tmp_path / "a.png", 75)
    assert m.p[3088].Value == 2 and info["width"] > 600 and info["scanner"] == "Office MFP"


def test_sheet_fed_scanner_is_refused(driver, tmp_path):
    plug(driver, Machine("a", "Sheet fed", [part()], [Prop(3086, 1), Prop(3088, 1, values=[1])]))
    s = scanner.status()
    assert not s["connected"] and "glass plate" in s["note"]
    with pytest.raises(LumenError, match="glass plate"):
        scanner.scan(tmp_path / "a.png", 75)


def test_resolutions_the_scanner_lacks_become_the_nearest(driver, tmp_path):
    plug(driver, Machine("a", "Other", [part(dpis=(100, 300, 600))]))
    assert scanner.scan(tmp_path / "a.png", 75)["dpi"] == 100
    info = scanner.scan(tmp_path / "b.png", 1200, (50, 90, 60, 50))
    assert info["dpi"] == 600 and abs(info["area_mm"][2] - 60) < 1


def test_only_resolutions_offered_in_both_directions_count(driver):
    it = part(dpis=(100, 300, 600))
    it.p[6148]._values = [100, 300, 600, 1200]
    it.p[6147]._values = [100, 300, 600, 4800]
    plug(driver, Machine("a", "Other", [it]))
    assert scanner.status()["dpi"] == [100, 300, 600]


def test_missing_settings_do_not_stop_a_scan(driver, tmp_path):
    """No depth, no brightness, and colour only as an intent."""
    it = part(lacks=(4103, 4104, 6154, 6155), p6146=Prop(6146, 4, values=[1, 2, 4]))
    plug(driver, Machine("a", "Plain", [it]))
    assert scanner.scan(tmp_path / "a.png", 75)["width"] > 600
    assert it.p[6146].Value == 1


def test_default_brightness_wins_over_the_middle_of_the_range(driver, tmp_path):
    lop = Prop(6154, 40, 0, 255)
    lop.SubTypeDefault = 100
    it = part(p6154=lop, p6155=Prop(6155, 300, -1000, 1000))
    plug(driver, Machine("a", "Other", [it]))
    scanner.scan(tmp_path / "a.png", 75)
    assert (it.p[6154].Value, it.p[6155].Value) == (100, 0)


def test_grey_picture_is_refused(driver, tmp_path):
    it = part()
    it.Transfer = lambda fmt: types.SimpleNamespace(
        SaveFile=lambda path: Image.new("L", (640, 880), 200).save(path, format="BMP"))
    plug(driver, Machine("a", "Grey", [it]))
    with pytest.raises(LumenError, match="without colour"):
        scanner.scan(tmp_path / "a.png", 75)


def test_one_of_several_scanners_can_be_chosen(driver, tmp_path):
    a, b = Machine("id-a", "Alpha", [part()]), Machine("id-b", "Beta", [part()])
    plug(driver, a, b)
    s = scanner.status()
    assert s["name"] == "Alpha" and [d["name"] for d in s["devices"]] == ["Alpha", "Beta"]
    scanner.choose("id-b")
    assert scanner.status()["id"] == "id-b" and scanner.scan(tmp_path / "a.png", 75)["scanner"] == "Beta"
    b.DeviceID = "id-moved"                                  # plugged in somewhere else
    assert scanner.status()["name"] == "Beta"
    plug(driver, a)
    assert scanner.status()["name"] == "Alpha"               # the chosen one is gone
    with pytest.raises(LumenError, match="no longer connected"):
        scanner.choose("id-b")


# ---- the two ways to fetch the picture ------------------------------------- #
def test_current_interface_gets_the_agreed_settings(driver, tmp_path, monkeypatch):
    it, seen = part(p6146=Prop(6146, 2, values=[1, 2, 4])), {}
    plug(driver, Machine("id-a", "Alpha", [it]))

    def download(sid, values, path, progress):
        seen.update(values, sid=sid)
        progress(0.5)
        Item.Transfer(it, None).SaveFile(path)
        return {**values, 6149: values[6149] + 8}            # the driver moved the area a little
    monkeypatch.setattr(scanner.wia2, "download", download)
    it.Transfer = None                                       # the older way is not touched
    told = []
    info = scanner.scan(tmp_path / "a.png", 200, (50, 90, 60, 50), told.append)
    assert seen["sid"] == "id-a" and told == [0.5]
    assert (seen[6146], seen[4103], seen[4104], seen[6147]) == (1, 3, 24, 200)
    assert list(seen)[0] == 6146                             # the intent resets the rest, so it goes first
    assert info["area_mm"][0] == pytest.approx((seen[6149] + 8) * 25.4 / 200)


def test_scanner_problem_is_not_retried_the_older_way(driver, tmp_path, monkeypatch):
    it = part()
    plug(driver, Machine("a", "Alpha", [it]))
    it.Transfer = None

    def open_cover(*a):
        raise scanner.wia2.WiaError("The transfer", 0x80210016 - 2 ** 32)
    monkeypatch.setattr(scanner.wia2, "download", open_cover)
    with pytest.raises(LumenError, match="open cover"):
        scanner.scan(tmp_path / "a.png", 75)


def test_both_ways_failing_is_explained(driver, tmp_path):
    it = part()
    plug(driver, Machine("a", "Alpha", [it]))
    it.Transfer = lambda fmt: (_ for _ in ()).throw(OSError("Access is denied."))
    with pytest.raises(LumenError, match="import"):
        scanner.scan(tmp_path / "a.png", 75)
    assert not list(tmp_path.glob("*.bmp"))
