#!/usr/bin/env python3
"""Build the CRT frame, button-state images, and screen texture assets."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = Path("/home/jetson/.codex/attachments/ef72c4ba-4431-4f8e-9233-e0a6b704ecc8/image-1.png")
ASSETS = ROOT / "assets"
BATTERY_ASSETS = ASSETS / "battery-knob"

# All coordinates are in the 1920×1080 reference image.
SCREEN_BOX = (99, 90, 1821, 858)
POWER_BUTTON_BOX = (170, 915, 292, 1030)
EYES_BUTTON_BOX = (386, 940, 630, 1025)
STATUS_BUTTON_BOX = (1274, 940, 1545, 1025)
BATTERY_KNOB_BOX = (1632, 912, 1750, 1030)

POWER_LIGHT_BOX = (204, 940, 259, 997)
TEXT_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf")


def antialias_mask(size: tuple[int, int], draw_shape, scale: int = 4) -> Image.Image:
    big = (size[0] * scale, size[1] * scale)
    mask = Image.new("L", big, 0)
    draw = ImageDraw.Draw(mask)
    draw_shape(draw, scale)
    return mask.resize(size, Image.Resampling.LANCZOS)


def polygon_mask(size: tuple[int, int], points: list[tuple[int, int]]) -> Image.Image:
    return antialias_mask(
        size,
        lambda draw, scale: draw.polygon([(x * scale, y * scale) for x, y in points], fill=255),
    )


def rounded_rect_mask(size: tuple[int, int], box: tuple[int, int, int, int], radius: int) -> Image.Image:
    return antialias_mask(
        size,
        lambda draw, scale: draw.rounded_rectangle(
            tuple(value * scale for value in box),
            radius=radius * scale,
            fill=255,
        ),
    )


def ellipse_mask(size: tuple[int, int], box: tuple[int, int, int, int]) -> Image.Image:
    return antialias_mask(
        size,
        lambda draw, scale: draw.ellipse(tuple(value * scale for value in box), fill=255),
    )


def control_masks() -> dict[str, tuple[tuple[int, int, int, int], Image.Image]]:
    power_size = (POWER_BUTTON_BOX[2] - POWER_BUTTON_BOX[0], POWER_BUTTON_BOX[3] - POWER_BUTTON_BOX[1])
    eyes_size = (EYES_BUTTON_BOX[2] - EYES_BUTTON_BOX[0], EYES_BUTTON_BOX[3] - EYES_BUTTON_BOX[1])
    status_size = (STATUS_BUTTON_BOX[2] - STATUS_BUTTON_BOX[0], STATUS_BUTTON_BOX[3] - STATUS_BUTTON_BOX[1])
    knob_size = (BATTERY_KNOB_BOX[2] - BATTERY_KNOB_BOX[0], BATTERY_KNOB_BOX[3] - BATTERY_KNOB_BOX[1])
    return {
        "power": (
            POWER_BUTTON_BOX,
            rounded_rect_mask(power_size, (16, 14, 108, 108), 13),
        ),
        "eyes": (
            EYES_BUTTON_BOX,
            polygon_mask(eyes_size, [(4, 14), (237, 7), (243, 80), (7, 84), (0, 24)]),
        ),
        "status": (
            STATUS_BUTTON_BOX,
            polygon_mask(status_size, [(5, 13), (262, 6), (270, 80), (4, 84), (0, 24)]),
        ),
        "battery": (
            BATTERY_KNOB_BOX,
            ellipse_mask(knob_size, (9, 8, 111, 112)),
        ),
    }


def apply_alpha(image: Image.Image, alpha: Image.Image) -> Image.Image:
    result = image.convert("RGBA")
    result.putalpha(alpha)
    return result


def clip_to_mask(image: Image.Image, mask: Image.Image) -> Image.Image:
    result = image.convert("RGBA")
    alpha = result.getchannel("A")
    result.putalpha(Image.composite(alpha, Image.new("L", result.size, 0), mask))
    return result


def cutout(alpha: Image.Image, box: tuple[int, int, int, int], mask: Image.Image) -> None:
    region = alpha.crop(box)
    clear = Image.composite(Image.new("L", mask.size, 0), region, mask)
    alpha.paste(clear, box[:2])


def clear_screen(alpha: Image.Image) -> None:
    screen_mask = Image.new("L", alpha.size, 0)
    draw = ImageDraw.Draw(screen_mask)
    draw.rounded_rectangle(SCREEN_BOX, radius=64, fill=255)
    screen_mask = screen_mask.filter(ImageFilter.GaussianBlur(3.2))
    alpha.paste(Image.composite(Image.new("L", alpha.size, 0), alpha, screen_mask))


def build_frame_overlay(source: Image.Image) -> None:
    image = source.copy()
    alpha = Image.new("L", image.size, 255)
    clear_screen(alpha)
    for box, mask in control_masks().values():
        cutout(alpha, box, mask)
    image.putalpha(alpha)
    image.save(ASSETS / "crt-reference-overlay.png", optimize=True)


def dim_button(image: Image.Image, brightness: float = 0.58, saturation: float = 0.6) -> Image.Image:
    rgb = image.convert("RGB")
    rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
    rgb = ImageEnhance.Color(rgb).enhance(saturation)
    result = rgb.convert("RGBA")
    result.putalpha(image.getchannel("A"))
    return result


def pressed_button_image(image: Image.Image, mask: Image.Image) -> Image.Image:
    """Bake a depressed physical state into a control sprite without moving it."""
    result = dim_button(image, 0.52, 0.56)
    width, height = result.size
    shade = Image.new("RGBA", result.size, (0, 0, 0, 0))
    shade_pixels = shade.load()
    for y in range(height):
        vertical = 1 - y / max(1, height - 1)
        for x in range(width):
            edge = max(0, 1 - min(x, width - 1 - x, y, height - 1 - y) / max(1, min(width, height) * 0.24))
            alpha = int(18 + 50 * vertical + 58 * edge)
            shade_pixels[x, y] = (0, 3, 6, alpha)
    shade = shade.filter(ImageFilter.GaussianBlur(0.7))
    result.alpha_composite(clip_to_mask(shade, mask))

    return result


def label_font(size: int) -> ImageFont.ImageFont:
    if TEXT_FONT.exists():
        return ImageFont.truetype(str(TEXT_FONT), size)
    return ImageFont.load_default()


def cyan_label_mask(button: Image.Image, panel: tuple[int, int, int, int]) -> Image.Image:
    mask = Image.new("L", button.size, 0)
    pixels = button.load()
    mask_pixels = mask.load()
    x1 = max(0, panel[0] - 24)
    y1 = max(0, panel[1] - 16)
    x2 = min(button.width, panel[2] + 24)
    y2 = min(button.height, panel[3] + 16)
    for y in range(y1, y2):
        for x in range(x1, x2):
            red, green, blue, alpha = pixels[x, y]
            if alpha and blue > 34 and green > 28 and blue > red + 10 and green > red + 4:
                signal = min(255, int((blue - red) * 3.2 + (green - red) * 1.8))
                mask_pixels[x, y] = signal
    return mask


def erase_source_label(button: Image.Image, panel: tuple[int, int, int, int]) -> Image.Image:
    """Erase only cyan source glyphs/glow, leaving the physical cap shape intact."""
    result = button.copy()
    mask = cyan_label_mask(button, panel)
    kill = mask.filter(ImageFilter.MaxFilter(21)).filter(ImageFilter.GaussianBlur(3.8))
    fill = Image.new("RGBA", result.size, (0, 5, 9, 0))
    fill.putalpha(kill.point(lambda value: min(248, int(value * 1.34))))
    result.alpha_composite(fill)
    return result


def draw_baked_button_label(
    button: Image.Image,
    text: str,
    panel: tuple[int, int, int, int],
    font_size: int,
    *,
    glow: bool,
    y_shift: int = 7,
) -> Image.Image:
    """Bake lowered CRT text into a button PNG; CSS never draws this visible label."""
    result = erase_source_label(button, panel)
    font = label_font(font_size)
    text_layer = Image.new("RGBA", result.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(text_layer)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = panel[0] + (panel[2] - panel[0] - text_width) / 2 - bbox[0]
    y = panel[1] + (panel[3] - panel[1] - text_height) / 2 - bbox[1] + y_shift

    if glow:
        glow_layer = Image.new("RGBA", result.size, (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow_layer)
        glow_draw.text((x, y), text, font=font, fill=(82, 199, 255, 220))
        result.alpha_composite(glow_layer.filter(ImageFilter.GaussianBlur(5.0)))
        result.alpha_composite(glow_layer.filter(ImageFilter.GaussianBlur(1.4)))
        body = (137, 225, 255, 255)
        highlight = (235, 250, 255, 235)
        shadow = (0, 14, 26, 238)
    else:
        body = (47, 117, 151, 210)
        highlight = (112, 182, 218, 112)
        shadow = (0, 8, 15, 238)

    draw.text((x + 2, y + 3), text, font=font, fill=shadow)
    draw.text((x, y + 1), text, font=font, fill=(18, 82, 124, 185 if glow else 105))
    draw.text((x, y), text, font=font, fill=body)
    draw.text((x - 1, y - 1), text, font=font, fill=highlight)
    result.alpha_composite(text_layer)
    return result


def power_sleep_image(power: Image.Image) -> Image.Image:
    """Turn the power lamp off without painting a new rectangular plate."""
    result = power.copy()
    local = (
        POWER_LIGHT_BOX[0] - POWER_BUTTON_BOX[0],
        POWER_LIGHT_BOX[1] - POWER_BUTTON_BOX[1],
        POWER_LIGHT_BOX[2] - POWER_BUTTON_BOX[0],
        POWER_LIGHT_BOX[3] - POWER_BUTTON_BOX[1],
    )

    lamp_signal = cyan_label_mask(power, local)
    muted_lamp = lamp_signal.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(2.2))
    blocker = Image.new("RGBA", result.size, (0, 5, 9, 0))
    blocker.putalpha(muted_lamp.point(lambda value: min(235, int(value * 1.18))))
    result.alpha_composite(blocker)

    lens = Image.new("RGBA", result.size, (0, 0, 0, 0))
    lens_draw = ImageDraw.Draw(lens)
    lens_draw.rounded_rectangle((local[0] + 18, local[1] + 17, local[2] - 18, local[3] - 18), radius=3, fill=(8, 18, 24, 118))
    result.alpha_composite(lens)
    return result


def save_button_states(source: Image.Image) -> None:
    masks = control_masks()

    power_box, power_mask = masks["power"]
    power = apply_alpha(source.crop(power_box), power_mask)
    power.save(ASSETS / "crt-button-power-awake.png", optimize=True)
    power_sleep_image(power).save(ASSETS / "crt-button-power-sleep.png", optimize=True)
    pressed_button_image(power, power_mask).save(ASSETS / "crt-button-power-pressed.png", optimize=True)

    eyes_box, eyes_mask = masks["eyes"]
    eyes = apply_alpha(source.crop(eyes_box), eyes_mask)
    eyes_panel = (36, 18, 216, 73)
    eyes_clean = erase_source_label(eyes, eyes_panel)
    clip_to_mask(draw_baked_button_label(eyes_clean, "[o_o]", eyes_panel, 31, glow=True, y_shift=10), eyes_mask).save(ASSETS / "crt-button-eyes-unpressed.png", optimize=True)
    clip_to_mask(draw_baked_button_label(pressed_button_image(eyes_clean, eyes_mask), "[o_o]", eyes_panel, 31, glow=False, y_shift=10), eyes_mask).save(ASSETS / "crt-button-eyes-pressed.png", optimize=True)

    status_box, status_mask = masks["status"]
    status = apply_alpha(source.crop(status_box), status_mask)
    status_panel = (47, 18, 231, 73)
    status_clean = erase_source_label(status, status_panel)
    clip_to_mask(draw_baked_button_label(status_clean, "[|=|]", status_panel, 31, glow=True, y_shift=10), status_mask).save(ASSETS / "crt-button-status-unpressed.png", optimize=True)
    clip_to_mask(draw_baked_button_label(pressed_button_image(status_clean, status_mask), "[|=|]", status_panel, 31, glow=False, y_shift=10), status_mask).save(ASSETS / "crt-button-status-pressed.png", optimize=True)


def arc_points(
    center: tuple[float, float],
    radii: tuple[float, float],
    start: float,
    end: float,
    scale: int,
) -> list[tuple[float, float]]:
    span = max(1, abs(end - start))
    steps = max(2, int(span / 3))
    return [
        (
            (center[0] + math.cos(math.radians(start + (end - start) * i / steps)) * radii[0]) * scale,
            (center[1] + math.sin(math.radians(start + (end - start) * i / steps)) * radii[1]) * scale,
        )
        for i in range(steps + 1)
    ]


def draw_segmented_arc(
    layer: Image.Image,
    center: tuple[float, float],
    radii: tuple[float, float],
    start: float,
    end: float,
    *,
    scale: int,
    width: int,
    color: tuple[int, int, int],
    alpha_front: int,
    alpha_back: int,
    front: bool | None,
    step: int = 3,
) -> None:
    draw = ImageDraw.Draw(layer)
    angle = start
    while angle < end:
        next_angle = min(end, angle + step)
        mid = math.radians((angle + next_angle) / 2)
        is_front = math.sin(mid) >= 0.16
        if front is None or front == is_front:
            depth = max(0, min(1, (math.sin(mid) + 1) / 2))
            alpha = int(alpha_back + (alpha_front - alpha_back) * depth)
            points = arc_points(center, radii, angle, next_angle, scale)
            draw.line(points, fill=(*color, alpha), width=width * scale, joint="curve")
        angle = next_angle


def build_knob_occluder(base: Image.Image) -> Image.Image:
    size = base.size
    occluder = Image.new("RGBA", size, (0, 0, 0, 0))
    mask = ellipse_mask(size, (32, 27, 108, 105)).filter(ImageFilter.GaussianBlur(1.0))
    occluder.alpha_composite(base)
    occluder.putalpha(Image.composite(base.getchannel("A"), Image.new("L", size, 0), mask))
    return occluder


def build_battery_knob_frames(source: Image.Image) -> None:
    BATTERY_ASSETS.mkdir(exist_ok=True)
    knob_box, knob_mask = control_masks()["battery"]
    base = apply_alpha(source.crop(knob_box), knob_mask)
    size = base.size
    center = (65.0, 62.0)
    radii = (43.0, 39.0)
    scale = 4
    occluder = build_knob_occluder(base)
    for percent in range(101):
        frame = base.copy()
        high_size = (size[0] * scale, size[1] * scale)
        rail_back = Image.new("RGBA", high_size, (0, 0, 0, 0))
        draw_segmented_arc(
            rail_back,
            center,
            radii,
            -158,
            202,
            scale=scale,
            width=12,
            color=(0, 6, 9),
            alpha_front=115,
            alpha_back=92,
            front=None,
        )
        draw_segmented_arc(
            rail_back,
            center,
            radii,
            -158,
            202,
            scale=scale,
            width=6,
            color=(18, 55, 70),
            alpha_front=92,
            alpha_back=34,
            front=False,
        )
        rail_back = rail_back.resize(size, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(0.25))
        frame.alpha_composite(clip_to_mask(rail_back, knob_mask))

        rail_front = Image.new("RGBA", high_size, (0, 0, 0, 0))
        draw_segmented_arc(
            rail_front,
            center,
            radii,
            -158,
            202,
            scale=scale,
            width=10,
            color=(1, 15, 20),
            alpha_front=192,
            alpha_back=0,
            front=True,
        )
        draw_segmented_arc(
            rail_front,
            center,
            (radii[0] - 1.5, radii[1] - 1.5),
            -158,
            202,
            scale=scale,
            width=2,
            color=(67, 139, 164),
            alpha_front=78,
            alpha_back=0,
            front=True,
        )
        rail_front = rail_front.resize(size, Image.Resampling.LANCZOS)
        frame.alpha_composite(clip_to_mask(rail_front, knob_mask))

        start = -158
        end = start + 360 * percent / 100
        fill_color = (86, 207, 255) if percent > 20 else (255, 116, 74)
        bright_color = (204, 246, 255) if percent > 20 else (255, 214, 156)
        back = Image.new("RGBA", high_size, (0, 0, 0, 0))
        if percent:
            draw_segmented_arc(
                back,
                center,
                radii,
                start,
                end,
                scale=scale,
                width=11,
                color=(0, 29, 43) if percent > 20 else (75, 18, 8),
                alpha_front=52,
                alpha_back=42,
                front=False,
            )
            draw_segmented_arc(
                back,
                center,
                radii,
                start,
                end,
                scale=scale,
                width=6,
                color=fill_color,
                alpha_front=82,
                alpha_back=45,
                front=False,
            )
        back = back.resize(size, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(0.55))
        frame.alpha_composite(clip_to_mask(back, knob_mask))
        frame.alpha_composite(occluder)

        front = Image.new("RGBA", high_size, (0, 0, 0, 0))
        if percent:
            draw_segmented_arc(
                front,
                center,
                radii,
                start,
                end,
                scale=scale,
                width=12,
                color=(1, 24, 34) if percent > 20 else (56, 10, 3),
                alpha_front=190,
                alpha_back=0,
                front=True,
            )
            draw_segmented_arc(
                front,
                center,
                radii,
                start,
                end,
                scale=scale,
                width=7,
                color=fill_color,
                alpha_front=245,
                alpha_back=0,
                front=True,
            )
            draw_segmented_arc(
                front,
                center,
                (radii[0] - 1.8, radii[1] - 1.8),
                start,
                end,
                scale=scale,
                width=2,
                color=bright_color,
                alpha_front=235,
                alpha_back=0,
                front=True,
            )
        front = front.resize(size, Image.Resampling.LANCZOS)
        glow = front.filter(ImageFilter.GaussianBlur(2.0))
        frame.alpha_composite(clip_to_mask(glow, knob_mask))
        frame.alpha_composite(clip_to_mask(front, knob_mask))
        frame.save(BATTERY_ASSETS / f"battery-{percent:03d}.png", optimize=True)


def build_screen_texture(source: Image.Image) -> None:
    region = source.crop(SCREEN_BOX).convert("RGBA")
    width, height = region.size
    pixels = region.load()

    eye_mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(eye_mask)
    draw.rounded_rectangle((210, 205, 760, 560), radius=105, fill=255)
    draw.rounded_rectangle((970, 205, 1515, 560), radius=105, fill=255)
    eye_mask = eye_mask.filter(ImageFilter.GaussianBlur(28))

    for y in range(height):
        for x in range(width):
            red, green, blue, _alpha = pixels[x, y]
            pixels[x, y] = (
                min(24, int(red * 0.55)),
                min(48, int(green * 0.58)),
                min(78, int(blue * 0.68 + 9)),
                78,
            )

    aperture = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(aperture)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=60, fill=255)
    aperture = aperture.filter(ImageFilter.GaussianBlur(1.5))

    edge = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(edge)
    draw.rounded_rectangle((5, 5, width - 6, height - 6), radius=58, fill=210)
    edge = edge.filter(ImageFilter.GaussianBlur(34))

    alpha = region.getchannel("A")
    combined = Image.new("L", (width, height), 0)
    for y in range(height):
        for x in range(width):
            value = alpha.getpixel((x, y)) * aperture.getpixel((x, y)) / 255
            value = int(min(118, value + edge.getpixel((x, y)) * 0.22))
            eye_zone = eye_mask.getpixel((x, y)) / 255
            if eye_zone > 0:
                value = int(value * max(0, 1 - eye_zone * 1.12))
            combined.putpixel((x, y), max(0, value))

    region.putalpha(combined)
    region.save(ASSETS / "crt-screen-texture.png", optimize=True)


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
    mask.save(ASSETS / "crt-eye-mask.png", optimize=True)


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
            horizontal = x / max(1, width - 1)
            red = int(210 - 170 * vertical)
            green = int(246 - 122 * vertical)
            blue = int(255 - 35 * vertical)
            if (x % 8) < 2 or (y % 8) < 2:
                red = int(red * 0.18)
                green = int(green * 0.22)
                blue = int(blue * 0.26)
            elif (x // 16 + y // 16) % 5 == 0:
                red = min(255, int(red * 1.08))
                green = min(255, int(green * 1.06))
            shade = 0.86 + 0.18 * (1 - abs(horizontal - 0.5) * 2)
            pixels[x, y] = (int(red * shade), int(green * shade), int(blue * shade), 255)
    return eye


def build_preview() -> None:
    width, height = 1920, 1080
    preview = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    screen_width = SCREEN_BOX[2] - SCREEN_BOX[0]
    screen_height = SCREEN_BOX[3] - SCREEN_BOX[1]
    screen = Image.new("RGBA", (screen_width, screen_height), (2, 8, 14, 255))
    texture = Image.open(ASSETS / "crt-screen-texture.png").convert("RGBA")
    left_eye = phosphor_eye((500, 360))
    right_eye = phosphor_eye((500, 360))
    glow_pad = 90
    glow_size = (left_eye.width + glow_pad * 2, left_eye.height + glow_pad * 2)
    glow_mask = Image.new("L", glow_size, 0)
    raw_mask = Image.open(ASSETS / "crt-eye-mask.png").resize(left_eye.size, Image.Resampling.NEAREST)
    glow_mask.paste(raw_mask, (glow_pad, glow_pad))
    glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(38))
    glow = Image.new("RGBA", glow_size, (37, 148, 255, 88))
    glow.putalpha(glow_mask)

    for x, y, eye in [(280, 210, left_eye), (1040, 210, right_eye)]:
        screen.alpha_composite(glow, (x - glow_pad, y - glow_pad))
        screen.alpha_composite(eye, (x, y))
    screen.alpha_composite(texture, (0, 0))
    preview.alpha_composite(screen, SCREEN_BOX[:2])

    for asset, box in [
        ("crt-button-power-awake.png", POWER_BUTTON_BOX),
        ("crt-button-eyes-unpressed.png", EYES_BUTTON_BOX),
        ("crt-button-status-unpressed.png", STATUS_BUTTON_BOX),
        ("battery-knob/battery-075.png", BATTERY_KNOB_BOX),
    ]:
        preview.alpha_composite(Image.open(ASSETS / asset).convert("RGBA"), box[:2])

    preview.alpha_composite(Image.open(ASSETS / "crt-reference-overlay.png").convert("RGBA"), (0, 0))
    preview.save(ASSETS / "crt-preview.png", optimize=True)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    source = Image.open(REFERENCE).convert("RGBA")
    build_frame_overlay(source)
    save_button_states(source)
    build_battery_knob_frames(source)
    build_screen_texture(source)
    build_eye_mask()
    build_preview()


if __name__ == "__main__":
    main()
