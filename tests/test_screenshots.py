"""Pure helpers of scripts/dashboard_screenshots.py (file names and cropping); the browser part is not tested."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("choreographer")
from PIL import Image  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "dashboard_screenshots", Path(__file__).resolve().parents[1] / "scripts" / "dashboard_screenshots.py")
ds = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ds)


def test_slug_is_lowercase_dashed_and_short():
    assert ds._slug("1. Signal states, reconstructed!") == "1-signal-states-reconstructed"
    assert len(ds._slug("x" * 100)) == 40
    assert ds._slug("  --Hello--  ") == "hello"


def test_trim_bottom_cuts_empty_space_below_content():
    img = Image.new("RGB", (800, 1000), "white")
    img.paste(Image.new("RGB", (200, 100), "black"), (400, 200))   # content right of the sidebar, ends at y=300
    out = ds._trim_bottom(img, keep=40)
    assert out.size == (800, 340)


def test_trim_bottom_ignores_the_sidebar_and_keeps_blank_pages():
    img = Image.new("RGB", (800, 1000), "white")
    img.paste(Image.new("RGB", (100, 900), "black"), (0, 50))      # only the sidebar has anything
    assert ds._trim_bottom(img).size == (800, 1000)
