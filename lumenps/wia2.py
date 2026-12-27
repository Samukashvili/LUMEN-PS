"""Picture transfer through Windows' current scanning interface (WIA 2.0).

The older scripting interface is easier to talk to, and ``scanner`` still uses it
to agree on settings.  Its transfer step however fails with "Access is denied" on
some Windows versions before the scanner even moves (seen on build 26300), so the
picture itself is fetched here, straight into a file and with real progress.
"""
from __future__ import annotations

import ctypes as C
import threading
import uuid

HR, P, UL = C.c_long, C.c_void_p, C.c_ulong
FORMAT = 4106
BMP = "B96B3CAB-0728-11D3-9D7B-0000F81EF32E"
GLASS = "FB607B1F-43F3-488B-855B-FB703EC342A6"
FEEDER = "FE131934-F84C-42AD-8DA4-6129CDDD7288"
TOGETHER = (6149, 6150, 6151, 6152)      # position and size only make sense as one change
UNKNOWN, CALLBACK = "00000000-0000-0000-C000-000000000046", "27D4EAAF-28A6-4CA5-9AAB-E678168B9527"


class WiaError(Exception):
    def __init__(self, step, hresult):
        self.hresult = hresult
        super().__init__(f"{step} failed with {hresult & 0xFFFFFFFF:08X}")


def _guid(text):
    return (C.c_ubyte * 16)(*uuid.UUID(text).bytes_le)


class _Var(C.Structure):
    _fields_ = [("vt", C.c_ushort), ("pad", C.c_ushort * 3), ("v", C.c_ulonglong), ("w", C.c_ulonglong)]


class _Spec(C.Structure):
    _fields_ = [("kind", UL), ("id", C.c_ulonglong)]


class _Progress(C.Structure):
    _fields_ = [("message", C.c_long), ("percent", C.c_long), ("bytes", C.c_ulonglong), ("status", HR)]


def _check(step, hr):
    if hr < 0:
        raise WiaError(step, hr)
    return hr


def _call(step, obj, index, types, *args):
    table = C.cast(obj, C.POINTER(C.POINTER(P))).contents
    return _check(step, C.WINFUNCTYPE(HR, P, *types)(table[index])(obj, *args))


class _Session:
    """COM pointers that are all released at the end."""

    def __init__(self):
        self.ole, self.held = C.WinDLL("ole32"), []

    def out(self):
        self.held.append(P())
        return self.held[-1]

    def query(self, obj, iid):
        got = self.out()
        _call("Opening the scanner", obj, 0, [P, P], C.byref(_guid(iid)), C.byref(got))
        return got

    def close(self):
        for obj in reversed(self.held):
            if obj:
                table = C.cast(obj, C.POINTER(C.POINTER(P))).contents
                C.WINFUNCTYPE(UL, P)(table[2])(obj)
        self.held.clear()


def _write(store, values):
    n = len(values)
    specs, data, keep = (_Spec * n)(), (_Var * n)(), []
    for i, (pid, value) in enumerate(values.items()):
        specs[i] = _Spec(1, pid)
        if isinstance(value, str):
            keep.append(_guid(value))
            data[i].vt, data[i].v = 72, C.addressof(keep[-1])
        else:
            data[i].vt, data[i].v = 3, int(value) & 0xFFFFFFFF
    _call(f"Setting {', '.join(map(str, values))}", store, 4, [UL, P, P, UL], n, specs, data, 2)


def _read(store, pid):
    data = _Var()
    _call(f"Reading {pid}", store, 3, [UL, P, P], 1, C.byref(_Spec(1, pid)), C.byref(data))
    return C.c_int32(data.v & 0xFFFFFFFF).value if data.vt in (3, 19) else None


def _glass(com, root):
    """The flatbed among the parts of a device."""
    parts, best = com.out(), None
    _call("Listing the scanner's parts", root, 5, [P, P], None, C.byref(parts))
    while True:
        item, n = com.out(), UL()
        if _call("Listing the scanner's parts", parts, 3, [UL, P, P], 1, C.byref(item), C.byref(n)) or not n.value:
            break
        kind = (C.c_ubyte * 16)()
        try:
            _call("Reading the part's kind", item, 7, [P], C.byref(kind))
        except WiaError:
            pass
        kind = bytes(kind)
        rank = 0 if kind == bytes(_guid(GLASS)) else 2 if kind == bytes(_guid(FEEDER)) else 1
        if best is None or rank < best[0]:
            best = rank, item
    if best is None or best[0] == 2:
        raise WiaError("Finding the glass plate", -2147467259)
    return best[1]


