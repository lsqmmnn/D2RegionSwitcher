# -*- coding: utf-8 -*-
"""生成托盘/应用图标 (PNG + ICO)"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")
os.makedirs(OUT, exist_ok=True)

FONT_BOLD = r"C:\Windows\Fonts\seguisb.ttf"
FONT_BOLD2 = r"C:\Windows\Fonts\arialbd.ttf"


def font(size):
    for f in (FONT_BOLD, FONT_BOLD2):
        if os.path.isfile(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def vgrad(size, top, bottom):
    img = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        img.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img.resize((size, size))


def rounded_mask(size, radius):
    m = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size * 4 - 1, size * 4 - 1],
                                        radius=radius * 4, fill=255)
    return m.resize((size, size), Image.LANCZOS)


def base_tile(size, top, bottom, radius_ratio=0.26):
    tile = vgrad(size, top, bottom).convert("RGBA")
    tile.putalpha(rounded_mask(size, int(size * radius_ratio)))
    # 顶部柔光
    gloss = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    for i in range(int(size * 0.55)):
        a = int(46 * (1 - i / max(1, size * 0.55)))
        gd.line([(0, i), (size, i)], fill=(255, 255, 255, a))
    gloss.putalpha(Image.composite(gloss.getchannel("A"), Image.new("L", (size, size), 0),
                                   rounded_mask(size, int(size * radius_ratio))))
    tile.alpha_composite(gloss)
    return tile


def text_tile(size, chars, top, bottom, fs_ratio=0.52, dy=0.0, spacing=-2):
    tile = base_tile(size, top, bottom)
    d = ImageDraw.Draw(tile)
    f = font(int(size * fs_ratio))
    # 手动排布以获得紧凑字距
    boxes = [d.textbbox((0, 0), c, font=f) for c in chars]
    widths = [b[2] - b[0] for b in boxes]
    total = sum(widths) + spacing * (len(chars) - 1) * (size / 100)
    x = (size - total) / 2
    asc = max(b[1] for b in boxes)
    h = max(b[3] for b in boxes) - asc
    y = (size - h) / 2 - asc + size * dy
    for c, b, w in zip(chars, boxes, widths):
        d.text((x - b[0], y), c, font=f, fill=(255, 255, 255, 245))
        x += w + spacing * (size / 100)
    return tile


def dota_icon(size):
    """中性主图标: 深色底 + D2 + 红青双色条"""
    tile = base_tile(size, (32, 39, 51), (14, 18, 24))
    d = ImageDraw.Draw(tile)
    f = font(int(size * 0.46))
    txt = "D2"
    b = d.textbbox((0, 0), txt, font=f)
    x = (size - (b[2] - b[0])) / 2 - b[0]
    y = (size - (b[3] - b[1])) / 2 - b[1] - size * 0.06
    d.text((x, y), txt, font=f, fill=(238, 244, 251, 255))
    # 底部双色条
    bar_w, bar_h = size * 0.46, max(2, int(size * 0.055))
    bx = (size - bar_w) / 2
    by = size * 0.70
    r = bar_h / 2
    d.rounded_rectangle([bx, by, bx + bar_w * 0.52, by + bar_h], radius=r,
                        fill=(228, 66, 52, 255))
    d.rounded_rectangle([bx + bar_w * 0.48, by, bx + bar_w, by + bar_h], radius=r,
                        fill=(34, 184, 207, 255))
    return tile


def save(img, name):
    p = os.path.join(OUT, name)
    img.save(p)
    return p


def main():
    cn = text_tile(512, "CN", (255, 94, 78), (183, 32, 22), fs_ratio=0.54)
    sea = text_tile(512, "SE", (56, 196, 240), (12, 104, 148), fs_ratio=0.54)
    app = dota_icon(512)

    cn.save(os.path.join(OUT, "cn.ico"),
            sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48),
                   (64, 64), (128, 128), (256, 256)])
    sea.save(os.path.join(OUT, "sea.ico"),
             sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48),
                    (64, 64), (128, 128), (256, 256)])
    app.save(os.path.join(OUT, "app.ico"),
             sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48),
                    (64, 64), (128, 128), (256, 256)])

    for img, n in ((cn, "cn"), (sea, "sea"), (app, "app")):
        save(img.resize((256, 256), Image.LANCZOS), f"{n}_256.png")
        save(img.resize((64, 64), Image.LANCZOS), f"{n}_64.png")
        save(img.resize((32, 32), Image.LANCZOS), f"{n}_32.png")
        save(img.resize((16, 16), Image.LANCZOS), f"{n}_16.png")
    print("icons written to", OUT)
    for f in sorted(os.listdir(OUT)):
        print("  ", f)


if __name__ == "__main__":
    main()
