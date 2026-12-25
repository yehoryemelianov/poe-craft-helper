"""Рисует assets/icon.ico и assets/icon.png. Запускать только при смене рисунка (нужен Pillow)."""
import math
import os

from PIL import Image, ImageDraw

from poe_theme import ACCENT, BG, BORDER, HDR, ICON_DARK, ICON_LIGHT

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
LIGHT, MID, DARK = ICON_LIGHT, ACCENT, ICON_DARK   # грани кристалла


def draw(size):
    k = 8 if size <= 64 else 4            # рисуем крупно и уменьшаем: края гладкие
    n = size * k
    small = size <= 64                    # рамка и панель задач: рисунок крупнее и толще, без полей
    flat = size <= 24                     # совсем мелко грани кристалла не различить
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = 0 if small else n * 0.03
    d.rounded_rectangle((pad, pad, n - 1 - pad, n - 1 - pad), n * 0.21, fill=BG if small else HDR,
                        outline=BORDER, width=max(k, round(n * 0.018)))
    if not small:
        e = pad + n * 0.018
        d.rounded_rectangle((e, e, n - 1 - e, n - 1 - e), n * 0.195, fill=BG)

    c, r, w = n / 2, n * (0.36 if small else 0.33), n * (0.105 if small else 0.07)
    # стрелка по кругу: дуга с разрывом справа сверху
    start, end = -10, 285
    d.arc((c - r - w / 2, c - r - w / 2, c + r + w / 2, c + r + w / 2), start, end, fill=MID, width=round(w))
    a = math.radians(end)
    x, y = c + r * math.cos(a), c + r * math.sin(a)
    tx, ty, h = -math.sin(a), math.cos(a), w * (1.35 if small else 1.5)
    nx, ny = math.cos(a), math.sin(a)
    d.polygon([(x + nx * h, y + ny * h), (x - nx * h, y - ny * h), (x + tx * h * 1.7, y + ty * h * 1.7)], fill=MID)

    # кристалл
    gw, gh = n * (0.17 if small else 0.145), n * (0.235 if small else 0.205)
    top, bot, left, right, mid = (c, c - gh), (c, c + gh), (c - gw, c), (c + gw, c), (c, c)
    if flat:
        d.polygon([top, right, bot, left], fill=LIGHT)
    else:
        for pts, col in (((top, left, mid), LIGHT), ((top, right, mid), MID),
                         ((bot, left, mid), MID), ((bot, right, mid), DARK)):
            d.polygon(pts, fill=col)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    os.makedirs(out, exist_ok=True)
    frames = [draw(s) for s in SIZES]
    frames[-1].save(os.path.join(out, "icon.png"))
    frames[-1].save(os.path.join(out, "icon.ico"), sizes=[(s, s) for s in SIZES], append_images=frames[:-1])
