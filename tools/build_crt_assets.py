#!/usr/bin/env python3
"""Build the CRT frame, button-state images, and screen texture assets."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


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
            rounded_rect_mask(power_size, (16, 14, 108, 108), 14),
        ),
        "eyes": (
            EYES_BUTTON_BOX,
            rounded_rect_mask(eyes_size, (3, 7, 241, 83), 15),
        ),
        "status": (
            STATUS_BUTTON_BOX,
            rounded_rect_mask(status_size, (3, 7, 268, 83), 15),
        ),
        "battery": (
            BATTERY_KNOB_BOX,
            ellipse_mask(knob_size, (3, 3, 115, 115)),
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


def ui_font(size: int) -> ImageFont.ImageFont:
    if TEXT_FONT.exists():
        return ImageFont.truetype(str(TEXT_FONT), size)
    return ImageFont.load_default()


def blend_pixel(existing: tuple[int, int, int, int], color: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    src_alpha = color[3] / 255
    dst_alpha = existing[3] / 255
    out_alpha = src_alpha + dst_alpha * (1 - src_alpha)
    if out_alpha <= 0:
        return 0, 0, 0, 0
    channels = [
        int((color[index] * src_alpha + existing[index] * dst_alpha * (1 - src_alpha)) / out_alpha)
        for index in range(3)
    ]
    return channels[0], channels[1], channels[2], int(out_alpha * 255)


def textured_fill(size: tuple[int, int], mask: Image.Image, *, pressed: bool = False) -> Image.Image:
    """Create one continuous dark plastic face; no centered label plate."""
    width, height = size
    pixels = Image.new("RGBA", size, (0, 0, 0, 0))
    mask_pixels = mask.load()
    out = pixels.load()
    for y in range(height):
        vertical = y / max(1, height - 1)
        for x in range(width):
            alpha = mask_pixels[x, y]
            if not alpha:
                continue
            horizontal = x / max(1, width - 1)
            edge = max(0.0, 1.0 - min(x, width - 1 - x, y, height - 1 - y) / max(1, min(width, height) * 0.24))
            center = 1.0 - min(1.0, abs(horizontal - 0.5) * 1.8)
            noise = ((x * 37 + y * 61 + (x * y) % 29) % 23) - 11
            base = 19 + int(11 * (1 - vertical)) + int(6 * center) + int(noise * 0.28)
            red = max(4, base - 5 - int(edge * 10))
            green = max(6, base - 2 - int(edge * 9))
            blue = max(8, base + 2 - int(edge * 8))
            if pressed:
                red = int(red * 0.58)
                green = int(green * 0.58)
                blue = int(blue * 0.62)
            out[x, y] = red, green, blue, alpha
    return pixels


DOT_MATRIX = {
    "[": [
        "111",
        "100",
        "100",
        "100",
        "100",
        "100",
        "111",
    ],
    "]": [
        "111",
        "001",
        "001",
        "001",
        "001",
        "001",
        "111",
    ],
    "o": [
        "01110",
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "01110",
    ],
    "_": [
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
        "11111",
    ],
    "|": [
        "1",
        "1",
        "1",
        "1",
        "1",
        "1",
        "1",
    ],
    "=": [
        "00000",
        "00000",
        "11111",
        "00000",
        "11111",
        "00000",
        "00000",
    ],
}


def dot_matrix_size(text: str) -> tuple[int, int]:
    columns = sum(len(DOT_MATRIX[character][0]) for character in text) + max(0, len(text) - 1)
    return columns, 7


def draw_dot_matrix_label(
    image: Image.Image,
    text: str,
    panel: tuple[int, int, int, int],
    *,
    active: bool,
) -> None:
    columns, rows = dot_matrix_size(text)
    panel_width = panel[2] - panel[0]
    panel_height = panel[3] - panel[1]
    step = max(3, min(5, int(min(panel_width / columns, panel_height / rows))))
    dot = max(2, int(step * 0.58))
    label_width = columns * step - (step - dot)
    label_height = rows * step - (step - dot)
    x = panel[0] + (panel_width - label_width) / 2
    y = panel[1] + (panel_height - label_height) / 2

    mask = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(mask)
    cursor = x
    for character in text:
        glyph = DOT_MATRIX[character]
        for row, bits in enumerate(glyph):
            for column, bit in enumerate(bits):
                if bit != "1":
                    continue
                left = round(cursor + column * step)
                top = round(y + row * step)
                draw.rounded_rectangle(
                    (left, top, left + dot, top + dot),
                    radius=max(1, dot // 3),
                    fill=255,
                )
        cursor += (len(glyph[0]) + 1) * step

    if active:
        wide_glow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        wide_glow.putalpha(mask.filter(ImageFilter.GaussianBlur(5.2)).point(lambda value: min(92, int(value * 0.46))))
        glow_color = Image.new("RGBA", image.size, (12, 127, 255, 0))
        glow_color.putalpha(wide_glow.getchannel("A"))
        image.alpha_composite(glow_color)

        tight_glow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        tight_glow.putalpha(mask.filter(ImageFilter.GaussianBlur(1.6)).point(lambda value: min(190, int(value * 0.86))))
        tight_color = Image.new("RGBA", image.size, (49, 183, 255, 0))
        tight_color.putalpha(tight_glow.getchannel("A"))
        image.alpha_composite(tight_color)

        color = (128, 230, 255, 255)
        highlight = (232, 252, 255, 118)
    else:
        color = (45, 110, 145, 172)
        highlight = (88, 158, 196, 72)

    body = Image.new("RGBA", image.size, (0, 0, 0, 0))
    body_pixels = body.load()
    mask_pixels = mask.load()
    for py in range(image.height):
        for px in range(image.width):
            alpha = mask_pixels[px, py]
            if not alpha:
                continue
            body_pixels[px, py] = (*color[:3], int(alpha * color[3] / 255))
    image.alpha_composite(body)

    shine = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shine_pixels = shine.load()
    for py in range(image.height):
        for px in range(image.width):
            alpha = mask_pixels[px, py]
            if not alpha:
                continue
            if ((px + py) % 5) == 0:
                shine_pixels[px, py] = (*highlight[:3], int(alpha * highlight[3] / 255))
    image.alpha_composite(shine)


def build_button_cap_base(
    size: tuple[int, int],
    mask: Image.Image,
    *,
    pressed: bool = False,
) -> tuple[Image.Image, Image.Image]:
    """Build a continuous beveled plastic button cap and return it with its alpha."""
    width, height = size
    outer = rounded_rect_mask(size, (3, 4, width - 4, height - 5), max(9, height // 6))
    outer = Image.composite(outer, Image.new("L", size, 0), mask)
    button = textured_fill(size, outer, pressed=pressed)

    body_draw = ImageDraw.Draw(button, "RGBA")
    body_draw.rounded_rectangle(
        (7, 8, width - 8, height - 7),
        radius=max(8, height // 7),
        outline=(0, 0, 0, 172),
        width=3,
    )
    body_draw.rounded_rectangle(
        (13, 14, width - 14, height - 16),
        radius=max(7, height // 8),
        outline=(32, 43, 45, 135 if not pressed else 76),
        width=2,
    )

    top_highlight = Image.new("RGBA", size, (0, 0, 0, 0))
    highlight_draw = ImageDraw.Draw(top_highlight, "RGBA")
    highlight_draw.rounded_rectangle(
        (18, 13, width - 18, height - 19),
        radius=max(6, height // 9),
        outline=(164, 179, 174, 68 if not pressed else 24),
        width=2,
    )
    top_highlight.putalpha(Image.composite(top_highlight.getchannel("A"), Image.new("L", size, 0), outer))
    button.alpha_composite(top_highlight)

    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow, "RGBA")
    shadow_draw.rounded_rectangle(
        (8, height - 25, width - 8, height - 4),
        radius=max(7, height // 9),
        fill=(0, 0, 0, 92 if not pressed else 130),
    )
    shadow.putalpha(Image.composite(shadow.getchannel("A").filter(ImageFilter.GaussianBlur(2.0)), Image.new("L", size, 0), outer))
    button.alpha_composite(shadow)
    return button, outer


def shade_pressed_cap(button: Image.Image, outer: Image.Image) -> None:
    shade = Image.new("RGBA", button.size, (0, 3, 6, 72))
    shade.putalpha(Image.composite(shade.getchannel("A"), Image.new("L", button.size, 0), outer))
    button.alpha_composite(shade)


def build_ascii_button_sprite(
    size: tuple[int, int],
    mask: Image.Image,
    text: str,
    *,
    pressed: bool = False,
) -> Image.Image:
    """Build a complete physical button cap with text projected onto its face."""
    width, height = size
    button, outer = build_button_cap_base(size, mask, pressed=pressed)

    panel = (34, 21, width - 34, height - 24)
    draw_dot_matrix_label(button, text, panel, active=not pressed)
    if pressed:
        shade_pressed_cap(button, outer)
    return clip_to_mask(button, mask)


def draw_power_indicator(image: Image.Image, center: tuple[int, int], *, active: bool) -> None:
    indicator = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(indicator)
    cx, cy = center
    draw.rounded_rectangle((cx - 11, cy - 8, cx + 11, cy + 11), radius=4, fill=255)
    draw.rounded_rectangle((cx - 4, cy - 15, cx + 4, cy + 1), radius=2, fill=255)
    if active:
        glow = Image.new("RGBA", image.size, (42, 174, 255, 0))
        glow.putalpha(indicator.filter(ImageFilter.GaussianBlur(5.5)).point(lambda value: min(140, int(value * 0.56))))
        image.alpha_composite(glow)
        body = Image.new("RGBA", image.size, (123, 222, 255, 0))
        body.putalpha(indicator.point(lambda value: int(value * 0.92)))
        image.alpha_composite(body)
        shine = Image.new("RGBA", image.size, (232, 252, 255, 0))
        shine.putalpha(indicator.filter(ImageFilter.GaussianBlur(0.35)).point(lambda value: min(115, int(value * 0.45))))
        image.alpha_composite(shine)
    else:
        body = Image.new("RGBA", image.size, (18, 53, 69, 0))
        body.putalpha(indicator.point(lambda value: int(value * 0.38)))
        image.alpha_composite(body)


def build_power_button_sprite(
    size: tuple[int, int],
    mask: Image.Image,
    *,
    active: bool,
    pressed: bool = False,
) -> Image.Image:
    """Build the square power cap; only the center indicator changes for sleep."""
    button, outer = build_button_cap_base(size, mask, pressed=pressed)
    draw_power_indicator(button, (size[0] // 2, size[1] // 2 + 4), active=active and not pressed)
    if pressed:
        shade_pressed_cap(button, outer)
    return clip_to_mask(button, mask)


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


def save_button_states(source: Image.Image) -> None:
    masks = control_masks()

    power_box, power_mask = masks["power"]
    power_size = (power_box[2] - power_box[0], power_box[3] - power_box[1])
    build_power_button_sprite(power_size, power_mask, active=True).save(ASSETS / "crt-button-power-awake.png", optimize=True)
    build_power_button_sprite(power_size, power_mask, active=False).save(ASSETS / "crt-button-power-sleep.png", optimize=True)
    build_power_button_sprite(power_size, power_mask, active=False, pressed=True).save(ASSETS / "crt-button-power-pressed.png", optimize=True)

    eyes_box, eyes_mask = masks["eyes"]
    eyes_size = (eyes_box[2] - eyes_box[0], eyes_box[3] - eyes_box[1])
    build_ascii_button_sprite(eyes_size, eyes_mask, "[o_o]").save(ASSETS / "crt-button-eyes-unpressed.png", optimize=True)
    build_ascii_button_sprite(eyes_size, eyes_mask, "[o_o]", pressed=True).save(ASSETS / "crt-button-eyes-pressed.png", optimize=True)

    status_box, status_mask = masks["status"]
    status_size = (status_box[2] - status_box[0], status_box[3] - status_box[1])
    build_ascii_button_sprite(status_size, status_mask, "[|=|]").save(ASSETS / "crt-button-status-unpressed.png", optimize=True)
    build_ascii_button_sprite(status_size, status_mask, "[|=|]", pressed=True).save(ASSETS / "crt-button-status-pressed.png", optimize=True)


def battery_angle(percent: int) -> float:
    """Map 0..100 to a physical dial sweep: lower-left -> top -> lower-right."""
    return math.radians(135 + 270 * max(0, min(100, percent)) / 100)


def scaled_point(point: tuple[float, float], scale: int) -> tuple[int, int]:
    return round(point[0] * scale), round(point[1] * scale)


def dial_point(center: tuple[float, float], radius: float, angle: float) -> tuple[float, float]:
    return center[0] + math.cos(angle) * radius, center[1] + math.sin(angle) * radius


def draw_scaled_text_center(
    draw: ImageDraw.ImageDraw,
    text: str,
    center: tuple[float, float],
    *,
    scale: int,
    size: int,
    fill: tuple[int, int, int, int],
) -> None:
    font = ui_font(size * scale)
    bbox = draw.textbbox((0, 0), text, font=font)
    x = center[0] * scale - (bbox[2] - bbox[0]) / 2 - bbox[0]
    y = center[1] * scale - (bbox[3] - bbox[1]) / 2 - bbox[1]
    draw.text((x, y), text, font=font, fill=fill)


def build_battery_dial_frame(size: tuple[int, int], mask: Image.Image, percent: int) -> Image.Image:
    scale = 4
    width, height = size
    high_size = (width * scale, height * scale)
    center = (width / 2, height / 2)
    frame = Image.new("RGBA", high_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(frame, "RGBA")
    s = scale

    draw.ellipse((3 * s, 3 * s, (width - 3) * s, (height - 3) * s), fill=(4, 7, 8, 185), outline=(25, 36, 37, 180), width=2 * s)
    draw.ellipse((13 * s, 13 * s, (width - 13) * s, (height - 13) * s), fill=(2, 4, 5, 112), outline=(6, 12, 14, 210), width=3 * s)

    for tick in range(0, 101, 5):
        angle = battery_angle(tick)
        major = tick % 25 == 0
        medium = tick % 10 == 0
        outer = 52.5
        inner = 43.5 if major else 46.0 if medium else 48.0
        start = scaled_point(dial_point(center, inner, angle), scale)
        end = scaled_point(dial_point(center, outer, angle), scale)
        tick_color = (92, 169, 193, 190) if major else (38, 73, 86, 154) if medium else (24, 46, 55, 112)
        draw.line((start, end), fill=tick_color, width=(2 if major else 1) * s)

    label_color = (77, 171, 204, 188)
    draw_scaled_text_center(draw, "0", (24, 91), scale=scale, size=7, fill=label_color)
    draw_scaled_text_center(draw, "50", (center[0], 15), scale=scale, size=7, fill=label_color)
    draw_scaled_text_center(draw, "100", (94, 91), scale=scale, size=6, fill=label_color)

    knob_box = (31 * s, 30 * s, 88 * s, 88 * s)
    draw.ellipse((knob_box[0] + 3 * s, knob_box[1] + 5 * s, knob_box[2] + 3 * s, knob_box[3] + 5 * s), fill=(0, 0, 0, 150))
    draw.ellipse(knob_box, fill=(12, 13, 13, 255), outline=(42, 47, 45, 210), width=2 * s)
    draw.ellipse((37 * s, 36 * s, 82 * s, 82 * s), fill=(20, 21, 21, 245), outline=(5, 7, 8, 210), width=2 * s)

    for groove in range(0, 360, 15):
        angle = math.radians(groove)
        start = scaled_point(dial_point(center, 10, angle), scale)
        end = scaled_point(dial_point(center, 23, angle), scale)
        alpha = 38 if groove % 30 else 62
        draw.line((start, end), fill=(76, 78, 73, alpha), width=s)

    pointer_angle = battery_angle(percent)
    pointer_back = scaled_point(dial_point(center, 7, pointer_angle + math.pi), scale)
    pointer_tip = scaled_point(dial_point(center, 25, pointer_angle), scale)
    glow = Image.new("RGBA", high_size, (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow, "RGBA")
    glow_draw.line((pointer_back, pointer_tip), fill=(36, 178, 255, 155), width=7 * s)
    glow = glow.filter(ImageFilter.GaussianBlur(1.7 * s))
    frame.alpha_composite(glow)
    draw.line((pointer_back, pointer_tip), fill=(73, 205, 255, 255), width=3 * s)
    draw.line((pointer_back, pointer_tip), fill=(217, 249, 255, 175), width=s)
    draw.ellipse((54 * s, 54 * s, 64 * s, 64 * s), fill=(7, 10, 11, 245), outline=(75, 83, 79, 170), width=s)

    frame = frame.resize(size, Image.Resampling.LANCZOS)
    return clip_to_mask(frame, mask)


def build_battery_knob_frames(source: Image.Image) -> None:
    BATTERY_ASSETS.mkdir(exist_ok=True)
    knob_box, knob_mask = control_masks()["battery"]
    size = (knob_box[2] - knob_box[0], knob_box[3] - knob_box[1])
    for percent in range(101):
        frame = build_battery_dial_frame(size, knob_mask, percent)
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
