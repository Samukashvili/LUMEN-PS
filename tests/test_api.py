"""The web server, end to end with real worker processes."""
import io
import time
import zipfile

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import write_png
from lumenps import jobs, library, server
from synthetic import leaf_scene, render_scans


@pytest.fixture
def client(store):
    with TestClient(server.app) as c:
        yield c


def wait(c, sid, limit=180):
    end = time.time() + limit
    while time.time() < end:
        j = c.get(f"/api/sessions/{sid}/job").json()
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def load(c, sid, files):
    for i, p in enumerate(files):
        r = c.post(f"/api/sessions/{sid}/import/k{i}", files={"file": (p.name, p.read_bytes())})
        assert r.status_code == 200, r.text
    return r.json()


def test_import_build_view_download(client, leaf_files, store):
    sid = client.post("/api/sessions", json={"name": "Leaf"}).json()["id"]
    client.patch(f"/api/sessions/{sid}", json={"output_dir": str(store / "copies")})
    m = load(client, sid, leaf_files)
    assert m["status"] == "ready"
    assert [abs(round(m["checks"][f"k{i}"]["turn"] / 90)) for i in (1, 2, 3)] == [1, 2, 1]
    assert client.post(f"/api/sessions/{sid}/process").status_code == 200
    assert client.post(f"/api/sessions/{sid}/process").status_code == 400        # one at a time
    assert client.delete(f"/api/sessions/{sid}").status_code == 400
    j = wait(client, sid)
    assert j["status"] == "done", j
    m = client.get(f"/api/sessions/{sid}").json()
    s = m["result"]["subjects"][0]
    for f in s["files"]:
        assert client.get(f"/api/sessions/{sid}/file/{f}").status_code == 200, f
    r = client.get(f"/api/sessions/{sid}/map/normal_gl.png?size=256")
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_UNCHANGED)
    assert max(img.shape) == 256 and img.dtype == np.uint8
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/sessions/{sid}/zip").content))
    assert z.testzip() is None and f"{sid}/normal_gl.png" in z.namelist()
    assert (store / "copies" / sid / "normal_gl.png").exists()
    # a new scan makes the maps outdated: they are no longer handed out
    client.post(f"/api/sessions/{sid}/import/k0", files={"file": ("a.png", leaf_files[0].read_bytes())})
    assert client.get(f"/api/sessions/{sid}/zip").status_code == 400


def test_eight_scans_through_the_app(client, tmp_path):
    ss = render_scans(leaf_scene((480, 360), seed=2), turns=range(0, 360, 45), seed=5)
    files = [write_png(tmp_path / f"e{i}.png", s) for i, s in enumerate(ss.scans)]
    sid = client.post("/api/sessions", json={"name": "Eight"}).json()["id"]
    first = {"file": ("a.png", files[4].read_bytes())}
    assert client.post(f"/api/sessions/{sid}/import/k4", files=first).status_code == 400
    assert client.patch(f"/api/sessions/{sid}", json={"scan_count": 8}).json()["scan_count"] == 8
    m = load(client, sid, files[:7])
    assert m["status"] == "capturing"
    r = client.post(f"/api/sessions/{sid}/process")
    assert r.status_code == 400 and "eight" in r.json()["error"]
    m = load(client, sid, files)
    assert m["status"] == "ready" and all(c["ok"] for c in m["checks"].values())
    assert [round(abs(m["checks"][f"k{i}"]["turn"]) / 45) for i in range(1, 8)] == [1, 2, 3, 4, 3, 2, 1]
    client.post(f"/api/sessions/{sid}/process")
    assert wait(client, sid)["status"] == "done"
    r = client.get(f"/api/sessions/{sid}").json()["result"]
    assert r["scans"] == 8 and len(r["subjects"][0]["turns"]) == 8


def test_a_new_first_scan_updates_the_other_checks(client, leaf_files):
    sid = client.post("/api/sessions", json={"name": "Leaf"}).json()["id"]
    def put(role, n):
        with open(leaf_files[n], "rb") as f:
            return client.post(f"/api/sessions/{sid}/import/{role}", files={"file": f}).json()["checks"]
    put("k0", 0)
    assert abs(abs(put("k1", 1)["k1"]["turn"]) - 90) < 6
    again = put("k0", 1)["k1"]                               # now both show the same angle
    assert abs(again["turn"]) < 6 and not again["ok"] and "same angle" in again["versus"][0]
    kept = client.post(f"/api/sessions/{sid}/keep/k1").json()["checks"]["k1"]
    assert kept["ok"] and kept["accepted"] and kept["turn"] is None and not kept["versus"]
    assert client.post(f"/api/sessions/{sid}/keep/k3").status_code == 400
    left = client.delete(f"/api/sessions/{sid}/scan/k0").json()["checks"]["k1"]
    assert left["ok"] and left["turn"] is None and not left["versus"]


