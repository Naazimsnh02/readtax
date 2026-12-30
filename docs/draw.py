"""Draws docs/pages.png from results/picture-1.json: every dot is one page of a fork's memory.

Needs Pillow, and a folder of fonts with segoeui.ttf and seguisb.ttf (FONTS, Windows' by default).
"""
import json
import os
import pathlib

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).parents[1]
FONTS = pathlib.Path(os.environ.get("FONTS", "C:/Windows/Fonts"))
SURFACE, INK, SOFT, SHARED, PRIVATE = "#ffffff", "#191919", "#666666", "#e4e4e4", "#257de0"
SIDE, DOT, EDGE, GAP = 512, 2, 48, 64


def main():
    told = json.loads((ROOT / "results/picture-1.json").read_text())
    if told["size"] != SIDE * SIDE * 4096:
        raise SystemExit("this draws a machine of 1 GiB")
    panel = SIDE * DOT
    image = Image.new("RGB", (2 * EDGE + 2 * panel + GAP, 200 + panel + 120), SURFACE)
    draw = ImageDraw.Draw(image)
    font = lambda name, size: ImageFont.truetype(str(FONTS / name), size)
    for number, (how, title) in enumerate((("touch", "GET"), ("NO-TOUCH", "CLIENT NO-TOUCH ON, then the same GETs"))):
        left = EDGE + number * (panel + GAP)
        draw.text((left, 36), title, INK, font("seguisb.ttf", 40))
        draw.text((left, 100), f"grew by {told[how]['net'] / 256:.1f} MiB", INK, font("segoeui.ttf", 56))
        dots = Image.new("RGB", (SIDE, SIDE), SHARED)
        for first, count in told[how]["acquired"]:
            for page in range(first, first + count):
                dots.putpixel((page % SIDE, page // SIDE), tuple(bytes.fromhex(PRIVATE[1:])))
        image.paste(dots.resize((panel, panel), Image.NEAREST), (left, 200))
    foot, small = 200 + panel + 36, font("segoeui.ttf", 32)
    for left, colour, text in ((EDGE, PRIVATE, "made private by the reads"), (EDGE + 460, SHARED, "not: shared, unused, or its own before")):
        draw.rectangle((left, foot + 8, left + 28, foot + 36), colour)
        draw.text((left + 42, foot), text, SOFT, small)
    note = f"1 GiB, one dot per 4 KiB page; {told['reads']:,} reads of {told['keys']:,} keys"
    draw.text((image.width - EDGE, foot), note, SOFT, small, anchor="ra")
    image.save(ROOT / "docs/pages.png", optimize=True)


if __name__ == "__main__":
    main()
