"""DSYNC-125: the MSI wizard art in ``deploy/msi/`` is what vpk 1.2.161's flags demand (``--msiTopBanner`` 493x58 BMP,
``--msiDialogBackground`` 493x312 BMP), drawn by ``scripts/make_msi_art.py`` from the brand tokens, and kept out of
``assets/`` (which every build bundles into the app)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image

from src.ui_flet import tokens

_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("make_msi_art", _ROOT / "scripts" / "make_msi_art.py")
assert _spec is not None and _spec.loader is not None
art = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(art)


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def test_the_committed_bitmaps_are_24_bit_bmps_of_the_sizes_vpk_takes():
    for path, size in ((art.TOP_BANNER, (493, 58)), (art.DIALOG, (493, 312))):
        with Image.open(path) as img:
            assert (img.format, img.size, img.mode) == ("BMP", size, "RGB"), path


def test_the_text_areas_wix_draws_on_stay_white():
    white = _rgb(tokens.WHITE)
    with Image.open(art.TOP_BANNER) as banner:
        assert all(banner.getpixel((x, y)) == white for x in range(0, 400, 7) for y in range(0, 58, 5))
    with Image.open(art.DIALOG) as dialog:
        assert all(dialog.getpixel((x, y)) == white for x in range(135, 493, 7) for y in range(0, 312, 7))
        # positive twin: the brand panel is there, navy at the top and myBlueprint blue at the bottom
        assert dialog.getpixel((2, 0)) == _rgb(tokens.MB_DARK)
        assert dialog.getpixel((2, 311)) == _rgb(tokens.MB_PRIMARY)


def test_the_generator_draws_the_committed_shapes():
    assert art.top_banner().size == (493, 58)
    assert art.dialog().size == (493, 312)


def test_the_art_is_not_bundled_into_the_app():
    assert art.OUT_DIR == _ROOT / "deploy" / "msi"
    assert not list((_ROOT / "assets").rglob("*.bmp"))
