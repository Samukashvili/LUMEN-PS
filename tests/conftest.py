"""Shared fixtures.  Every test uses its own temporary library."""
import cv2
import numpy as np
import pytest

from lumenps import library
from synthetic import leaf_scene, render_scans


def write_png(path, rgb):
    ok, buf = cv2.imencode(".png", rgb[..., ::-1])
    path.write_bytes(buf.tobytes())
    return path


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "SESSIONS", tmp_path / "sessions")
    (tmp_path / "sessions").mkdir()
    return tmp_path


@pytest.fixture(scope="session")
def leaf():
    """A veined leaf scanned four times, with known height, colour and turns."""
    return render_scans(leaf_scene((760, 560), seed=2), seed=5)


@pytest.fixture(scope="session")
def leaf_files(leaf, tmp_path_factory):
    d = tmp_path_factory.mktemp("leaf")
    return [write_png(d / f"k{i}.png", s) for i, s in enumerate(leaf.scans)]


def blank(h=400, w=500):
    return np.full((h, w, 3), 245, np.uint8)
