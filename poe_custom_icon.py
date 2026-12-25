"""Своя картинка режима: проверяет файл пользователя и сохраняет маленькую копию в PNG."""

import contextlib
import os

from PIL import Image, ImageOps

MAX_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 50_000_000
SIDE = 256  # хватает для 78 px при масштабе 300%
FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "BMP")


def _to_rgba(im: Image.Image) -> Image.Image:
    if im.mode.startswith("I"):  # 16 бит на канал: convert() не делит, а обрезает всё, что больше 255
        im = im.convert("I").point(lambda v: v * (1 / 257)).convert("L")
    return im.convert("RGBA")


def _upright(im: Image.Image) -> Image.Image:
    """Поворот по EXIF; если сам блок EXIF испорчен, картинка остаётся как есть."""
    try:
        return ImageOps.exif_transpose(im)
    except Exception:  # noqa: BLE001 - на мусоре в EXIF Pillow бросает SyntaxError, struct.error и другие
        return im


def _shrink(im: Image.Image) -> Image.Image:
    k = SIDE / max(im.size)
    if k >= 1:
        return im
    size = (max(1, round(im.width * k)), max(1, round(im.height * k)))
    return im.resize(size, Image.Resampling.LANCZOS)


def _read(src: str) -> Image.Image | str:
    """Готовая картинка либо код ошибки. Файл закрывается до записи: src и dest могут совпадать."""
    try:
        if os.path.getsize(src) > MAX_BYTES:
            return "big"
        with Image.open(src, formats=FORMATS) as im:
            if im.width * im.height > MAX_PIXELS:
                return "big"
            im.draft(None, (SIDE * 2, SIDE * 2))  # только JPEG: декодировать сразу уменьшенным
            im.load()  # испорченная картинка - ошибка, испорченный EXIF ниже - нет
            rgba = _to_rgba(_upright(im))
        box = rgba.getbbox()  # у RGBA считается по прозрачности
        return _shrink(rgba.crop(box)) if box else "bad"
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return "big"
    except Exception:  # noqa: BLE001 - на испорченных файлах Pillow бросает самые разные исключения
        return "bad"


def import_image(src: str, dest: str) -> str | None:
    """None - готово, иначе "bad" | "big" | "save". Не бросает; при ошибке прежний dest не тронут."""
    im = _read(src)
    if isinstance(im, str):
        return im
    im.info = {}  # иначе в PNG попадут метаданные исходного файла
    tmp = dest + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        im.save(tmp, format="PNG")
        os.replace(tmp, dest)
    except Exception:  # noqa: BLE001 - ошибку возвращаем кодом, не исключением
        with contextlib.suppress(OSError):
            os.remove(tmp)
        return "save"
    return None
