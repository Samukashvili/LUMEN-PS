"""Command line.

    python -m lumenps                      open the app in the browser
    python -m lumenps build a b c d -o out make maps from four or eight image files
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import fields
from pathlib import Path

from . import __version__
from .config import Options
from .errors import LumenError

PORT = 8756


def _ask(url, path, method="GET"):
    """JSON from a server on this computer, or None."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url + path, method=method), timeout=2) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def _in_use(port):
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def serve(port, browser=True):
    url = f"http://127.0.0.1:{port}"
    show = lambda: browser and webbrowser.open(url)
    if _in_use(port):
        found = _ask(url, "/api/version") or {}
        if found.get("app") == "LUMEN-PS" and found.get("version") == __version__:
            print(f"LUMEN-PS is already running at {url}")
            show()
            return 0
        raise LumenError(f"Port {port} is in use by another program or an older LUMEN-PS. "
                         "Close that window first, or start with --port and another number.")
    import uvicorn

    def when_ready():
        for _ in range(150):
            if _ask(url, "/api/version"):
                print(f"LUMEN-PS is running at {url}\n"
                      "Keep this window open. Close it, or press Ctrl+C, to stop.", flush=True)
                show()
                return
            time.sleep(0.2)
    threading.Thread(target=when_ready, daemon=True).start()
    uvicorn.run("lumenps.server:app", host="127.0.0.1", port=port, log_level="warning")
    return 0


def build(args):
    from .library import COUNTS, guess_dpi
    from .pipeline import load_scan, run_pipeline
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    if len(args.scans) not in COUNTS:
        raise LumenError(f"Give four scans or eight, not {len(args.scans)}.")
    dpis = []
    for path in args.scans:
        if not Path(path).is_file():
            raise LumenError(f"{path} was not found.")
        dpi = args.dpi
        if not dpi:
            try:
                with Image.open(path) as im:
                    dpi = guess_dpi(*im.size, float((im.info.get("dpi") or (0,))[0]))[0]
            except OSError:
                load_scan(path)                          # explains unreadable files itself
        if not dpi:
            raise LumenError(f"The resolution of {Path(path).name} is unknown. Add --dpi, "
                             "for example --dpi 1200.")
        dpis.append(dpi)
    chosen = {f.name: getattr(args, f.name) for f in fields(Options)}
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise LumenError(f"{out} is not empty. Choose a new folder.")
    run_pipeline(args.scans, out, Options.from_dict(chosen), dpis, double_sided=args.double_sided,
                 log=lambda s: print(" ", s, flush=True))
    print((out / "report.txt").read_text(encoding="utf-8"))
    print(f"Saved in {out.resolve()}")
    return 0


def parser():
    p = argparse.ArgumentParser(prog="lumenps", description="Surface maps from a flatbed scanner.")
    p.add_argument("--version", action="version", version=f"LUMEN-PS {__version__}")
    p.add_argument("--port", type=int, default=PORT, help=f"port for the app (default {PORT})")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")
    sub = p.add_subparsers(dest="command")
    b = sub.add_parser("build", help="make maps from four or eight image files, without the app")
    b.add_argument("scans", nargs="+", metavar="SCAN",
                   help="four scans a quarter turn apart, or eight an eighth apart, in any order")
    b.add_argument("-o", "--out", required=True, help="new folder for the maps")
    b.add_argument("--dpi", type=float, help="scan resolution, if the files do not say")
    b.add_argument("--double-sided", action="store_true",
                   help="one leaf, four front scans followed by four back scans, a quarter turn apart")
    for f in fields(Options):
        m, name = f.metadata, "--" + f.name.replace("_", "-")
        text = f"{m['help']} (default {f.default})".replace("%", "%%")
        if isinstance(f.default, bool):
            b.add_argument(name, action=argparse.BooleanOptionalAction, help=text)
        else:
            b.add_argument(name, type=type(f.default), choices=m["choices"], help=text)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")         # odd file names must not crash a print
    args = parser().parse_args(argv)
    try:
        return build(args) if args.command == "build" else serve(args.port, not args.no_browser)
    except LumenError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
