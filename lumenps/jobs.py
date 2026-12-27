"""Background work: scanning and processing.

Each job runs in its own process.  That keeps the interface responsive, lets
Cancel take effect at once (driver calls cannot be interrupted any other way),
and means a crash or running out of memory never takes the app down.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import queue
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import library as lib
from .errors import LumenError

_ctx = mp.get_context("spawn")
_lock = threading.Lock()
_active: "Job | None" = None
_last: dict[str, "Job"] = {}


class Job:
    def __init__(self, sid, kind, role=None):
        self.sid, self.kind, self.role = sid, kind, role
        self.status, self.progress, self.stage = "running", 0.0, "Starting"
        self.error, self.log, self.started = None, [], time.time()
        self.finished = None
        self.process = None
        self.cancelled = threading.Event()

    def public(self, since=0):
        return dict(kind=self.kind, role=self.role, status=self.status, progress=round(self.progress, 4),
                    stage=self.stage, error=self.error, log=self.log[since:], log_size=len(self.log),
                    elapsed=round((self.finished or time.time()) - self.started, 1))


def active():
    return _active


def get(sid):
    return _last.get(sid)


def start(sid, kind, target, args, finish, role=None):
    global _active
    with _lock:
        if _active is not None:
            what = "scanning" if _active.kind == "scan" else "processing"
            where = "" if _active.sid == sid else " another session"
            raise LumenError(f"LUMEN-PS is already {what}{where}. Wait for it to finish or cancel it.")
        job = _active = _last[sid] = Job(sid, kind, role)
    threading.Thread(target=_supervise, args=(job, target, args, finish), daemon=True).start()
    return job


def cancel(sid):
    job = _active
    if not job or job.sid != sid:
        raise LumenError("Nothing is running.")
    job.cancelled.set()
    return job


def shutdown():
    job = _active
    if job:
        job.cancelled.set()
        if job.process and job.process.is_alive():
            job.process.terminate()
            job.process.join(2)


def _supervise(job, target, args, finish):
    global _active
    events = _ctx.Queue()
    outcome = None
    try:
        job.process = _ctx.Process(target=_child, args=(events, target, args), daemon=True)
        job.process.start()
        while outcome is None:
            if job.cancelled.is_set():
                break
            try:
                kind, data = events.get(timeout=0.1)
            except queue.Empty:
                if not job.process.is_alive():
                    try:
                        kind, data = events.get(timeout=0.5)
                    except queue.Empty:
                        outcome = ("error", "The work stopped unexpectedly, most likely because the "
                                            "computer ran out of memory. Close other programs or "
                                            "choose a smaller output size.")
                        break
                else:
                    continue
            if kind == "progress":
                job.progress, job.stage = data[0], data[1] or job.stage
            elif kind == "log":
                job.log.append(data)
            else:
                outcome = (kind, data)
        if job.cancelled.is_set():
            job.stage, status = "Cancelled", "cancelled"
        elif outcome[0] == "done":
            finish(outcome[1])
            job.progress, job.stage, status = 1.0, "Finished", "done"
        else:
            job.error, status = outcome[1], "error"
    except LumenError as e:
        job.error, status = str(e), "error"
    except Exception as e:
        job.log.append(traceback.format_exc())
        job.error, status = f"Something went wrong: {e}", "error"
    finally:
        if job.process and job.process.is_alive():
            job.process.terminate()
            job.process.join(3)
        _cleanup(job)
        job.finished = time.time()
        with _lock:
            job.status = status
            _active = None


def _cleanup(job):
    root = lib.folder(job.sid)
    shutil.rmtree(root / "out.part", ignore_errors=True)
    for p in (root / "scans").glob(".*"):
        if p.is_file():
            p.unlink(missing_ok=True)


def _child(events, target, args):
    try:
        events.put(("done", target(events, *args)))
    except LumenError as e:
        events.put(("error", str(e)))
    except MemoryError:
        events.put(("error", "Not enough memory. Close other programs or choose a smaller output size."))
    except BaseException as e:
        events.put(("log", traceback.format_exc()))
        events.put(("error", f"Something went wrong: {e}"))


# ---- scan ------------------------------------------------------------------ #
def scan_task(events, folder, role, dpi, auto_area, reference, others, scans):
    from . import scanner
    from .checkup import check_scan, recheck
    say = lambda f, s: (events.put(("progress", (f, s))), events.put(("log", s)))
    part = lambda a, b: lambda f: events.put(("progress", (a + (b - a) * f, None)))
    folder = Path(folder)
    area = None
    if auto_area:
        quick = folder / f".{role}.quick.png"
        say(0.05, "Quick look to find the subject")
        info = scanner.scan(quick, 75, progress=part(0.05, 0.18))
        area = scanner.find_area(quick, info["dpi"])
        say(0.2, "Scanning the subject" if area else "Scanning the whole glass")
    else:
        say(0.1, "Scanning the whole glass")
    temp = folder / f".{role}.new.png"
    info = scanner.scan(temp, dpi, area, part(0.2 if auto_area else 0.1, 0.9))
    say(0.92, "Checking the scan")
    check = check_scan(temp, info["dpi"], reference, scans)
    return dict(temp=str(temp), dpi=info["dpi"], area=info["area_mm"], check=check, scanner=info["scanner"],
                others=recheck(others, (temp, info["dpi"]), scans))


def start_scan(sid, role):
    m = lib.load(sid)
    lib.check_slot(m, role)
    ref = None
    if role != "k0" and m["scans"]["k0"]:
        ref = (str(lib.scan_path(sid, "k0")), m["capture_dpis"].get("k0") or 1200)
    others = lib.other_scans(m) if role == "k0" else {}
    folder = lib.folder(sid) / "scans"
    folder.mkdir(parents=True, exist_ok=True)

    def finish(r):
        lib.store_scan(sid, role, r["temp"], dpi=r["dpi"], area=r["area"], check=r["check"],
                       others=r["others"], scanner=r["scanner"])
    return start(sid, "scan", scan_task,
                 (str(folder), role, m["capture"]["dpi"], m["capture"]["auto_area"], ref, others,
                  m["scan_count"]), finish, role)


# ---- process --------------------------------------------------------------- #
def process_task(events, paths, dpis, part, options, copy_to, usual_lamp):
    from .config import Options
    from .pipeline import run_pipeline
    summary = run_pipeline(paths, part, Options.from_dict(options), dpis,
                           log=lambda s: events.put(("log", s)),
                           progress=lambda f, s: events.put(("progress", (f, s))),
                           usual_lamp=usual_lamp)
    if copy_to:
        try:
            _forget_copy(Path(copy_to))
            shutil.copytree(part, copy_to, dirs_exist_ok=True)
            summary["copied_to"] = str(copy_to)
        except OSError as e:
            summary["warnings"].append(f"The maps could not be copied to {copy_to}: {e.strerror or e}")
    return summary


def _forget_copy(folder):
    """Remove the files an earlier build put there, and nothing else."""
    try:
        old = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        names = [Path(s["folder"]) / f for s in [*old["subjects"], old.get("atlas")] if s for f in s["files"]]
    except (OSError, ValueError, KeyError, TypeError):
        return
    root = folder.resolve()
    for n in names:
        p = (root / n).resolve()
        if root in p.parents and p.is_file():
            p.unlink(missing_ok=True)
            for d in list(p.parents)[:2]:
                if root in d.parents and not any(d.iterdir()):
                    d.rmdir()


def start_processing(sid):
    m = lib.load(sid)
    if not all(m["scans"].values()):
        raise LumenError(f"All {'four' if m['scan_count'] == 4 else 'eight'} scans are needed first.")
    root = lib.folder(sid)
    part = root / "out.part"
    shutil.rmtree(part, ignore_errors=True)
    paths = [str(lib.scan_path(sid, r)) for r in lib.roles(m)]
    dpis = [m["capture_dpis"].get(r) for r in lib.roles(m)]
    known = next((d for d in dpis if d), None)
    dpis = [d or known or _fallback_dpi(p) for d, p in zip(dpis, paths)]
    copy_to = str(Path(m["output_dir"]) / lib.export_name(m)) if m["output_dir"] else None

    def finish(summary):
        old = root / "out.old"
        shutil.rmtree(old, ignore_errors=True)
        out = root / "out"
        if out.exists():
            os.replace(out, old)
        os.replace(part, out)
        shutil.rmtree(old, ignore_errors=True)
        lib.set_result(sid, summary)
    return start(sid, "process", process_task, (paths, dpis, str(part), m["options"], copy_to, lib.usual_lamp(m)),
                 finish)


def _fallback_dpi(path):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(path) as im:
        w, h = im.size
    return lib.guess_dpi(w, h)[0] or 1200
