"""Local web server: the interface plus a small JSON API.

Listens on this computer only.  Requests that a web page on another site could
forge are refused, so nothing you browse can drive the scanner or delete work.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, FastAPI, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, jobs, scanner
from . import library as lib
from .config import schema
from .errors import LumenError

STATIC = Path(__file__).resolve().parent / "static"
LOCAL = {"127.0.0.1", "localhost", "::1", "testserver"}
app = FastAPI(title="LUMEN-PS", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = urlsplit("//" + request.headers.get("host", "")).hostname
    origin = request.headers.get("origin")
    foreign = origin and urlsplit(origin).netloc != request.headers.get("host")
    if host not in LOCAL or (request.method not in ("GET", "HEAD") and foreign):
        return JSONResponse({"error": "Requests from other sites are not allowed."}, 403)
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'")
    return response


@app.exception_handler(LumenError)
async def user_error(_, exc):
    return JSONResponse({"error": str(exc)}, 404 if "not found" in str(exc).lower() else 400)


# ---- app ------------------------------------------------------------------- #
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/version")
def version():
    return {"app": "LUMEN-PS", "version": __version__}


@app.get("/api/scanner")
def scanner_status():
    job = jobs.active()
    if job and job.kind == "scan":
        return dict(connected=True, busy=True, name=None, dpi=[], note=None)
    return scanner.status()


@app.post("/api/scanner")
def scanner_choice(body: dict):
    if jobs.active():
        raise LumenError("Wait until the current work is finished, then choose the scanner.")
    scanner.choose(str(body.get("id")))
    return scanner.status()


@app.get("/api/options")
def options():
    return schema()


@app.post("/api/choose-folder")
def choose_folder():
    # In its own process: window toolkits must not run on a server thread.
    code = ("import sys,tkinter as tk\nfrom tkinter import filedialog as f\nr=tk.Tk();r.withdraw()\n"
            "r.attributes('-topmost',True)\n"
            "p=f.askdirectory(parent=r,title='Save a copy of the maps in')\n"
            "sys.stdout.buffer.write((p or '').encode('utf-8'))")
    try:
        done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=600,
                              check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise LumenError("The folder window could not be opened. Type the path instead.") from None
    path = done.stdout.decode("utf-8").strip()
    return {"path": str(Path(path)) if path else None}


@app.post("/api/shutdown")
def shutdown(tasks: BackgroundTasks):
    def stop():
        jobs.shutdown()
        time.sleep(0.4)
        os._exit(0)
    tasks.add_task(stop)
    return {"ok": True}


# ---- sessions -------------------------------------------------------------- #
def _view(m):
    job = jobs.active()
    m["busy"] = bool(job and job.sid == m["id"])
    m["folder"] = str(lib.folder(m["id"]))
    return m


@app.get("/api/sessions")
def sessions():
    return [_view(m) for m in lib.listing()]


@app.post("/api/sessions")
def create(body: dict):
    return _view(lib.create(body.get("name"), None))


@app.get("/api/sessions/{sid}")
def session(sid: str):
    return _view(lib.load(sid))


def _idle(sid):
    job = jobs.active()
    if job and job.sid == sid:
        raise LumenError("Wait for the current job to finish or cancel it first.")


@app.patch("/api/sessions/{sid}")
def patch(sid: str, body: dict):
    if set(body) - {"name"}:
        _idle(sid)
    return _view(lib.update(sid, body))


@app.delete("/api/sessions/{sid}")
def delete(sid: str):
    _idle(sid)
    lib.delete(sid)
    return {"ok": True}


# ---- scans ----------------------------------------------------------------- #
@app.post("/api/sessions/{sid}/scan/{role}")
def scan(sid: str, role: str):
    return jobs.start_scan(sid, role).public()


@app.post("/api/sessions/{sid}/import/{role}")
def import_scan(sid: str, role: str, file: UploadFile = File(...)):
    _idle(sid)
    m = lib.load(sid)
    lib.check_slot(m, role)
    suffix = Path(file.filename or "").suffix.lower()
    fd, name = tempfile.mkstemp(suffix=suffix or ".img")
    try:
        with os.fdopen(fd, "wb") as f:
            shutil.copyfileobj(file.file, f, 1 << 20)
        temp, dpi, how = lib.import_scan(sid, role, name)
    except LumenError as e:
        raise LumenError(str(e).replace(Path(name).name, file.filename or "The file")) from None
    finally:
        Path(name).unlink(missing_ok=True)
        file.file.close()
    from .checkup import check_scan, recheck
    ref = None
    if role != "k0" and m["scans"]["k0"]:
        ref = (lib.scan_path(sid, "k0"), m["capture_dpis"].get("k0") or dpi)
    check = check_scan(temp, dpi, ref, m["scan_count"])
    if how == "session setting":
        check["messages"].append(f"The file does not say its resolution, so {dpi} dpi was assumed.")
    others = recheck(lib.other_scans(m), (temp, dpi), m["scan_count"]) if role == "k0" else None
    return _view(lib.store_scan(sid, role, temp, dpi=dpi, source="imported", check=check, others=others))


@app.post("/api/sessions/{sid}/keep/{role}")
def keep(sid: str, role: str):
    _idle(sid)
    return _view(lib.keep_scan(sid, role))


@app.delete("/api/sessions/{sid}/scan/{role}")
def remove(sid: str, role: str):
    _idle(sid)
    return _view(lib.remove_scan(sid, role))


# ---- jobs ------------------------------------------------------------------ #
@app.post("/api/sessions/{sid}/process")
def process(sid: str):
    return jobs.start_processing(sid).public()


@app.get("/api/sessions/{sid}/job")
def job(sid: str, since: int = Query(0, ge=0)):
    j = jobs.get(sid)
    return j.public(since) if j else dict(status="idle")


@app.post("/api/sessions/{sid}/cancel")
def cancel(sid: str):
    jobs.cancel(sid)
    return {"ok": True}


# ---- images ---------------------------------------------------------------- #
_render = threading.Semaphore(3)


def preview(path: Path, size: int, sid: str):
    """Small cached copy for the browser.  Normals and masks stay lossless."""
    import cv2
    import numpy as np
    if not path.is_file():
        raise LumenError("Image not found.")
    size = max(64, min(int(size), 4096))
    st = path.stat()
    key = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}|{size}".encode()).hexdigest()[:20]
    lossless = path.stem.startswith(("normal", "alpha", "height", "rough")) or "rgba" in path.stem
    ext = ".png" if lossless else ".jpg"
    cached = lib.folder(sid) / "cache" / (key + ext)
    if not cached.exists():
        with _render:
            img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
            if img is None:
                raise LumenError("Image not found.")
            f = size / max(img.shape[:2])
            if f < 1:
                img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            if img.dtype == np.uint16:
                img = (img / 257.0 + 0.5).astype(np.uint8)
            ok, buf = cv2.imencode(ext, img, [cv2.IMWRITE_JPEG_QUALITY, 90] if ext == ".jpg"
                                   else [cv2.IMWRITE_PNG_COMPRESSION, 4])
        cached.parent.mkdir(exist_ok=True)
        old = sorted(cached.parent.glob("*"), key=lambda p: p.stat().st_mtime)
        for p in old[:-120]:
            p.unlink(missing_ok=True)
        tmp = cached.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(buf.tobytes())
        os.replace(tmp, cached)
    return FileResponse(cached, headers={"Cache-Control": "private, max-age=31536000"})


@app.get("/api/sessions/{sid}/scan/{role}")
def scan_image(sid: str, role: str, size: int = 900):
    return preview(lib.scan_path(sid, role), size, sid)


def _result_file(sid, name):
    base = lib.out_dir(sid).resolve()
    p = (base / name).resolve()
    if base not in p.parents or not p.is_file():
        raise LumenError("File not found.")
    return p


@app.get("/api/sessions/{sid}/map/{name:path}")
def result_map(sid: str, name: str, size: int = 1600):
    return preview(_result_file(sid, name), size, sid)


@app.get("/api/sessions/{sid}/file/{name:path}")
def result_file(sid: str, name: str):
    p = _result_file(sid, name)
    return FileResponse(p, filename=f"{lib.export_name(lib.load(sid))}_{name.replace('/', '_')}")


@app.get("/api/sessions/{sid}/files")
def files(sid: str):
    base = lib.out_dir(sid)
    lib.load(sid)
    return [dict(name=p.relative_to(base).as_posix(), bytes=p.stat().st_size)
            for p in sorted(base.rglob("*")) if p.is_file()] if base.exists() else []


@app.get("/api/sessions/{sid}/zip")
def zipped(sid: str, tasks: BackgroundTasks):
    base = lib.out_dir(sid)
    m = lib.load(sid)
    label = lib.export_name(m)
    current = m["result"] and base.exists()                # never hand out outdated maps
    items = [p for p in base.rglob("*") if p.is_file()] if current else []
    if not items:
        raise LumenError("There are no maps to download yet.")
    fd, name = tempfile.mkstemp(suffix=".zip")
    with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) as z:
        for p in items:
            z.write(p, f"{label}/{p.relative_to(base).as_posix()}")
    tasks.add_task(lambda: Path(name).unlink(missing_ok=True))
    return FileResponse(name, filename=f"{label}.zip")


@app.post("/api/sessions/{sid}/reveal")
def reveal(sid: str):
    current = lib.load(sid)["result"] and lib.out_dir(sid).exists()
    p = lib.out_dir(sid) if current else lib.folder(sid)
    try:
        os.startfile(p)                                    # noqa: S606  (local, fixed path)
    except (AttributeError, OSError):
        raise LumenError(f"Open this folder yourself: {p}") from None
    return {"ok": True}


app.mount("/static", StaticFiles(directory=str(STATIC), check_dir=False), name="static")
