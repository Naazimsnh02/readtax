"""Draws docs/pages.png from results/picture-1.json: every tile is one page of a fork's memory.

Needs NumPy and Pillow, and a folder of fonts with segoeui.ttf and seguisb.ttf (FONTS, Windows' by default).
"""
import json
import os
import pathlib

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = pathlib.Path(__file__).parents[1]
FONTS = pathlib.Path(os.environ.get("FONTS", "C:/Windows/Fonts"))
NIGHT, INK, SOFT, SHARED, PRIVATE = "#06080d", "#f2f5fa", "#93a0b5", "#1b2a42", "#ff984d"
FRONT, FLANK = "#c9541a", "#8f3a12"  # the sides of a private page's tile
SIDE, WIDTH, HEIGHT, FINE = 512, 2400, 1240, 2  # pages in a row; pixels, and how much finer it is drawn first
EYE, AIM, ZOOM, LIFT, APART = (0, 900, 1010), (0, 0, 35), 1.93, 7, 276


def project(x, y, z):
    """Where a camera at EYE that looks at AIM sees the points, in fine pixels."""
    eye, ahead = np.array(EYE, float), np.array(AIM, float) - EYE
    ahead /= np.linalg.norm(ahead)
    up = np.cross((1, 0, 0), ahead)
    x, y, z = np.broadcast_arrays(np.asarray(x, float) - eye[0], np.asarray(y, float) - eye[1], np.asarray(z, float) - eye[2])
    depth = y * ahead[1] + z * ahead[2]
    scale = ZOOM * np.linalg.norm(eye - AIM) * FINE / depth
    return WIDTH * FINE / 2 + x * scale, HEIGHT * FINE * .565 - (y * up[1] + z * up[2]) * scale


def floor(draw, middle):
    """The whole machine: a row is 512 pages, with a line after every 32."""
    half = SIDE / 2
    xs, zs = project(np.array([-half, half, half, -half]) + middle, 0, np.array([-half, -half, half, half]))
    draw.polygon(list(zip(xs, zs)), fill="#101a2b")
    for row in range(SIDE):  # nearer rows are lighter
        near = row / SIDE
        colour = tuple(int(a * (.62 + .55 * near)) for a in bytes.fromhex(SHARED[1:]))
        z = row - half
        xs, ys = project(np.array([-half, half, half, -half]) + middle, 0, np.array([z + .1, z + .1, z + .9, z + .9]))
        draw.polygon(list(zip(xs, ys)), fill=colour)
    for column in range(0, SIDE + 1, 32):
        xs, ys = project(np.array([column - half] * 2) + middle, 0, np.array([-half, half]))
        draw.line(list(zip(xs, ys)), fill="#0a101b", width=FINE)


def raised(draw, middle, pages):
    """A private page stands up from the floor. The far ones are drawn first."""
    half = SIDE / 2
    pages = np.array(sorted(pages, key=lambda p: (p // SIDE, -abs(p % SIDE - half + middle))))
    left, back = pages % SIDE - half + middle + .06, pages // SIDE - half + .06
    corner = {(i, j, k): np.stack(project(left + .88 * i, LIFT * j, back + .88 * k), 1)
              for i in (0, 1) for j in (0, 1) for k in (0, 1)}
    inner = 0 if middle > 0 else 1  # the flank that faces the camera, for all but the pages past the middle
    for n in range(len(pages)):
        face = lambda *corners: [tuple(corner[c][n]) for c in corners]
        draw.polygon(face((inner, 0, 0), (inner, 1, 0), (inner, 1, 1), (inner, 0, 1)), fill=FLANK)
        draw.polygon(face((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)), fill=FRONT)
        draw.polygon(face((0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)), fill=PRIVATE)


def main():
    told = json.loads((ROOT / "results/picture-1.json").read_text())
    if told["size"] != SIDE * SIDE * 4096:
        raise SystemExit("this draws a machine of 1 GiB")
    fine = (WIDTH * FINE, HEIGHT * FINE)
    image, light = Image.new("RGB", fine, NIGHT), Image.new("RGB", fine)
    for how, middle in (("touch", -APART), ("NO-TOUCH", APART)):
        pages = [page for first, count in told[how]["acquired"] for page in range(first, first + count)]
        floor(ImageDraw.Draw(image), middle)
        raised(ImageDraw.Draw(image), middle, pages)
        raised(ImageDraw.Draw(light), middle, pages)
    image, light = (each.resize((WIDTH, HEIGHT), Image.LANCZOS) for each in (image, light))
    for radius, strength in ((5, .55), (28, .6)):
        image = ImageChops.screen(image, light.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: int(v * strength)))

    draw = ImageDraw.Draw(image)
    font = lambda name, size: ImageFont.truetype(str(FONTS / name), size)
    for how, x, title in (("touch", 600, "GET"), ("NO-TOUCH", 1800, "The same, after CLIENT NO-TOUCH ON")):
        draw.text((x, 78), title, SOFT, font("segoeui.ttf", 44), anchor="ms")
        draw.text((x, 218), f"+{told[how]['net'] / 256:.1f} MiB", PRIVATE, font("seguisb.ttf", 136), anchor="ms")
    small, foot = font("segoeui.ttf", 36), HEIGHT - 44
    for x, colour, text in ((60, PRIVATE, "made private by the reads"), (560, "#2c4266", "not: shared, unused, or its own before")):
        draw.rounded_rectangle((x, foot - 28, x + 28, foot), 5, colour)
        draw.text((x + 44, foot), text, SOFT, small, anchor="ls")
    note = f"1 GiB, one tile per 4 KiB page; {told['reads']:,} reads of {told['keys']:,} keys"
    draw.text((WIDTH - 60, foot), note, SOFT, small, anchor="rs")
    image.save(ROOT / "docs/pages.png", optimize=True)


if __name__ == "__main__":
    main()
