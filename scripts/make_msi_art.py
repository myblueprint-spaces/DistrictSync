"""Generate the MSI wizard art (DSYNC-125): ``deploy/msi/top-banner.bmp`` and ``deploy/msi/dialog.bmp``.

vpk 1.2.161 takes ``--msiTopBanner`` (493x58 BMP, the strip across the top of every inner dialog) and
``--msiDialogBackground`` (493x312 BMP, the Welcome and Finish dialogs). The WiX dialogs draw their own black
text over both, so the art keeps the text areas white: the banner's mark sits at the right edge, and the dialog's
brand panel is a strip down the left side, clear of the text column.

The colours are ``src/ui_flet/tokens.py``'s brand primitives (the ONE source of brand hex) and the mark is
``assets/districtsync.ico`` (the app's own icon). Run it by hand after a brand change and commit the BMPs; it is
not run in CI because the wordmark font (Segoe UI) is a Windows font. ``tests/test_msi_art.py`` pins the sizes.

    python scripts/make_msi_art.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.ui_flet import tokens  # noqa: E402  (after the path insert, so the script runs from anywhere)

OUT_DIR = ROOT / "deploy" / "msi"
TOP_BANNER = OUT_DIR / "top-banner.bmp"
DIALOG = OUT_DIR / "dialog.bmp"
BANNER_SIZE = (493, 58)
DIALOG_SIZE = (493, 312)
PANEL_WIDTH = 124  # the WiX Welcome/Finish text starts at X=135 dialog units, about pixel 180 of this bitmap
ICON = ROOT / "assets" / "districtsync.ico"


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mark(size: int) -> Image.Image:
    ico = Image.open(ICON)
    ico.size = (256, 256)  # the largest frame, downscaled - never an upscaled small frame
    ico.load()
    return ico.convert("RGBA").resize((size, size), Image.LANCZOS)


def _font(size: int, *, bold: bool) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def top_banner() -> Image.Image:
    img = Image.new("RGB", BANNER_SIZE, _rgb(tokens.WHITE))
    mark = _mark(40)
    img.paste(mark, (BANNER_SIZE[0] - 40 - 12, (BANNER_SIZE[1] - 40) // 2), mark)
    return img


def dialog() -> Image.Image:
    w, h = DIALOG_SIZE
    img = Image.new("RGB", DIALOG_SIZE, _rgb(tokens.WHITE))
    top, bottom = _rgb(tokens.MB_DARK), _rgb(tokens.MB_PRIMARY)
    draw = ImageDraw.Draw(img)
    for y in range(h):  # navy at the top fading to myBlueprint blue
        t = y / (h - 1)
        draw.line([(0, y), (PANEL_WIDTH - 1, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    mark = _mark(72)
    img.paste(mark, ((PANEL_WIDTH - 72) // 2, 32), mark)
    white = _rgb(tokens.WHITE)
    for text, size, bold, y in (("DistrictSync", 15, True, 116), ("myBlueprint", 12, False, h - 34)):
        font = _font(size, bold=bold)
        tw = draw.textlength(text, font=font)
        draw.text(((PANEL_WIDTH - tw) / 2, y), text, font=font, fill=white)
    return img


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    top_banner().save(TOP_BANNER, format="BMP")
    dialog().save(DIALOG, format="BMP")
    print(f"wrote {TOP_BANNER.relative_to(ROOT)} and {DIALOG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
