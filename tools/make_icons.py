"""Render the app icons (PNG) from static/icons/icon.svg with headless Edge/Chrome.

Run: python tools/make_icons.py   (needs Edge/Chrome/Chromium; see WISSMA_BROWSER)
Writes static/icons/icon-{32,180,192,512}.png. The SVG is the single source:
edit it, then run this script (iOS and the web manifest need PNGs).
The uncropped original design is kept in assets/icon-original.svg; icon.svg is
the same drawing with a tighter viewBox (8% cut off on each side).
"""

import os
import pathlib
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "icons"
SVG = OUT / "icon.svg"
SIZES = (32, 180, 192, 512)
def find_browser():
    """Chromium-based browser: $WISSMA_BROWSER (full path) or the first one found on PATH."""
    explicit = os.environ.get("WISSMA_BROWSER")
    if explicit:
        return explicit
    for name in ("msedge", "microsoft-edge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("no Edge/Chrome/Chromium found: set WISSMA_BROWSER to its executable path")


def main():
    browser = find_browser()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for size in SIZES:
            page = pathlib.Path(tmp) / f"i{size}.html"
            page.write_text(
                f'<html><body style="margin:0;background:transparent"><img src="{SVG.as_uri()}" '
                f'width="{size}" height="{size}" style="display:block"></body></html>', "utf-8")
            target = OUT / f"icon-{size}.png"
            subprocess.run([browser, "--headless", "--disable-gpu", "--hide-scrollbars",
                            f"--user-data-dir={tmp}/profile", f"--window-size={size},{size}",
                            "--default-background-color=00000000",
                            f"--screenshot={target}", page.as_uri()],
                           check=True, capture_output=True, timeout=60)
            print("wrote", target)


if __name__ == "__main__":
    main()