def _receiver(path, progress, failed):
    """The object Windows hands the picture to.  Returns (pointer, things to keep alive)."""
    mine = {bytes(_guid(UNKNOWN)), bytes(_guid(CALLBACK))}

    def query(this, iid, out):
        ok = C.string_at(iid, 16) in mine
        out[0] = this if ok else None
        return 0 if ok else -2147467262

    def news(this, flags, p):
        if p[0].status < 0:
            failed.append(p[0].status)
        if progress and p[0].message == 1:
            progress(min(max(p[0].percent, 0), 100) / 100)
        return 0

    def stream(this, flags, name, full_name, out):
        got = P()
        # create, read and write
        hr = C.WinDLL("shlwapi").SHCreateStreamOnFileEx(C.c_wchar_p(str(path)), 0x1002, 0x80, 1, None, C.byref(got))
        out[0] = got.value
        return hr

    count = C.WINFUNCTYPE(UL, P)
    keep = [C.WINFUNCTYPE(HR, P, P, C.POINTER(P))(query), count(lambda t: 2), count(lambda t: 1),
            C.WINFUNCTYPE(HR, P, C.c_long, C.POINTER(_Progress))(news),
            C.WINFUNCTYPE(HR, P, C.c_long, P, P, C.POINTER(P))(stream)]
    table = (P * 5)(*[C.cast(f, P) for f in keep])
    obj = (P * 1)(C.cast(table, P))
    return C.cast(obj, P), (keep, table, obj)


def _download(device_id, values, path, progress):
    com = _Session()
    text = C.WinDLL("oleaut32")
    text.SysAllocString.restype, text.SysAllocString.argtypes, text.SysFreeString.argtypes = P, [C.c_wchar_p], [P]
    _check("Starting", com.ole.CoInitializeEx(None, 0))
    name = text.SysAllocString(device_id)
    try:
        manager, root = com.out(), com.out()
        _check("Starting the scanner service", com.ole.CoCreateInstance(
            C.byref(_guid("B6C292BC-7C88-41EE-8B54-8EC92617E599")), None, 4,
            C.byref(_guid("79C07CF1-CBDD-41EE-8EC3-F00080CADA7A")), C.byref(manager)))
        _call("Opening the scanner", manager, 4, [C.c_long, P, P], 0, name, C.byref(root))
        item = _glass(com, root)
        store = com.query(item, "98B5E8A0-29CC-491A-AAC0-E6DB4FDCCEB6")
        for pid, v in values.items():
            if pid not in TOGETHER:
                try:
                    _write(store, {pid: v})
                except WiaError:
                    if _read(store, pid) != v:               # read-only, but it has to be right
                        raise
        _write(store, {pid: values[pid] for pid in TOGETHER})
        for pid in TOGETHER:                                 # the HP widens the area when it is moved
            if _read(store, pid) != values[pid]:
                _write(store, {pid: values[pid]})
        _write(store, {FORMAT: BMP})
        got = {pid: _read(store, pid) for pid in values}
        failed = []
        me, keep = _receiver(path, progress, failed)
        transfer = com.query(item, "C39D6942-2F4E-4D04-92FE-4EF4D3A1DE5A")
        done = _call("The transfer", transfer, 3, [C.c_long, P], 0, me)
        del keep
        if done or not path.exists() or not path.stat().st_size:
            raise WiaError("The transfer", failed[-1] if failed else -2147467259)
        return got
    finally:
        com.close()
        text.SysFreeString(name)
        com.ole.CoUninitialize()


def download(device_id, values, path, progress=None):
    """Scan to a BMP file.  ``values`` maps property numbers to settings, in order.

    Returns the settings as the driver finally took them.
    """
    result = []

    def work():
        try:
            result.append(_download(device_id, values, path, progress))
        except BaseException as e:
            result.append(e)
    # Its own thread, because Windows calls back while the transfer runs.
    t = threading.Thread(target=work, name="wia")
    t.start()
    t.join()
    if isinstance(result[0], BaseException):
        raise result[0]
    return result[0]
