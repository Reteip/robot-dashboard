#!/usr/bin/env python3
"""Build CRT overlay/control assets from the supplied source sprites.

The CRT cabinet frame owns the physical button artwork.  Runtime controls are
invisible hit areas plus small transparent PNG overlays that locally replace
only blue/cyan pixels when a button is pressed or powered down.  The battery is
one separate knob sprite rotated by CSS around its center.
"""

from __future__ import annotations

from collections.abc import Iterable
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SOURCE_DIR = ASSETS / "source-crt"
VIEWPORT = (1920, 1080)
BATTERY_REFERENCE_PERCENT = 50
BATTERY_SWEEP_DEGREES = 270

SOURCE_FRAME = SOURCE_DIR / "crt-frame-source.png"
SOURCE_OVERLAY = SOURCE_DIR / "crt-reference-overlay-source.png"
SOURCE_KNOB = SOURCE_DIR / "crt-battery-knob-50-source.png"
SOURCE_BUTTONS = {
    "power": SOURCE_DIR / "crt-button-power-source.png",
    "eyes": SOURCE_DIR / "crt-button-eyes-source.png",
    "status": SOURCE_DIR / "crt-button-status-source.png",
    "battery": SOURCE_DIR / "crt-battery-knob-canvas-source.png",
}


def resized_source(path: Path, size: tuple[int, int] = VIEWPORT) -> Image.Image:
    return Image.open(path).convert("RGBA").resize(size, Image.Resampling.LANCZOS)


def frame_source_path() -> Path:
    return SOURCE_FRAME if SOURCE_FRAME.exists() else SOURCE_OVERLAY


def knob_source_path() -> Path:
    return SOURCE_KNOB if SOURCE_KNOB.exists() else SOURCE_BUTTONS["battery"]


def frame_source() -> Image.Image:
    return resized_source(frame_source_path())


def alpha_bbox(image: Image.Image, threshold: int = 8) -> tuple[int, int, int, int]:
    bbox = image.getchannel("A").point(lambda value: 255 if value > threshold else 0).getbbox()
    if bbox is None:
        raise ValueError(f"{image!r} has no visible alpha")
    return bbox


def visible_pixel_bbox(image: Image.Image, threshold: int = 10) -> tuple[int, int, int, int]:
    """Return visible non-black bounds; works for opaque black-background knob canvases."""
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] < 255:
        return alpha_bbox(image)

    mask = Image.new("L", image.size, 0)
    output = mask.load()
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            red, green, blue, _alpha = pixels[x, y]
            if max(red, green, blue) > threshold:
                output[x, y] = 255
    bbox = mask.getbbox()
    if bbox is None:
        raise ValueError(f"{image!r} has no visible non-black pixels")
    return bbox


def transparent_components(
    image: Image.Image,
    *,
    threshold: int = 8,
    minimum_area: int = 100,
) -> list[tuple[int, tuple[int, int, int, int]]]:
    """Return connected transparent alpha components as ``(area, bbox)``."""
    alpha = image.getchannel("A")
    width, height = alpha.size
    pixels = alpha.load()
    seen = bytearray(width * height)
    components: list[tuple[int, tuple[int, int, int, int]]] = []

    for y in range(height):
        for x in range(width):
            index = y * width + x
            if seen[index] or pixels[x, y] >= threshold:
                continue

            seen[index] = 1
            stack = [(x, y)]
            min_x = max_x = x
            min_y = max_y = y
            area = 0

            while stack:
                current_x, current_y = stack.pop()
                area += 1
                min_x = min(min_x, current_x)
                max_x = max(max_x, current_x)
                min_y = min(min_y, current_y)
                max_y = max(max_y, current_y)

                for next_x, next_y in (
                    (current_x + 1, current_y),
                    (current_x - 1, current_y),
                    (current_x, current_y + 1),
                    (current_x, current_y - 1),
                ):
                    if not (0 <= next_x < width and 0 <= next_y < height):
                        continue
                    next_index = next_y * width + next_x
                    if seen[next_index] or pixels[next_x, next_y] >= threshold:
                        continue
                    seen[next_index] = 1
                    stack.append((next_x, next_y))

            if area >= minimum_area:
                components.append((area, (min_x, min_y, max_x + 1, max_y + 1)))

    return sorted(components, reverse=True)


def interior_transparent_components(image: Image.Image) -> list[tuple[int, tuple[int, int, int, int]]]:
    width, height = image.size
    components = transparent_components(image)
    return [
        (area, bbox)
        for area, bbox in components
        if bbox[0] > 0 and bbox[1] > 0 and bbox[2] < width and bbox[3] < height
    ]


def source_screen_box() -> tuple[int, int, int, int]:
    overlay = frame_source()
    components = interior_transparent_components(overlay)
    if not components:
        raise ValueError("CRT overlay source does not contain a transparent screen cutout")
    return components[0][1]


def source_control_box(name: str) -> tuple[int, int, int, int]:
    if name == "battery":
        return visible_pixel_bbox(resized_source(knob_source_path()))
    return alpha_bbox(resized_source(SOURCE_BUTTONS[name]))


