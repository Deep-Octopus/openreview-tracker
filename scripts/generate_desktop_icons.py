#!/usr/bin/env python3
"""Generate Tauri v2 app icons (.png, .icns, .ico) and menu bar / tray icons from the monitor.svg geometry."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = ROOT / "desktop" / "src-tauri" / "icons"

BRAND_GREEN = (53, 103, 80, 255)  # #356750 from monitor-ui/public/assets/monitor.svg
WHITE = (255, 255, 255, 255)
BLACK = (0, 0, 0, 255)


def _draw_mark(draw: ImageDraw.ImageDraw, size: int, stroke_color: tuple[int, int, int, int], *, stroke_scale: float = 1.0) -> None:
    """Draw the 32x32 monitor.svg viewfinder brackets + center circle scaled to `size`."""
    s = size / 32.0
    w = max(1, round(1.6 * s * stroke_scale))

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x * s, y * s)

    # Four corner brackets matching: M9 13V9h4m6 0h4v4m0 6v4h-4m-6 0H9v-4
    brackets = [
        [pt(9, 13), pt(9, 9), pt(13, 9)],
        [pt(19, 9), pt(23, 9), pt(23, 13)],
        [pt(23, 19), pt(23, 23), pt(19, 23)],
        [pt(13, 23), pt(9, 23), pt(9, 19)],
    ]
    for poly in brackets:
        draw.line(poly, fill=stroke_color, width=w, joint="curve")
        # Round endcaps for crisp anti-aliased appearance at small sizes
        r = w / 2.0
        for px, py in (poly[0], poly[1], poly[2]):
            draw.ellipse((px - r, py - r, px + r, py + r), fill=stroke_color)

    # Center circle matching: <circle cx="16" cy="16" r="3.5" .../>
    cx, cy, r = 16.0 * s, 16.0 * s, 3.5 * s
    bbox = (cx - r, cy - r, cx + r, cy + r)
    draw.ellipse(bbox, outline=stroke_color, width=w)


def render_app_icon(target_size: int) -> Image.Image:
    """Render supersampled color app icon matching monitor.svg."""
    hi = max(1024, target_size * 4)
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    radius = round(hi * (9.0 / 32.0))
    # Leave subtle padding (4%) so macOS Big Sur+ icon silhouette breathes naturally
    pad = round(hi * 0.04)
    draw.rounded_rectangle((pad, pad, hi - pad, hi - pad), radius=radius, fill=BRAND_GREEN)
    _draw_mark(draw, hi, WHITE, stroke_scale=1.12)
    return img.resize((target_size, target_size), Image.Resampling.LANCZOS)


def render_tray_template(target_size: int = 44) -> Image.Image:
    """Render monochrome black-on-transparent macOS Menu Bar template icon (22pt @2x)."""
    hi = target_size * 8
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Slightly bolder strokes and larger geometry so it reads cleanly at 18-22pt in Menu Bar
    s = hi / 32.0
    w = max(1, round(2.5 * s))

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x * s, y * s)

    brackets = [
        [pt(5, 12), pt(5, 5), pt(12, 5)],
        [pt(20, 5), pt(27, 5), pt(27, 12)],
        [pt(27, 20), pt(27, 27), pt(20, 27)],
        [pt(12, 27), pt(5, 27), pt(5, 20)],
    ]
    for poly in brackets:
        draw.line(poly, fill=BLACK, width=w, joint="curve")
        r = w / 2.0
        for px, py in (poly[0], poly[1], poly[2]):
            draw.ellipse((px - r, py - r, px + r, py + r), fill=BLACK)

    cx, cy, r = 16.0 * s, 16.0 * s, 5.0 * s
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=w)
    return img.resize((target_size, target_size), Image.Resampling.LANCZOS)


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    master = render_app_icon(1024)

    png_targets = {
        "32x32.png": 32,
        "128x128.png": 128,
        "128x128@2x.png": 256,
        "icon.png": 512,
        "tray-color.png": 64,
    }
    for name, sz in png_targets.items():
        master.resize((sz, sz), Image.Resampling.LANCZOS).save(ICONS_DIR / name, format="PNG")

    # Windows multi-size .ico
    master.save(
        ICONS_DIR / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    # macOS Menu Bar template icon (44x44 monochrome)
    render_tray_template(44).save(ICONS_DIR / "tray-template.png", format="PNG")

    # macOS .icns via iconutil (fallback to Pillow ICNS on non-macOS)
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
                master.resize((sz, sz), Image.Resampling.LANCZOS).save(iconset / fname, format="PNG")
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)
    else:
        master.save(icns_path, format="ICNS")

    print(f"Generated desktop icons in {ICONS_DIR}")


if __name__ == "__main__":
    main()