def test_cancel_keeps_earlier_maps(client, leaf_files):
    sid = client.post("/api/sessions", json={"name": "Leaf"}).json()["id"]
    load(client, sid, leaf_files)
    out = library.out_dir(sid)
    out.mkdir()
    (out / "normal_gl.png").write_bytes(b"earlier")
    client.post(f"/api/sessions/{sid}/process")
    time.sleep(2)
    assert client.post(f"/api/sessions/{sid}/cancel").status_code == 200
    assert wait(client, sid)["status"] == "cancelled"
    assert (out / "normal_gl.png").read_bytes() == b"earlier"
    assert not (library.folder(sid) / "out.part").exists() and jobs.active() is None


def test_failed_scan_keeps_the_good_one(client, leaf_files, monkeypatch):
    sid = client.post("/api/sessions", json={"name": "Leaf"}).json()["id"]
    load(client, sid, leaf_files)
    before = library.scan_path(sid, "k1").read_bytes()
    monkeypatch.setattr(jobs, "scan_task", _broken)
    client.post(f"/api/sessions/{sid}/scan/k1")
    j = wait(client, sid)
    assert j["status"] == "error" and "paper jam" in j["error"]
    assert library.scan_path(sid, "k1").read_bytes() == before


def _broken(events, *a):
    from lumenps.errors import LumenError
    raise LumenError("paper jam")


def test_a_crashed_worker_is_reported(client, leaf_files, monkeypatch):
    sid = client.post("/api/sessions", json={"name": "Leaf"}).json()["id"]
    monkeypatch.setattr(jobs, "scan_task", _crash)
    client.post(f"/api/sessions/{sid}/scan/k0")
    j = wait(client, sid)
    assert j["status"] == "error" and "stopped unexpectedly" in j["error"] and jobs.active() is None


def _crash(events, *a):
    import os
    os._exit(3)


def test_other_sites_cannot_drive_the_app(client):
    evil = {"origin": "https://evil.example"}
    assert client.post("/api/sessions", json={"name": "x"}, headers=evil).status_code == 403
    assert client.post("/api/shutdown", headers=evil).status_code == 403
    assert client.post("/api/shutdown", headers={"origin": "null"}).status_code == 403
    assert client.get("/api/sessions", headers={"host": "evil.example"}).status_code == 403   # rebinding
    assert client.get("/api/sessions").json() == []


@pytest.mark.parametrize("path", ["../session.json", "..%2Fsession.json", "..%5Csession.json",
                                  "C:/Windows/win.ini", "%2Fetc%2Fpasswd", "checks"])
def test_files_outside_the_result_are_unreachable(client, path):
    sid = client.post("/api/sessions", json={"name": "x"}).json()["id"]
    library.out_dir(sid).mkdir()
    for kind in ("file", "map"):
        assert client.get(f"/api/sessions/{sid}/{kind}/{path}").status_code in (400, 404)


def test_bad_uploads_are_explained(client):
    sid = client.post("/api/sessions", json={"name": "x"}).json()["id"]
    for data in (b"", b"not an image", b"\x89PNG\r\n\x1a\n broken"):
        r = client.post(f"/api/sessions/{sid}/import/k0", files={"file": ("a.png", data)})
        assert r.status_code == 400 and "image" in r.json()["error"]
    assert client.post(f"/api/sessions/{sid}/import/k9", files={"file": ("a.png", b"x")}).status_code == 400
    assert client.get(f"/api/sessions/{sid}").json()["scans"]["k0"] is False


def test_unknown_things_are_404_or_400_never_500(client):
    for method, path in (("get", "/api/sessions/nope"), ("post", "/api/sessions/nope/process"),
                         ("post", "/api/sessions/nope/scan/k0"), ("delete", "/api/sessions/nope"),
                         ("get", "/api/sessions/nope/job"), ("get", "/api/sessions/nope/zip"),
                         ("post", "/api/sessions/nope/cancel"), ("get", "/api/sessions/nope/scan/k0"),
                         ("post", "/api/sessions/nope/reveal"), ("get", "/api/sessions/nope/files")):
        assert getattr(client, method)(path).status_code in (200, 400, 404), path


def test_interface_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "LUMEN-PS" in r.text and "default-src 'self'" in r.headers["content-security-policy"]
    for f in ("css/app.css", "js/main.js", "js/viewer.js", "js/api.js", "js/theme.js"):
        assert client.get("/static/" + f).status_code == 200, f


def test_choosing_a_scanner(client, monkeypatch):
    picked = []
    monkeypatch.setattr(server.scanner, "choose", picked.append)
    monkeypatch.setattr(server.scanner, "status", lambda: {"connected": True, "id": picked[-1]})
    assert client.post("/api/scanner", json={"id": "b"}).json()["id"] == "b"
    monkeypatch.setattr(jobs, "active", lambda: object())
    assert client.post("/api/scanner", json={"id": "a"}).status_code == 400 and picked == ["b"]
