"""Nothing may be lost, and nothing outside the library may be touched."""
import json

import pytest

from lumenps import jobs, library as lib
from lumenps.errors import LumenError


def filled(name="Leaf"):
    m = lib.create(name)
    for r in lib.roles(m):
        lib.scan_path(m["id"], r).write_bytes(b"scan " + r.encode())
        m = lib.store_scan(m["id"], r, _temp(m["id"], r), dpi=600)
    return m


def _temp(sid, role):
    t = lib.scan_path(sid, role).with_name(f".{role}.new.png")
    t.write_bytes(b"new " + role.encode())
    return t


def test_same_name_never_shares_a_folder(store):
    a, b = lib.create("Leaf"), lib.create("Leaf")
    assert a["id"] != b["id"]


@pytest.mark.parametrize("name", ["ფოთოლი", "../../evil", "CON", "🍃", "a" * 80])
def test_any_name_gives_a_safe_folder(store, name):
    m = lib.create(name)
    assert lib.folder(m["id"]).parent == lib.SESSIONS and m["name"] == name


@pytest.mark.parametrize("sid", ["..", "../x", "a/b", "a\\b", "", "C:", "."])
def test_ids_cannot_escape_the_library(store, sid):
    with pytest.raises(LumenError):
        lib.load(sid)
    with pytest.raises(LumenError):
        lib.delete(sid)


def test_delete_leaves_external_copies_alone(store):
    m = filled()
    keep = store / "Textures"
    (keep / m["id"]).mkdir(parents=True)
    (keep / "other work.png").write_bytes(b"x")
    (keep / m["id"] / "normal_gl.png").write_bytes(b"x")
    lib.update(m["id"], {"output_dir": str(keep)})
    lib.delete(m["id"])
    assert (keep / "other work.png").exists() and (keep / m["id"] / "normal_gl.png").exists()
    assert not lib.folder(m["id"]).exists()


def test_copy_folder_must_be_absolute_and_outside_the_library(store):
    m = lib.create("a")
    for bad in ("Textures", str(lib.SESSIONS), str(lib.folder(m["id"]) / "out")):
        with pytest.raises(LumenError):
            lib.update(m["id"], {"output_dir": bad})


def test_rescan_replaces_only_when_finished(store):
    m = filled()
    before = lib.scan_path(m["id"], "k1").read_bytes()
    _temp(m["id"], "k1")                                 # a scan that never finished
    jobs._cleanup(jobs.Job(m["id"], "scan", "k1"))
    assert lib.scan_path(m["id"], "k1").read_bytes() == before
    assert not list((lib.folder(m["id"]) / "scans").glob(".*"))


def test_changed_scan_drops_the_old_result(store):
    m = filled()
    lib.set_result(m["id"], {"subjects": [], "options": {}})
    assert lib.load(m["id"])["result"]
    assert lib.store_scan(m["id"], "k2", _temp(m["id"], "k2"), dpi=600)["result"] is None


def test_sessions_from_the_old_version_open_unchanged(store):
    d = lib.SESSIONS / "old-leaf-20260712-101010"
    (d / "scans").mkdir(parents=True)
    old = dict(id=d.name, name="Old leaf", created="2026-07-12T10:10:10", status="processing",
               scans=dict(k0=True, k1=True, k2=False, k3=False), result=dict(thetas=[0, 1]),
               config_overrides=dict(capture=dict(dpi=600)))
    (d / "session.json").write_text(json.dumps(old))
    (d / "scans" / "k0.png").write_bytes(b"x")
    m = lib.load(d.name)
    assert m["outdated"] and m["result"] is None and m["status"] == "capturing"
    assert m["scans"] == dict(k0=True, k1=False, k2=False, k3=False)      # k1 is gone from disk
    assert m["capture"]["dpi"] == 600
    assert json.loads((d / "session.json").read_text()) == old            # reading never writes


def test_a_damaged_record_does_not_hide_the_others(store):
    lib.create("good")
    d = lib.SESSIONS / "bad"
    d.mkdir()
    (d / "session.json").write_text("{")
    assert [m["name"] for m in lib.listing()] == ["good"]


@pytest.mark.parametrize("patch", [{"name": "  "}, {"name": "x" * 81}, {"options": {"relief": 99}},
                                   {"options": {"relief": "much"}}, {"options": {"objects": "x"}},
                                   {"options": {"elastic": "no"}}, {"capture": {"dpi": 5}},
                                   {"options": {"relief": float("nan")}}])
def test_bad_values_are_refused(store, patch):
    m = lib.create("a")
    with pytest.raises(LumenError):
        lib.update(m["id"], patch)


def test_only_changed_options_are_stored(store):
    m = lib.create("a")
    assert lib.update(m["id"], {"options": {"relief": 1.0, "clean": 0.2}})["options"] == {"clean": 0.2}


@pytest.mark.parametrize("size,stated,want", [((10200, 14027), None, 1200), ((4960, 7016), 72, 600),
                                              ((3000, 2000), 400, 400), ((3000, 2000), 96, None)])
def test_resolution_guess(size, stated, want):
    assert lib.guess_dpi(*size, stated)[0] == want