# Coordinates are derived from source raster canvases at the 1920×1080
# dashboard viewport size.  The frame remains the visual authority; hit areas
# and dim overlays follow these boxes.
SCREEN_BOX = source_screen_box()
POWER_BUTTON_BOX = source_control_box("power")
EYES_BUTTON_BOX = source_control_box("eyes")
STATUS_BUTTON_BOX = source_control_box("status")
BATTERY_KNOB_BOX = source_control_box("battery")


def control_boxes() -> dict[str, tuple[int, int, int, int]]:
    return {
        "power": POWER_BUTTON_BOX,
        "eyes": EYES_BUTTON_BOX,
        "status": STATUS_BUTTON_BOX,
        "battery": BATTERY_KNOB_BOX,
    }


def control_masks() -> dict[str, tuple[tuple[int, int, int, int], Image.Image]]:
    overlay = resized_source(SOURCE_OVERLAY)
    masks: dict[str, tuple[tuple[int, int, int, int], Image.Image]] = {}
    for name, box in control_boxes().items():
        alpha = overlay.crop(box).getchannel("A")
        clear = ImageChops.invert(alpha)
        masks[name] = (box, clear.point(lambda value: 255 if value > 8 else 0))
    return masks


def crop_from_canvas(path: Path, box: tuple[int, int, int, int]) -> Image.Image:
    return resized_source(path).crop(box)


def blue_pixel_mask(image: Image.Image) -> Image.Image:
    """Select only the luminous blue/cyan pixels, leaving black plastic intact."""
    mask = Image.new("L", image.size, 0)
    output = mask.load()
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            red, green, blue, alpha = pixels[x, y]
            if alpha <= 0:
                continue
            spread = max(red, green, blue) - min(red, green, blue)
            blue_dominant = blue >= 40 and spread >= 18 and blue > red + 16 and blue >= green - 30
            cyan_dominant = green >= 56 and blue >= 56 and spread >= 18 and max(green, blue) > red + 22
            if blue_dominant or cyan_dominant:
                output[x, y] = alpha
    return mask.filter(ImageFilter.GaussianBlur(0.15)).point(lambda value: 255 if value > 12 else 0)


def dim_blue_overlay(image: Image.Image, factor: float) -> Image.Image:
    """Transparent patch that replaces only dimmed blue/cyan pixels."""
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    mask = blue_pixel_mask(image)
    overlay_pixels = overlay.load()
    source_pixels = image.load()
    mask_pixels = mask.load()
    for y in range(image.height):
        for x in range(image.width):
            if not mask_pixels[x, y]:
                continue
            red, green, blue, alpha = source_pixels[x, y]
            overlay_pixels[x, y] = (
                round(red * factor),
                round(green * factor),
                round(blue * factor),
                alpha,
            )
    return overlay


def save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def legacy_frame_with_baked_buttons() -> Image.Image:
    """Fallback for older source sets where button caps are separate sprites."""
    frame = resized_source(SOURCE_OVERLAY)
    for name in ("power", "eyes", "status"):
        box = control_boxes()[name]
        frame.alpha_composite(crop_from_canvas(SOURCE_BUTTONS[name], box), box[:2])
    return frame


def build_frame_overlay() -> None:
    frame = frame_source()
    for name in ("power", "eyes", "status"):
        box = control_boxes()[name]
        frame.alpha_composite(crop_from_canvas(SOURCE_BUTTONS[name], box), box[:2])
    save_png(frame, ASSETS / "crt-reference-overlay.png")


def save_dim_overlays() -> None:
    frame = Image.open(ASSETS / "crt-reference-overlay.png").convert("RGBA")
    specs = {
        "eyes": ("crt-dim-eyes-pressed.png", EYES_BUTTON_BOX, 0.16),
        "status": ("crt-dim-status-pressed.png", STATUS_BUTTON_BOX, 0.16),
        "power_pressed": ("crt-dim-power-pressed.png", POWER_BUTTON_BOX, 0.16),
        "power_sleep": ("crt-dim-power-sleep.png", POWER_BUTTON_BOX, 0.08),
    }

    for _name, (filename, box, factor) in specs.items():
        patch = frame.crop(box)
        save_png(dim_blue_overlay(patch, factor), ASSETS / filename)


def save_battery_knob() -> None:
    knob = resized_source(knob_source_path()).crop(BATTERY_KNOB_BOX)
    save_png(knob, ASSETS / "crt-battery-knob.png")


