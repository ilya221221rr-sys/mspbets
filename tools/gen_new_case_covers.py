"""Обложки новых дорогих кейсов (extras/cases_new.py) → web/cases/<key>.webp, 256×256.
Стиль как у старых: Dota — веер из 3 карточек-предметов (tools/gen_dota_covers.js),
CS2 — веер из 3 скинов (tools/gen_cs2_covers.py). Плюс золотая плашка «200K+», чтобы было видно, что кейс дорогой.
Запуск (нужен pillow):  python tools/gen_new_case_covers.py"""
import colorsys
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S, R = 256, 22
COVERS = {
    # key: (тип, (оттенок, насыщенность свечения, яркость свечения), [левый, правый, центральный], плашка)
    "dota_crimson": ("dota", (355, 90, 50), ["bracers_of_aeons_of_the_crimson_witness", "crimson_edict_of_shadows",
                                            "transversant_soul_of_the_crimson_witness"], "250K"),
    "dota_roshan": ("dota", (200, 85, 52), ["ice_baby_roshan", "golden_ornithomancer_mantle_of_the_benefactor",
                                           "honey_heist_baby_roshan"], "500K"),
    "cs2_knives": ("cs2", (300, 85, 50), ["sport_gloves_hedge_maze", "butterfly_crimson_web",
                                         "karambit_doppler_sapphire"], "200K"),
    "cs2_million": ("cs2", (45, 90, 52), ["m4a4_howl", "awp_gungnir", "awp_dragon_lore"], "300K"),
}


def hsl(h, s, l, a=255):
    r, g, b = colorsys.hls_to_rgb(h / 360, l / 100, s / 100)
    return int(r * 255), int(g * 255), int(b * 255), a


def rounded_mask(size, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], r, fill=255)
    return m


def background(hue, sat, lum):
    bg = Image.new("RGB", (S, S))
    px = bg.load()
    c1, c2, glow = hsl(hue, 45, 17), hsl(hue, 55, 6), hsl(hue, sat, lum)
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * S)
            base = [c1[i] + (c2[i] - c1[i]) * t for i in range(3)]
            d = ((x - S * .5) ** 2 + (y - S * .58) ** 2) ** .5 / (S * .6)
            a = max(0, 1 - d) * .75
            px[x, y] = tuple(int(base[i] * (1 - a) + glow[i] * a) for i in range(3))
    return bg.convert("RGBA")


def dota_card(name, w, hue, sat, lum):
    im = Image.open(os.path.join(ROOT, "web", "dota", name + ".webp")).convert("RGBA")
    im = im.crop(im.getbbox())
    h = round(w * .75)
    sc = max(w / im.width, h / im.height)  # cover
    im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    l, t = (im.width - w) // 2, (im.height - h) // 2
    im = im.crop((l, t, l + w, t + h))
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card.paste(im, (0, 0), rounded_mask((w, h), 10))
    ImageDraw.Draw(card).rounded_rectangle([1, 1, w - 2, h - 2], 9, outline=hsl(hue, sat, min(95, lum + 20)), width=2)
    return card


def cs2_card(name, w):
    im = Image.open(os.path.join(ROOT, "web", "cs2", name + ".webp")).convert("RGBA")
    im = im.crop(im.getbbox())
    im = im.resize((w, round(w * im.height / im.width)), Image.LANCZOS)
    card = Image.new("RGBA", (im.width + 16, im.height + 16), (0, 0, 0, 0))
    card.alpha_composite(im, (8, 8))
    return card


def font(size):
    for f in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def badge(img, text):
    d = ImageDraw.Draw(img)
    f = font(17)
    tw = d.textlength(text, font=f)
    x0, y0, x1, y1 = S - tw - 34, 12, S - 12, 38
    d.rounded_rectangle([x0, y0, x1, y1], 13, fill=(255, 196, 40, 235), outline=(255, 240, 170, 255), width=1)
    d.text(((x0 + x1) / 2, (y0 + y1) / 2 + 1), text, font=f, fill=(40, 24, 0, 255), anchor="mm")


for key, (kind, (hue, sat, lum), items, label) in COVERS.items():
    bg = background(hue, sat, lum)
    if kind == "dota":
        specs = [(-16, 28, 76, 112), (16, 128, 76, 112), (0, 74, 106, 150)]  # угол, центр-x слева, top, ширина
        for name, (ang, left, top, w) in zip(items, specs):
            card = dota_card(name, w, hue, sat, lum)
            h = card.height
            rot = card.rotate(ang, expand=True, resample=Image.BICUBIC)
            bg.alpha_composite(rot, (max(0, round(left - (rot.width - w) / 2)), max(0, round(top - (rot.height - h) / 2))))
    else:
        specs = [(-14, 6, 52, 116), (14, 120, 52, 116), (0, 34, 118, 180)]
        if key == "cs2_million":  # длинные винтовки — крупнее и почти горизонтально
            specs = [(-10, 0, 44, 150), (10, 100, 44, 150), (0, 18, 128, 214)]
        for name, (ang, x, y, w) in zip(items, specs):
            card = cs2_card(name, w).rotate(ang, expand=True, resample=Image.BICUBIC)
            bg.alpha_composite(card, (x, min(y, S - card.height)))
    badge(bg, label)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(bg, (0, 0), rounded_mask((S, S), R))
    ImageDraw.Draw(out).rounded_rectangle([1, 1, S - 2, S - 2], R - 1, outline=(255, 255, 255, 50), width=2)
    out.save(os.path.join(ROOT, "web", "cases", key + ".webp"), "WEBP", quality=90)
    print("ok", key)
