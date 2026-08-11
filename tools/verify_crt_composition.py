#!/usr/bin/env python3
"""Verify CRT overlay/control composition without a browser or display."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from PIL import Image

import build_crt_assets as crt


ROOT = Path(__file__).resolve().parents[1]
VIEWPORT = (1920, 1080)
CSS_PATH = ROOT / "eyes.css"

CONTROL_BOXES = {
    "power": crt.POWER_BUTTON_BOX,
    "eyes": crt.EYES_BUTTON_BOX,
    "status": crt.STATUS_BUTTON_BOX,
    "battery": crt.BATTERY_KNOB_BOX,
}

DIM_OVERLAYS = {
    "power_sleep": ("assets/crt-dim-power-sleep.png", crt.POWER_BUTTON_BOX),
    "power_pressed": ("assets/crt-dim-power-pressed.png", crt.POWER_BUTTON_BOX),
    "eyes_pressed": ("assets/crt-dim-eyes-pressed.png", crt.EYES_BUTTON_BOX),
    "status_pressed": ("assets/crt-dim-status-pressed.png", crt.STATUS_BUTTON_BOX),
}


def parse_css_vars() -> dict[str, tuple[float, str]]:
    css = CSS_PATH.read_text(encoding="utf-8")
    values: dict[str, tuple[float, str]] = {}
    for name, raw, unit in re.findall(r"(--crt-[\w-]+)\s*:\s*([0-9.]+)(vw|vh)\s*;", css):
        values[name] = (float(raw), unit)
    return values


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def count_visible(alpha: Image.Image, threshold: int = 8) -> int:
    return sum(1 for value in alpha.getdata() if value > threshold)


def verify_css_coordinates() -> None:
    vars_by_name = parse_css_vars()
    for name, box in CONTROL_BOXES.items():
        x1, y1, x2, y2 = box
        expected = {
            f"--crt-{name}-x": (x1 / VIEWPORT[0] * 100, "vw"),
            f"--crt-{name}-y": (y1 / VIEWPORT[1] * 100, "vh"),
            f"--crt-{name}-w": ((x2 - x1) / VIEWPORT[0] * 100, "vw"),
            f"--crt-{name}-h": ((y2 - y1) / VIEWPORT[1] * 100, "vh"),
        }
        for var, (expected_value, expected_unit) in expected.items():
            require(var in vars_by_name, f"missing CSS coordinate variable {var}")
            actual_value, actual_unit = vars_by_name[var]
            require(actual_unit == expected_unit, f"{var} uses {actual_unit}, expected {expected_unit}")
            px_scale = VIEWPORT[0] if expected_unit == "vw" else VIEWPORT[1]
            error_px = abs(actual_value - expected_value) / 100 * px_scale
            require(error_px < 0.02, f"{var} drifted by {error_px:.3f}px")


def verify_frame_cutouts_and_baked_buttons() -> None:
    frame = Image.open(ROOT / "assets/crt-reference-overlay.png").convert("RGBA")
    screen_alpha = frame.crop(crt.SCREEN_BOX).getchannel("A")
    require(screen_alpha.getextrema()[0] == 0, "screen is not cut out of CRT frame")

    battery_alpha = frame.crop(crt.BATTERY_KNOB_BOX).getchannel("A")
    require(battery_alpha.getextrema()[0] == 0, "battery knob aperture is not cut out")

    for name in ("power", "eyes", "status"):
        alpha = frame.crop(CONTROL_BOXES[name]).getchannel("A")
        minimum, maximum = alpha.getextrema()
        require(minimum > 150 and maximum > 150, f"{name} button should be baked into frame, not cut out")


def verify_dim_overlays_only_replace_blue() -> None:
    frame = Image.open(ROOT / "assets/crt-reference-overlay.png").convert("RGBA")
    for name, (path, box) in DIM_OVERLAYS.items():
        overlay = Image.open(ROOT / path).convert("RGBA")
        source = frame.crop(box)
        require(overlay.size == source.size, f"{path} size {overlay.size} does not match control crop {source.size}")
        alpha = overlay.getchannel("A")
        require(alpha.getextrema()[0] == 0, f"{path} is not transparent outside blue pixels")
        require(count_visible(alpha) > 0, f"{path} has no visible dim pixels")

        for index, (source_pixel, overlay_pixel) in enumerate(zip(source.getdata(), overlay.getdata())):
            if overlay_pixel[3] == 0:
                continue
            require(
                source_pixel[2] > source_pixel[0] + 10,
                f"{path} changes a non-blue source pixel at flat index {index}",
            )
            require(
                overlay_pixel[0] <= source_pixel[0]
                and overlay_pixel[1] <= source_pixel[1]
                and overlay_pixel[2] <= source_pixel[2],
                f"{path} brightened a pixel at flat index {index}",
            )


def verify_battery_knob_sprite() -> None:
    knob = Image.open(ROOT / "assets/crt-battery-knob.png").convert("RGBA")
    expected_size = (
        crt.BATTERY_KNOB_BOX[2] - crt.BATTERY_KNOB_BOX[0],
        crt.BATTERY_KNOB_BOX[3] - crt.BATTERY_KNOB_BOX[1],
    )
    require(knob.size == expected_size, f"battery knob size {knob.size} does not match {expected_size}")
    require(knob.getchannel("A").getbbox() is not None, "battery knob has no visible pixels")
    require(crt.BATTERY_REFERENCE_PERCENT == 50, "battery knob source orientation should be 50%")


def compose_controls(output: Path) -> None:
    image = Image.new("RGBA", VIEWPORT, (0, 0, 0, 255))
    image.alpha_composite(Image.open(ROOT / "assets/crt-reference-overlay.png").convert("RGBA"), (0, 0))

    knob = Image.open(ROOT / "assets/crt-battery-knob.png").convert("RGBA")
    percent = 75
    degrees = (percent - crt.BATTERY_REFERENCE_PERCENT) * crt.BATTERY_SWEEP_DEGREES / 100
    rotated = knob.rotate(-degrees, resample=Image.Resampling.BICUBIC, expand=True)
    x, y = crt.BATTERY_KNOB_BOX[:2]
    x -= (rotated.width - knob.width) // 2
    y -= (rotated.height - knob.height) // 2
    image.alpha_composite(rotated, (x, y))

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Optional PNG path for an offline control-composition preview.")
    args = parser.parse_args()

    verify_css_coordinates()
    verify_frame_cutouts_and_baked_buttons()
    verify_dim_overlays_only_replace_blue()
    verify_battery_knob_sprite()
    if args.out:
        compose_controls(args.out)
        print(args.out)
    print("CRT composition verifier: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
