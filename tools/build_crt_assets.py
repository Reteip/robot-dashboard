#!/usr/bin/env python3
"""Build CRT overlay assets from the reference cabinet image."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = Path("/home/jetson/.codex/attachments/e7efdb80-3f8b-4953-8fa5-1b7301e12108/image-1.png")
ASSETS = ROOT / "assets"
SCREEN_BOX = (86, 78, 1586, 748)


def build_cabinet_overlay(source: Image.Image) -> None:
    image = source.copy()
    width, height = image.size
    alpha = Image.new("L", (width, height), 255)
    cutout = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(cutout)
    draw.rounded_rectangle(SCREEN_BOX, radius=58, fill=255)
    cutout = cutout.filter(ImageFilter.GaussianBlur(4))
    alpha = Image.composite(Image.new("L", (width, height), 0), alpha, cutout)
    image.putalpha(alpha)
    image.save(ASSETS / "crt-reference-overlay.png", optimize=True)


def build_screen_texture(source: Image.Image) -> None:
    region = source.crop(SCREEN_BOX).convert("RGBA")
    width, height = region.size
    pixels = region.load()

    eye_mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(eye_mask)
    draw.rounded_rectangle((170, 116, 660, 562), radius=118, fill=255)
    draw.rounded_rectangle((760, 116, 1250, 562), radius=118, fill=255)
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
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=52, fill=255)
    aperture = aperture.filter(ImageFilter.GaussianBlur(1.5))

    edge = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(edge)
    draw.rounded_rectangle((5, 5, width - 6, height - 6), radius=50, fill=210)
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
    width, height = 1672, 941
    preview = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    screen = Image.new("RGBA", (1500, 670), (2, 8, 14, 255))
    texture = Image.open(ASSETS / "crt-screen-texture.png").convert("RGBA")
    left_eye = phosphor_eye((440, 360))
    right_eye = phosphor_eye((440, 360))
    glow_pad = 80
    glow_size = (left_eye.width + glow_pad * 2, left_eye.height + glow_pad * 2)
    glow_mask = Image.new("L", glow_size, 0)
    raw_mask = Image.open(ASSETS / "crt-eye-mask.png").resize(left_eye.size, Image.Resampling.NEAREST)
    glow_mask.paste(raw_mask, (glow_pad, glow_pad))
    glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(34))
    glow = Image.new("RGBA", glow_size, (37, 148, 255, 95))
    glow.putalpha(glow_mask)

    for x, y in [(285, 205), (875, 205)]:
        screen.alpha_composite(glow, (x - SCREEN_BOX[0] - glow_pad, y - SCREEN_BOX[1] - glow_pad))
    screen.alpha_composite(left_eye, (285 - SCREEN_BOX[0], 205 - SCREEN_BOX[1]))
    screen.alpha_composite(right_eye, (875 - SCREEN_BOX[0], 205 - SCREEN_BOX[1]))
    screen.alpha_composite(texture, (0, 0))
    preview.alpha_composite(screen, SCREEN_BOX[:2])
    overlay = Image.open(ASSETS / "crt-reference-overlay.png").convert("RGBA")
    preview.alpha_composite(overlay, (0, 0))
    preview.save(ASSETS / "crt-preview.png", optimize=True)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    source = Image.open(REFERENCE).convert("RGBA")
    build_cabinet_overlay(source)
    build_screen_texture(source)
    build_eye_mask()
    build_preview()


if __name__ == "__main__":
    main()
