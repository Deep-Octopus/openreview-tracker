#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pillow>=10.0.0",
#     "resvg-py>=0.2.0",
# ]
# ///
"""Generate Tauri v2 desktop icons (.png, .icns, .ico) and tray icons from the pure-vector Swiss minimal SVGs.

Recommended invocation (zero system C-library dependencies, reproducible anywhere):
    uv run scripts/generate_desktop_icons.py

Or with a Python environment that has `pillow` and one of (`resvg-py`, `cairosvg`, or `rsvg-convert` on PATH):
    python3 scripts/generate_desktop_icons.py
"""
from __future__ import annotations

import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
ICONS_DIR = ROOT / "desktop" / "src-tauri" / "icons"

APP_ICON_SVG = ASSETS_DIR / "app-icon.svg"
LOGO_SVG = ASSETS_DIR / "logo.svg"
TRAY_TEMPLATE_SVG = ASSETS_DIR / "tray-template.svg"
MONITOR_SVG = ROOT / "monitor-ui" / "public" / "assets" / "monitor.svg"


def rasterize_svg(svg_path: Path, size: int, *, supersample: int = 2) -> Image.Image:
    """Rasterize an SVG file into an RGBA PIL Image of `(size, size)` with crisp anti-aliasing."""
    render_size = max(size, size * supersample)
    svg_text = svg_path.read_text(encoding="utf-8")

    png_bytes: bytes | None = None

    # 1. Preferred: resvg-py (Rust resvg engine, exact SVG filters/gradients, zero native C deps)
    try:
        import resvg_py  # type: ignore[import-not-found]

        png_bytes = resvg_py.svg_to_bytes(
            svg_string=svg_text,
            width=render_size,
            height=render_size,
        )
    except ImportError:
        pass

    # 2. Fallback: rsvg-convert CLI (librsvg)
    if png_bytes is None and shutil.which("rsvg-convert"):
        proc = subprocess.run(
            [
                "rsvg-convert",
                "-w",
                str(render_size),
                "-h",
                str(render_size),
                str(svg_path),
            ],
            check=True,
            capture_output=True,
        )
        png_bytes = proc.stdout

    # 3. Fallback: cairosvg
    if png_bytes is None:
        try:
            import cairosvg  # type: ignore[import-not-found]

            png_bytes = cairosvg.svg2png(
                bytestring=svg_text.encode("utf-8"),
                output_width=render_size,
                output_height=render_size,
            )
        except ImportError:
            pass

    if png_bytes is None:
        raise RuntimeError(
            "No SVG rasterizer available. Run via `uv run scripts/generate_desktop_icons.py` "
            "or install `resvg-py` (or `rsvg-convert` / `cairosvg`)."
        )

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    if img.size != (size, size):
        img = img.resize((size, size), Image.Resampling.LANCZOS)
    return img


def write_png_ico(frames: list[tuple[int, Image.Image]], output_path: Path) -> None:
    """Write a multi-resolution Windows .ico file containing lossless RGBA PNG frames."""
    encoded: list[tuple[int, bytes]] = []
    for sz, im in frames:
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        encoded.append((sz, buf.getvalue()))

    count = len(encoded)
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    offset = 6 + 16 * count
    payload = bytearray()

    for sz, png_data in encoded:
        dim = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,  # color palette count
                0,  # reserved
                1,  # color planes
                32,  # bits per pixel
                len(png_data),
                offset,
            )
        )
        payload.extend(png_data)
        offset += len(png_data)

    output_path.write_bytes(header + bytes(entries) + bytes(payload))


def main() -> None:
    for required in (APP_ICON_SVG, LOGO_SVG, TRAY_TEMPLATE_SVG, MONITOR_SVG):
        if not required.is_file():
            raise FileNotFoundError(f"Missing vector source: {required}")

    ICONS_DIR.mkdir(parents=True, exist_ok=True)

    # Render high-resolution master from macOS HIG 1024x1024 SVG (2048px supersampled)
    master_app = rasterize_svg(APP_ICON_SVG, 1024, supersample=2)

    # Standard Tauri PNG bundle targets
    png_targets: dict[str, Image.Image] = {
        "32x32.png": rasterize_svg(APP_ICON_SVG, 32, supersample=4),
        "128x128.png": rasterize_svg(APP_ICON_SVG, 128, supersample=4),
        "128x128@2x.png": rasterize_svg(APP_ICON_SVG, 256, supersample=4),
        "icon.png": rasterize_svg(APP_ICON_SVG, 512, supersample=2),
        # Windows / Linux tray icon: crisp tight-framed card for 16-24px system trays
        "tray-color.png": rasterize_svg(MONITOR_SVG, 64, supersample=4),
        # macOS Menu Bar monochrome template icon (22pt @2x = 44x44 pure black on transparent)
        "tray-template.png": rasterize_svg(TRAY_TEMPLATE_SVG, 44, supersample=4),
    }
    for name, img in png_targets.items():
        img.save(ICONS_DIR / name, format="PNG", optimize=True)

    # Windows multi-resolution .ico (lossless PNG frames at 16/24/32/48/64/128/256):
    # Use optically tuned monitor.svg for tiny 16-32px frames and tight-framed logo.svg for 48-256px frames.
    ico_frames: list[tuple[int, Image.Image]] = [
        (16, rasterize_svg(MONITOR_SVG, 16, supersample=8)),
        (24, rasterize_svg(MONITOR_SVG, 24, supersample=8)),
        (32, rasterize_svg(MONITOR_SVG, 32, supersample=4)),
        (48, rasterize_svg(LOGO_SVG, 48, supersample=4)),
        (64, rasterize_svg(LOGO_SVG, 64, supersample=4)),
        (128, rasterize_svg(LOGO_SVG, 128, supersample=4)),
        (256, rasterize_svg(LOGO_SVG, 256, supersample=2)),
    ]
    write_png_ico(ico_frames, ICONS_DIR / "icon.ico")

    # macOS .icns via native iconutil (complete 16..1024 + @2x iconset)
    icns_path = ICONS_DIR / "icon.icns"
    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "OpenReviewTracker.iconset"
            iconset.mkdir()
            iconset_specs = [
                ("icon_16x16.png", 16),
                ("icon_16x16@2x.png", 32),
                ("icon_32x32.png", 32),
                ("icon_32x32@2x.png", 64),
                ("icon_128x128.png", 128),
                ("icon_128x128@2x.png", 256),
                ("icon_256x256.png", 256),
                ("icon_256x256@2x.png", 512),
                ("icon_512x512.png", 512),
                ("icon_512x512@2x.png", 1024),
            ]
            for fname, sz in iconset_specs:
                im = master_app if sz == 1024 else rasterize_svg(APP_ICON_SVG, sz, supersample=4 if sz <= 256 else 2)
                im.save(iconset / fname, format="PNG", optimize=True)
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)
    else:
        master_app.save(icns_path, format="ICNS")

    print(f"Generated Swiss minimal desktop icons in {ICONS_DIR}")


if __name__ == "__main__":
    main()