def test_copying_again_removes_only_our_old_files(store):
    copy = store / "copy"
    (copy / "subject_02").mkdir(parents=True)
    (copy / "subject_02" / "alpha.png").write_bytes(b"x")
    (copy / "notes.txt").write_bytes(b"mine")
    (store / "outside.png").write_bytes(b"mine")
    (copy / "result.json").write_text(json.dumps({"subjects": [
        {"folder": "subject_02", "files": ["alpha.png", "../../outside.png"]}]}))
    jobs._forget_copy(copy)
    assert not (copy / "subject_02").exists()
    assert (copy / "notes.txt").exists() and (store / "outside.png").exists()


def test_eight_scans_are_optional_and_nothing_is_dropped_silently(store):
    m = filled()
    lib.set_result(m["id"], {"subjects": [], "options": {}})
    m = lib.update(m["id"], {"scan_count": 8})
    assert len(m["scans"]) == 8 and sum(m["scans"].values()) == 4 and m["status"] == "capturing"
    assert m["result"]                                     # the finished maps stay until a scan changes
    lib.store_scan(m["id"], "k4", _temp(m["id"], "k4"), dpi=600)
    with pytest.raises(LumenError, match="Remove scans 5 to 8"):
        lib.update(m["id"], {"scan_count": 4})
    lib.remove_scan(m["id"], "k4")
    assert list(lib.update(m["id"], {"scan_count": 4})["scans"]) == ["k0", "k1", "k2", "k3"]
    for bad in (5, "8", True, None):
        with pytest.raises(LumenError):
            lib.update(m["id"], {"scan_count": bad})
    with pytest.raises(LumenError):
        lib.remove_scan(m["id"], "k4")


def test_sides_use_separate_references_for_scanner_jobs(store, monkeypatch):
    m = filled()
    sid = m["id"]
    for patch in ({"double_sided": 1}, {"double_sided": True, "scan_count": 4}):
        with pytest.raises(LumenError):
            lib.update(sid, patch)
    assert lib.update(sid, {"double_sided": True})["scan_count"] == 8
    assert lib.update(sid, {"double_sided": False})["scan_count"] == 4
    lib.update(sid, {"double_sided": True})
    monkeypatch.setattr(jobs, "start", lambda sid, kind, task, args, finish, role: args[-3:])
    assert jobs.start_scan(sid, "k4") == (None, {}, 4)
    lib.store_scan(sid, "k4", _temp(sid, "k4"), dpi=600)
    assert jobs.start_scan(sid, "k6") == ((str(lib.scan_path(sid, "k4")), 600), {}, 4)
    lib.store_scan(sid, "k6", _temp(sid, "k6"), dpi=600)
    assert set(jobs.start_scan(sid, "k4")[1]) == {"k6"}
    assert set(jobs.start_scan(sid, "k0")[1]) == {"k1", "k2", "k3"}
    with pytest.raises(LumenError, match="Remove scans"):
        lib.update(sid, {"double_sided": False, "scan_count": 8})


def test_the_usual_lamp_side_comes_from_sure_results_of_the_same_scanner(store):
    def built(name, source="scanner", **lamp):
        m = filled(name)
        d = lib.load(m["id"])
        d["capture_sources"] = {r: source for r in lib.roles(d)}
        d["created"] = f"2026-01-0{len(lib.listing())}T00:00:00"
        d["result"] = {"subjects": [], "options": {}, "lamp": dict(crossed=False, **lamp)} if lamp else None
        return lib.save(d)
    new = built("new")
    assert lib.usual_lamp(new) is None
    built("a", side="top", mode="auto", confidence=0.9)
    assert lib.usual_lamp(new) == "top"
    built("b", side="bottom", mode="assumed", confidence=0.1)
    built("c", source="imported", side="left", mode="auto", confidence=1.0)
    assert lib.usual_lamp(new) == "top"                    # neither a guess nor another scanner counts
    built("d", side="bottom", mode="manual", confidence=0.0)
    assert lib.usual_lamp(new) == "bottom"                 # what the person chose does
    assert lib.usual_lamp(built("e", source="imported")) is None
    new["scanner"] = "Another scanner"
    assert lib.usual_lamp(lib.save(new)) is None           # its lamp may be on the other side


def test_a_scan_remembers_its_scanner(store):
    m = filled()
    assert lib.store_scan(m["id"], "k1", _temp(m["id"], "k1"), dpi=600, scanner="Beta")["scanner"] == "Beta"
    m = lib.store_scan(m["id"], "k2", _temp(m["id"], "k2"), dpi=600, source="imported")
    assert m["scanner"] == "Beta"


def test_redoing_one_scan_leaves_the_others_alone(store):
    m = filled()
    before = {r: lib.scan_path(m["id"], r).read_bytes() for r in ("k0", "k2", "k3")}
    checks = {r: lib.load(m["id"])["checks"].get(r) for r in before}
    m = lib.store_scan(m["id"], "k1", _temp(m["id"], "k1"), dpi=600)
    assert all(m["scans"].values())
    assert {r: lib.scan_path(m["id"], r).read_bytes() for r in before} == before
    assert {r: m["checks"].get(r) for r in before} == checks


def test_scans_can_be_made_in_any_order(store):
    m = lib.create("Any order")
    for r in ("k2", "k0", "k3"):
        m = lib.store_scan(m["id"], r, _temp(m["id"], r), dpi=600)
    assert [r for r, there in m["scans"].items() if there] == ["k0", "k2", "k3"]