def build_screen_texture() -> None:
    width = SCREEN_BOX[2] - SCREEN_BOX[0]
    height = SCREEN_BOX[3] - SCREEN_BOX[1]
    texture = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pixels = texture.load()
    center_x = width / 2
    center_y = height / 2
    max_radius = math.hypot(center_x, center_y)

    for y in range(height):
        for x in range(width):
            vignette = min(1.0, math.hypot(x - center_x, y - center_y) / max_radius)
            scanline = 0.75 if y % 5 in (0, 1) else 1.0
            grille = 0.86 if x % 3 == 0 else 1.0
            noise = ((x * 17 + y * 31 + (x * y) % 23) % 19) / 18
            alpha = int((34 + 66 * vignette + 9 * noise) * scanline * grille)
            pixels[x, y] = (1, 16 + int(22 * noise), 32 + int(40 * noise), alpha)

    edge = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(edge)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=max(42, width // 28), fill=255)
    edge = edge.filter(ImageFilter.GaussianBlur(24))
    texture.putalpha(ImageChops.multiply(texture.getchannel("A"), edge))
    save_png(texture, ASSETS / "crt-screen-texture.png")


def build_eye_mask() -> None:
    mask = Image.new("L", (128, 104), 0)
    draw = ImageDraw.Draw(mask)
    draw.polygon(
        [
            (0, 28), (3, 28), (3, 23), (6, 23), (6, 18),
            (11, 18), (11, 14), (16, 14), (16, 10),
            (112, 10), (112, 14), (117, 14), (117, 18),
            (122, 18), (122, 23), (125, 23), (125, 28),
            (127, 28), (127, 76), (125, 76), (125, 81),
            (122, 81), (122, 86), (117, 86), (117, 90),
            (112, 90), (112, 94), (16, 94), (16, 90),
            (11, 90), (11, 86), (6, 86), (6, 81),
            (3, 81), (3, 76), (0, 76),
        ],
        fill=255,
    )
    save_png(mask, ASSETS / "crt-eye-mask.png")


def phosphor_eye(size: tuple[int, int]) -> Image.Image:
    width, height = size
    mask = Image.open(ASSETS / "crt-eye-mask.png").resize(size, Image.Resampling.NEAREST)
    eye = Image.new("RGBA", size, (0, 0, 0, 0))
    pixels = eye.load()
    mask_pixels = mask.load()
    for y in range(height):
        for x in range(width):
            if not mask_pixels[x, y]:
                continue
            vertical = y / max(1, height - 1)
            red = int(210 - 170 * vertical)
            green = int(246 - 122 * vertical)
            blue = int(255 - 35 * vertical)
            if (x % 8) < 2 or (y % 8) < 2:
                red = int(red * 0.18)
                green = int(green * 0.22)
                blue = int(blue * 0.26)
            pixels[x, y] = red, green, blue, 255
    return eye


def rotated_knob_for_preview(percent: int) -> tuple[Image.Image, tuple[int, int]]:
    knob = Image.open(ASSETS / "crt-battery-knob.png").convert("RGBA")
    angle = (percent - BATTERY_REFERENCE_PERCENT) * BATTERY_SWEEP_DEGREES / 100
    rotated = knob.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    offset = ((rotated.width - knob.width) // 2, (rotated.height - knob.height) // 2)
    return rotated, offset


def alpha_composite_many(
    base: Image.Image,
    placements: Iterable[tuple[Path, tuple[int, int, int, int]]],
) -> None:
    for path, box in placements:
        base.alpha_composite(Image.open(path).convert("RGBA"), box[:2])


def build_preview() -> None:
    preview = Image.new("RGBA", VIEWPORT, (0, 0, 0, 255))
    screen_width = SCREEN_BOX[2] - SCREEN_BOX[0]
    screen_height = SCREEN_BOX[3] - SCREEN_BOX[1]
    screen = Image.new("RGBA", (screen_width, screen_height), (2, 8, 14, 255))
    texture = Image.open(ASSETS / "crt-screen-texture.png").convert("RGBA")

    eye_width = min(500, int(screen_width * 0.29))
    eye_height = min(360, int(screen_height * 0.47))
    top = int(screen_height * 0.25)
    left_eye_x = int(screen_width * 0.17)
    right_eye_x = int(screen_width * 0.61)
    for x in (left_eye_x, right_eye_x):
        eye = phosphor_eye((eye_width, eye_height))
        glow_mask = eye.getchannel("A").filter(ImageFilter.GaussianBlur(42))
        glow = Image.new("RGBA", eye.size, (37, 148, 255, 88))
        glow.putalpha(glow_mask)
        screen.alpha_composite(glow, (x, top))
        screen.alpha_composite(eye, (x, top))
    screen.alpha_composite(texture, (0, 0))
    preview.alpha_composite(screen, SCREEN_BOX[:2])

    knob, offset = rotated_knob_for_preview(75)
    preview.alpha_composite(knob, (BATTERY_KNOB_BOX[0] - offset[0], BATTERY_KNOB_BOX[1] - offset[1]))
    preview.alpha_composite(Image.open(ASSETS / "crt-reference-overlay.png").convert("RGBA"), (0, 0))
    save_png(preview, ASSETS / "crt-preview.png")


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    build_frame_overlay()
    save_dim_overlays()
    save_battery_knob()
    build_screen_texture()
    build_eye_mask()
    build_preview()


if __name__ == "__main__":
    main()
