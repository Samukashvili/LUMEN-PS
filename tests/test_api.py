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
from synthetic import Scene, leaf_scene, render_scans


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


def test_double_sided_session(client, tmp_path):
    leaf = leaf_scene((480, 360), seed=2)
    flipped = Scene(leaf.height[:, ::-1], leaf.albedo[:, ::-1] * 1.3, leaf.mask[:, ::-1])
    front = render_scans(leaf, seed=5)
    # Start at another angle and turn in the opposite direction after the flip.
    back = render_scans(flipped, turns=(17, -73, -163, -253), seed=3)
    files = [write_png(tmp_path / f"leaf{i}.png", s) for i, s in enumerate(front.scans + back.scans)]
    sid = client.post("/api/sessions", json={"name": "Both"}).json()["id"]
    base = f"/api/sessions/{sid}"
    load(client, sid, files[:4])
    m = client.patch(base, json={"double_sided": True, "options": {"backlit": True}}).json()
    assert m["scan_count"] == 8 and m["double_sided"] and m["status"] == "capturing"
    assert client.post(base + "/process").status_code == 400
    def put(i):
        return client.post(base + f"/import/k{i}", files={"file": ("scan.png", files[i].read_bytes())}).json()
    assert put(5)["checks"]["k5"]["turn"] is None
    assert abs(abs(put(4)["checks"]["k5"]["turn"]) - 90) < 6
    assert client.patch(base, json={"double_sided": False}).status_code == 400
    checks = client.delete(base + "/scan/k4").json()["checks"]
    assert checks["k5"]["turn"] is None and checks["k1"]["turn"] is not None
    put(4)
    put(6)
    m = put(7)
    assert m["status"] == "ready" and all(c["ok"] for c in m["checks"].values())
    client.post(base + "/process")
    job = wait(client, sid)
    assert job["status"] == "done", job
    result = client.get(base).json()["result"]
    assert result["double_sided"] and result["pair"]["outline_iou"] > .98
    a, b = result["subjects"]
    assert [a["folder"], b["folder"]] == ["front", "back"]
    assert len(a["turns"]) == len(b["turns"]) == 4
    assert (a["width"], a["height"]) == (b["width"], b["height"])
    assert client.get(base + "/map/back/backlit.png?size=256").status_code == 200
    zip_file = zipfile.ZipFile(io.BytesIO(client.get(base + "/zip").content))
    def read(side, name):
        data = zip_file.read(f"{sid}/{side}/{name}.png")
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    inside = read("front", "alpha")
    assert np.array_equal(inside, read("back", "alpha"))
    assert read("back", "backlit").dtype == np.uint16
    assert read("front", "backlit").shape == inside.shape
    for side in ("front", "back"):
        transmission = read(side, "backlit")
        assert not transmission[inside == 0].any()
        assert np.ptp(transmission[inside == 255]) > 65535 * .15
    # Shared alpha alone does not prove that interior features correspond.
    core = cv2.erode(inside, np.ones((11, 11), np.uint8)) > 250
    x, y = [read(side, "albedo")[core, 1] for side in ("front", "back")]
    assert np.corrcoef(x, y)[0, 1] > .94
    assert y.mean() > 1.15 * x.mean()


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
