#!/usr/bin/env python3
"""Verify CRT overlay/sprite composition without a browser or physical display."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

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

CONTROL_SPRITES = {
    "power": [
        "assets/crt-button-power-awake.png",
        "assets/crt-button-power-sleep.png",
        "assets/crt-button-power-pressed.png",
    ],
    "eyes": [
        "assets/crt-button-eyes-unpressed.png",
        "assets/crt-button-eyes-pressed.png",
    ],
    "status": [
        "assets/crt-button-status-unpressed.png",
        "assets/crt-button-status-pressed.png",
    ],
    "battery": [
        "assets/battery-knob/battery-000.png",
        "assets/battery-knob/battery-050.png",
        "assets/battery-knob/battery-100.png",
    ],
}

COMPOSITE_SPRITES = {
    "power": "assets/crt-button-power-awake.png",
    "eyes": "assets/crt-button-eyes-unpressed.png",
    "status": "assets/crt-button-status-unpressed.png",
    "battery": "assets/battery-knob/battery-075.png",
}


def count_strong_pixels(image: Image.Image, threshold: int = 8) -> int:
    return sum(1 for value in image.getdata() if value > threshold)


def parse_css_vars() -> dict[str, tuple[float, str]]:
    css = CSS_PATH.read_text(encoding="utf-8")
    values: dict[str, tuple[float, str]] = {}
    for name, raw, unit in re.findall(r"(--crt-[\w-]+)\s*:\s*([0-9.]+)(vw|vh)\s*;", css):
        values[name] = (float(raw), unit)
    return values


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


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


def verify_overlay_cutouts() -> None:
    overlay = Image.open(ROOT / "assets/crt-reference-overlay.png").convert("RGBA")
    masks = crt.control_masks()
    for name, box in CONTROL_BOXES.items():
        alpha = overlay.crop(box).getchannel("A")
        mask = masks[name][1]
        expanded_mask = mask.filter(ImageFilter.MaxFilter(5))
        clear = alpha.point(lambda value: 255 - value)
        clear_count = count_strong_pixels(clear)
        mask_count = count_strong_pixels(mask)
        outside_clear = ImageChops.multiply(clear, ImageChops.invert(expanded_mask))
        require(alpha.getextrema() == (0, 255), f"{name} overlay cutout does not span transparent and opaque alpha")
        require(count_strong_pixels(outside_clear) == 0, f"{name} overlay cutout leaks outside the control mask")
        require(abs(clear_count - mask_count) / max(1, mask_count) < 0.015, f"{name} overlay cutout size does not match mask")


def verify_sprite_alpha() -> None:
    masks = crt.control_masks()
    for name, sprites in CONTROL_SPRITES.items():
        mask = masks[name][1]
        expanded_mask = mask.filter(ImageFilter.MaxFilter(5))
        for sprite_path in sprites:
            image = Image.open(ROOT / sprite_path).convert("RGBA")
            require(image.size == mask.size, f"{sprite_path} size {image.size} does not match mask {mask.size}")
            alpha = image.getchannel("A")
            outside_alpha = ImageChops.multiply(alpha, ImageChops.invert(expanded_mask))
            require(count_strong_pixels(outside_alpha) == 0, f"{sprite_path} has visible alpha outside the control mask")


def verify_power_sleep_only_mutes_lamp() -> None:
    awake = Image.open(ROOT / "assets/crt-button-power-awake.png").convert("RGBA")
    sleep = Image.open(ROOT / "assets/crt-button-power-sleep.png").convert("RGBA")
    require(awake.getchannel("A").tobytes() == sleep.getchannel("A").tobytes(), "power sleep sprite changed the silhouette")
    diff = ImageChops.difference(awake, sleep).convert("L")
    changed = diff.point(lambda value: 255 if value > 18 else 0)
    bbox = changed.getbbox()
    require(bbox is not None, "power sleep sprite did not change")
    x1, y1, x2, y2 = bbox
    require(x1 >= 35 and y1 >= 35 and x2 <= 100 and y2 <= 100, f"power sleep change escaped lamp area: {bbox}")
    require(count_strong_pixels(changed) < 2200, "power sleep change is too broad and likely rectangular")


def compose_controls(output: Path) -> None:
    image = Image.new("RGBA", VIEWPORT, (0, 0, 0, 255))
    for name, sprite_path in COMPOSITE_SPRITES.items():
        image.alpha_composite(Image.open(ROOT / sprite_path).convert("RGBA"), CONTROL_BOXES[name][:2])
    image.alpha_composite(Image.open(ROOT / "assets/crt-reference-overlay.png").convert("RGBA"), (0, 0))
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Optional PNG path for an offline control-composition preview.")
    args = parser.parse_args()

    verify_css_coordinates()
    verify_overlay_cutouts()
    verify_sprite_alpha()
    verify_power_sleep_only_mutes_lamp()
    if args.out:
        compose_controls(args.out)
        print(args.out)
    print("CRT composition verifier: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
