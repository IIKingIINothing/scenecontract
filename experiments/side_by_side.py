"""Join two rendered sequences into docs images. Needs Pillow, which the checker itself does not.

Usage: python experiments/side_by_side.py LEFT_FOLDER RIGHT_FOLDER NEW_NAME [FONT.ttf]
"""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

left, right, name, *font = sys.argv[1:]
font = ImageFont.truetype(font[0], 20) if font else ImageFont.load_default(20)
frames = []
for a in sorted(Path(left).glob("*.png")):
    pair = [Image.open(p).convert("RGB") for p in (a, Path(right) / a.name)]
    w, h = pair[0].size
    page = Image.new("RGB", (2 * w + 8, h + 44), "white")
    draw = ImageDraw.Draw(page)
    for x, image, text, color in ((0, pair[0], "The scene in Blender", "#1d2326"),
                                  (w + 8, pair[1], "The same clip in the exported .glb", "#8a1a0d")):
        page.paste(image, (x, 44))
        draw.text((x + 4, 8), text, fill=color, font=font)
    frames.append(page)
frames[-1].save(f"{name}.jpg", quality=90)
colors = frames[-1].quantize(128)
loop = [f.quantize(palette=colors) for f in frames + [frames[-1]] * 7 + frames[::-1]]
loop[0].save(f"{name}.gif", save_all=True, append_images=loop[1:], duration=90, loop=0, optimize=True)
