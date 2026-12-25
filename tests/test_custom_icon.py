"""Своя картинка режима (файл, экран, перезапуск) и галочка «показывать картинки»."""
import os
import struct
import zlib
from pathlib import Path

import customtkinter as ctk
import pytest
from conftest import SECRET_PATH, click, modes_folder, saved, walk
from PIL import Image, ImageOps, PngImagePlugin
from test_app import OLD_SETTINGS
from test_icons_settings import pointer, settings, shown_colors, texts
from test_theme import color_problems

import poe_craft_helper as helper
import poe_custom_icon
from poe_custom_icon import FORMATS, SIDE, import_image
from poe_i18n import tr
from poe_icons import CUSTOM_ICON, DEFAULT_ICONS, ICONS
from poe_theme import DIM, ERR

RED, BLUE, GREY = (200, 30, 30), (30, 30, 200), (90, 90, 90)
FEW = ("exalted_orb", "map_t16", "divine_orb", "vaal_orb")
SECRET_DIR, SECRET_FILE = "Secret Name", "private photo"


def near(color, expected, delta=12):
    """JPEG и WEBP хранят цвет с потерями."""
    return all(abs(a - b) <= delta for a, b in zip(color[:3], expected, strict=True))


def opened(path):
    with Image.open(path) as im:
        assert im.format == "PNG"
        return im.convert("RGBA")


def chunks(path):
    data, pos, names = Path(path).read_bytes(), 8, []
    while pos < len(data):
        size, name = struct.unpack(">I4s", data[pos:pos + 8])
        names.append(name.decode("ascii"))
        pos += size + 12
    return names


def center(im):
    return im.getpixel((im.width // 2, im.height // 2))


def halves(size, first, second):
    """Левая половина одного цвета, правая другого."""
    im = Image.new("RGB", size, first)
    im.paste(second, (size[0] // 2, 0, *size))
    return im


# ================ import_image ================
@pytest.fixture
def dest(tmp_path):
    return tmp_path / "out" / "custom_normal.png"


def convert(source, dest):
    """Успешный импорт: возвращает получившуюся картинку."""
    assert import_image(str(source), str(dest)) is None
    assert [p.name for p in dest.parent.iterdir()] == [dest.name], "остались лишние файлы"
    return opened(dest)


def test_limits_are_as_agreed():
    assert (poe_custom_icon.MAX_BYTES, poe_custom_icon.MAX_PIXELS, SIDE) == (30 * 1024 * 1024, 50_000_000, 256)
    assert FORMATS == ("PNG", "JPEG", "WEBP", "GIF", "BMP")


@pytest.mark.parametrize("extension", [None, "txt", "png"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_formats_by_content_not_extension(tmp_path, dest, fmt, extension):
    source = tmp_path / f"картинка с пробелом.{extension or fmt.lower()}"
    Image.new("RGB", (120, 60), RED).save(source, fmt)
    im = convert(source, dest)
    assert im.size == (120, 60) and near(center(im), RED) and center(im)[3] == 255


@pytest.mark.parametrize("fmt", ["TIFF", "ICO", "PPM"])
def test_other_formats_are_refused(tmp_path, dest, fmt):
    source = tmp_path / "file.png"
    Image.new("RGB", (32, 32), RED).save(source, fmt)
    assert import_image(str(source), str(dest)) == "bad" and not dest.exists()


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA", "I;16"])
def test_png_color_modes(tmp_path, dest, mode):
    source = tmp_path / "a.png"
    if mode == "I;16":
        Image.new("I;16", (300, 300), 0x8080).save(source)  # половина яркости 16-битной картинки
        expected = (128, 128, 128)
    else:
        Image.new("RGB", (300, 300), (255, 255, 255)).convert(mode).save(source)
        expected = (255, 255, 255)
    im = convert(source, dest)
    assert im.size == (SIDE, SIDE) and near(center(im), expected, 2)


def test_cmyk_jpeg(tmp_path, dest):
    source = tmp_path / "a.jpg"
    Image.new("RGB", (64, 64), RED).convert("CMYK").save(source, "JPEG", quality=95)
    assert near(center(convert(source, dest)), RED, 25)


@pytest.mark.parametrize("fmt", ["GIF", "WEBP", "PNG"])
def test_first_frame_of_animation(tmp_path, dest, fmt):
    source = tmp_path / "a.bin"
    frames = [Image.new("RGB", (50, 50), c) for c in (RED, BLUE)]
    frames[0].save(source, fmt, save_all=True, append_images=frames[1:], duration=50)
    with Image.open(source) as im:
        assert im.n_frames == 2
    assert near(center(convert(source, dest)), RED)


def test_phone_photo_with_second_picture_inside(tmp_path, dest):
    source = tmp_path / "phone.jpg"
    Image.new("RGB", (64, 64), RED).save(source, "MPO", save_all=True, append_images=[Image.new("RGB", (64, 64), BLUE)])
    with Image.open(source) as im:
        assert im.format == "MPO"
    assert near(center(convert(source, dest)), RED)


@pytest.mark.parametrize("size", [(60, 40), (3000, 2000)], ids=["small", "large"])
def test_photo_is_turned_by_exif(tmp_path, dest, size):
    source, exif = tmp_path / "a.jpg", Image.Exif()
    exif[0x0112] = 6  # показывать повёрнутой на 90 градусов по часовой стрелке: левый край станет верхним
    halves(size, RED, BLUE).save(source, "JPEG", exif=exif)
    im = convert(source, dest)
    expected = (40, 60) if size == (60, 40) else (171, SIDE)
    assert im.size == expected
    assert near(im.getpixel((im.width // 2, 5)), RED) and near(im.getpixel((im.width // 2, im.height - 6)), BLUE)


def test_transparency_is_kept(tmp_path, dest):
    source = tmp_path / "a.png"
    im = Image.new("RGBA", (30, 10), (*RED, 255))
    im.paste((*BLUE, 128), (10, 0, 20, 10))
    im.paste((0, 0, 0, 0), (12, 2, 18, 8))
    im.save(source)
    result = convert(source, dest)
    assert result.size == (30, 10)
    assert [result.getpixel(p) for p in ((2, 5), (10, 0), (25, 5))] == [(*RED, 255), (*BLUE, 128), (*RED, 255)]
    assert result.getpixel((15, 5))[3] == 0


def test_transparent_gif(tmp_path, dest):
    source = tmp_path / "a.gif"
    im = Image.new("P", (40, 40), 0)
    im.putpalette([0, 0, 0, *RED])
    im.paste(1, (10, 5, 30, 35))
    im.save(source, transparency=0)
    result = convert(source, dest)
    assert result.size == (20, 30) and center(result) == (*RED, 255)


def test_transparent_borders_are_cut_before_resizing(tmp_path, dest):
    source = tmp_path / "a.png"
    im = Image.new("RGBA", (2000, 1000), (0, 0, 0, 0))
    im.paste((*RED, 255), (700, 300, 800, 350))
    im.save(source)
    result = convert(source, dest)
    assert result.size == (100, 50), "предмет должен остаться в исходном размере, без полей"
    assert result.getchannel("A").getextrema() == (255, 255)


@pytest.mark.parametrize("size, expected", [
    ((1, 1), (1, 1)), ((7, 3), (7, 3)), ((256, 256), (256, 256)), ((257, 257), (256, 256)),
    ((1000, 500), (256, 128)), ((500, 1000), (128, 256)), ((3000, 2), (256, 1)), ((2, 3000), (1, 256))], ids=str)
def test_size(tmp_path, dest, size, expected):
    source = tmp_path / "a.png"
    Image.new("RGB", size, RED).save(source)
    im = convert(source, dest)
    assert im.size == expected and near(center(im), RED, 1)


def test_very_narrow_picture_can_be_shown(tmp_path, dest):
    source = tmp_path / "a.png"
    Image.new("RGB", (3000, 2), RED).save(source)
    convert(source, dest)
    assert helper.load_image(str(dest), 78).cget("size") == (78, 1)


def make_bad(tmp_path, kind):
    path = tmp_path / "bad.png"
    if kind == "missing":
        return path
    if kind == "folder":
        path.mkdir()
        return path
    if kind == "transparent":
        Image.new("RGBA", (20, 20), (255, 0, 0, 0)).save(path)
        return path
    if kind.startswith("cut "):
        noise = Image.effect_noise((200, 200), 80).convert("RGB")
        noise.save(path, kind.removeprefix("cut "))
        path.write_bytes(path.read_bytes()[:path.stat().st_size // 2])
        return path
    path.write_bytes({"empty": b"", "text": "просто текст".encode(), "signature": b"\x89PNG\r\n\x1a\n",
                      "svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>", "zeros": bytes(5000),
                      "jpeg start": b"\xff\xd8\xff\xe0" + bytes(50)}[kind])
    return path


@pytest.mark.parametrize("kind", ["missing", "folder", "empty", "text", "svg", "zeros", "signature", "jpeg start",
                                  "transparent", "cut PNG", "cut JPEG", "cut WEBP", "cut BMP"])
def test_bad_file(tmp_path, dest, kind):
    source = make_bad(tmp_path, kind)
    dest.parent.mkdir()
    dest.write_bytes(b"old")
    assert import_image(str(source), str(dest)) == "bad"
    assert dest.read_bytes() == b"old" and [p.name for p in dest.parent.iterdir()] == [dest.name]


@pytest.mark.parametrize("error", [OSError, SyntaxError, ValueError, MemoryError, IndexError, struct.error, zlib.error])
def test_any_decoder_error_is_bad_file(tmp_path, dest, monkeypatch, error):
    source = tmp_path / "a.png"
    Image.new("RGB", (5, 5)).save(source)

    def fail(*_a, **_kw):
        raise error("x")

    monkeypatch.setattr(Image, "open", fail)
    assert import_image(str(source), str(dest)) == "bad"


def test_byte_limit(tmp_path, dest, monkeypatch):
    source = tmp_path / "a.png"
    Image.new("RGB", (5, 5), RED).save(source)
    size = source.stat().st_size
    monkeypatch.setattr(poe_custom_icon, "MAX_BYTES", size - 1)
    assert import_image(str(source), str(dest)) == "big" and not dest.exists()
    monkeypatch.setattr(poe_custom_icon, "MAX_BYTES", size)
    convert(source, dest)


def test_byte_limit_is_checked_before_opening(tmp_path, dest, monkeypatch):
    source = tmp_path / "a.bin"
    source.write_bytes(bytes(100))
    monkeypatch.setattr(poe_custom_icon, "MAX_BYTES", 99)
    assert import_image(str(source), str(dest)) == "big"  # даже если это вовсе не картинка


def test_pixel_limit(tmp_path, dest, monkeypatch):
    source = tmp_path / "a.png"
    Image.new("RGB", (20, 10), RED).save(source)
    monkeypatch.setattr(poe_custom_icon, "MAX_PIXELS", 199)
    assert import_image(str(source), str(dest)) == "big" and not dest.exists()
    monkeypatch.setattr(poe_custom_icon, "MAX_PIXELS", 200)
    convert(source, dest)


def huge_png(path, width, height):
    """Крошечный файл, который обещает огромную картинку."""
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(100))) + chunk(b"IEND", b""))


@pytest.mark.parametrize("width, height", [(8000, 7000), (10_000, 10_000), (30_000, 30_000)], ids=str)
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_huge_picture_is_refused_before_decoding(tmp_path, dest, monkeypatch, width, height):
    """56 Мп - наш предел, 100 Мп - предупреждение Pillow, 900 Мп - DecompressionBombError."""
    source = tmp_path / "a.png"
    huge_png(source, width, height)
    decoded = []
    real = PngImagePlugin.PngImageFile.load
    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", lambda im: decoded.append(1) or real(im))
    assert import_image(str(source), str(dest)) == "big"
    assert decoded == [] and not dest.exists()


@pytest.fixture
def picture(tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (40, 40), RED).save(source)
    return source


@pytest.mark.parametrize("step", ["save", "replace", "makedirs"])
def test_write_error_keeps_old_file(dest, picture, monkeypatch, step):
    dest.parent.mkdir()
    dest.write_bytes(b"old")

    def fail(*args, **_kw):
        if step == "save":  # диск кончился посреди записи
            Path(args[1]).write_bytes(b"half")
        raise PermissionError("x")

    monkeypatch.setattr(Image.Image if step == "save" else os, step, fail)
    assert import_image(str(picture), str(dest)) == "save"
    assert [(p.name, p.read_bytes()) for p in dest.parent.iterdir()] == [(dest.name, b"old")]


def test_folder_cannot_be_created(tmp_path, picture):
    (tmp_path / "file").write_text("x")
    assert import_image(str(picture), str(tmp_path / "file" / "custom_normal.png")) == "save"


def test_source_and_destination_may_be_the_same_file(picture):
    assert import_image(str(picture), str(picture)) is None
    assert near(center(opened(picture)), RED, 0)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
@pytest.mark.parametrize("size", [(40, 40), (600, 400)], ids=["small", "large"])
def test_no_metadata_in_result(tmp_path, dest, fmt, size):
    source, exif, options = tmp_path / "a.bin", Image.Exif(), {}
    exif[0x010E] = "SECRET place"
    exif.get_ifd(0x8825).update({1: "N", 2: (50.0, 27.0, 0.0)})  # координаты съёмки
    if fmt == "PNG":
        options["pnginfo"] = PngImagePlugin.PngInfo()
        options["pnginfo"].add_text("Comment", "SECRET comment")
    Image.new("RGB", size, RED).save(source, fmt, exif=exif, icc_profile=b"SECRET profile", dpi=(300, 300), **options)
    assert b"SECRET" in source.read_bytes()
    convert(source, dest)
    assert set(chunks(dest)) == {"IHDR", "IDAT", "IEND"} and b"SECRET" not in dest.read_bytes()


# ================ экран ================
@pytest.fixture
def folder(tmp_path, monkeypatch, pictures):
    """Здесь хватает нескольких иконок: вся сетка проверяется в test_icons_settings."""
    return modes_folder(tmp_path, monkeypatch, {name: pictures[name] for name in FEW})


@pytest.fixture
def draw(tmp_path):
    """Создаёт файл пользователя и возвращает путь к нему."""
    def make(color, name=SECRET_FILE, fmt="PNG"):
        path = tmp_path / SECRET_DIR / f"{name}.{fmt.lower()}"
        path.parent.mkdir(exist_ok=True)
        Image.new("RGB", (90, 90), color).save(path, fmt)
        return str(path)
    return make


def choose_picture(a, fakes, path):
    """Человек нажал «Своя картинка» и выбрал файл."""
    fakes.picture = path
    click(a, a.t("set_custom"))
    a.root.update()


def images(a):
    """Цвета всех картинок в надписях окна (без логотипа: он только на главном экране и всегда первый)."""
    found = [center(w.cget("image")._light_image.convert("RGBA"))[:3] for w in walk(a.root)
             if isinstance(w, ctk.CTkLabel) and w.cget("image")]
    return found if a.settings_open else found[1:]


def outlined(grid):
    c = grid.canvas
    return [i for i in c.find_all() if c.type(i) == "rectangle" and c.itemcget(i, "outline")]


def hint(a):
    return a.lb_set_hint.cget("text"), a.lb_set_hint.cget("text_color")


@pytest.mark.parametrize("kind, other", [("normal", "map"), ("map", "normal")])
def test_picture_for_one_mode(ui, fakes, pch, draw, kind, other):
    grid = settings(ui, kind)
    assert len(outlined(grid)) == 1
    choose_picture(ui, fakes, draw(GREY))
    expected = {kind: "custom", other: DEFAULT_ICONS[other]}
    assert ui.mode_icons == expected == saved(pch)["mode_icons"]
    assert images(ui) == [GREY] and "My picture" in texts(ui) and hint(ui) == (ui.t("set_hint"), DIM)
    assert ui.icon_grid is grid and outlined(grid) == []
    path = Path(ui.custom_icon_path(kind))
    assert path == Path(pch.SETTINGS).parent / f"custom_{kind}.png" and path.is_file()
    assert not Path(ui.custom_icon_path(other)).exists()
    ui.set_settings_kind(other)
    assert shown_colors(ui) == [DEFAULT_ICONS[other]] and len(outlined(grid)) == 1
    click(ui, ui.t("back"))
    assert images(ui)[0 if kind == "normal" else 1] == GREY
    assert shown_colors(ui)[2 if kind == "normal" else 1] == DEFAULT_ICONS[other]


def test_modes_have_separate_pictures(ui, fakes, draw):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    ui.set_settings_kind("map")
    choose_picture(ui, fakes, draw(BLUE))
    assert ui.mode_icons == {"normal": "custom", "map": "custom"}
    ui.set_settings_kind("normal")
    assert images(ui) == [GREY]
    click(ui, ui.t("back"))
    assert images(ui) == [GREY, BLUE]


def test_second_picture_replaces_first_at_once(ui, fakes, draw):
    settings(ui)
    for color in (GREY, BLUE, GREY):
        choose_picture(ui, fakes, draw(color))  # имя файла каждый раз одно и то же
        assert images(ui) == [color]


def test_picture_already_used_can_be_chosen_again(ui, fakes, draw):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    choose_picture(ui, fakes, ui.custom_icon_path("normal"))
    assert images(ui) == [GREY] and hint(ui)[1] == DIM


def test_dialog_options(ui, fakes):
    settings(ui)
    choose_picture(ui, fakes, "")
    options, = fakes.dialogs
    assert options["parent"] is ui.root
    (label, patterns), = options["filetypes"]
    assert label == "PNG, JPG, WEBP, GIF, BMP"
    patterns = patterns.split() if isinstance(patterns, str) else patterns
    assert {"*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.bmp"} <= set(patterns)


@pytest.mark.parametrize("answer", ["", ()], ids=repr)  # Tk при отмене возвращает и то и другое
@pytest.mark.parametrize("before", ["divine_orb", "custom"])
def test_cancel_changes_nothing(ui, fakes, pch, draw, monkeypatch, before, answer):
    settings(ui)
    if before == "custom":
        choose_picture(ui, fakes, draw(GREY))
    else:
        ui.pick_icon(before)
    ui.v_show_icons.set(False)
    ui.toggle_show_icons()
    state, written = dict(ui.mode_icons), []
    monkeypatch.setattr(pch, "save_settings", written.append)
    choose_picture(ui, fakes, answer)
    assert (ui.mode_icons, ui.v_show_icons.get(), written) == (state, False, [])
    assert hint(ui) == (ui.t("set_hint"), DIM)


def test_result_belongs_to_mode_the_dialog_was_opened_for(ui, fakes, pch, draw):
    settings(ui)
    fakes.on_dialog = lambda: ui.set_settings_kind("map")
    choose_picture(ui, fakes, draw(GREY))
    assert saved(pch)["mode_icons"] == {"normal": "custom", "map": "map_t16"}
    assert Path(ui.custom_icon_path("normal")).exists() and not Path(ui.custom_icon_path("map")).exists()
    assert ui.settings_kind == "map" and shown_colors(ui) == ["map_t16"]


@pytest.fixture
def fail_with(ui, fakes, draw, tmp_path):
    """Вызывает настоящую ошибку нужного вида нажатием кнопки."""
    def fail(error):
        path = draw(BLUE, "wrong " + SECRET_FILE)
        if error == "bad":
            Path(path).write_text("not a picture")
        with pytest.MonkeyPatch.context() as mp:
            if error == "big":
                mp.setattr(poe_custom_icon, "MAX_BYTES", 10)
            if error == "save":
                real = os.replace

                def replace(src, dst):
                    if "custom_" in str(dst):
                        raise PermissionError(str(dst))
                    real(src, dst)
                mp.setattr(os, "replace", replace)
            choose_picture(ui, fakes, path)
    return fail


@pytest.mark.parametrize("error", ["bad", "big", "save"])
@pytest.mark.parametrize("before", ["divine_orb", "custom"])
def test_error_is_shown_and_nothing_changes(ui, fakes, pch, draw, fail_with, before, error):
    settings(ui)
    if before == "custom":
        choose_picture(ui, fakes, draw(GREY))
    else:
        ui.pick_icon(before)
    path = Path(ui.custom_icon_path("normal"))
    old_file, old_images = path.read_bytes() if path.exists() else None, images(ui)
    old_settings = saved(pch)
    fail_with(error)
    assert hint(ui) == (tr("en", "set_img_" + error), ERR)
    assert (path.read_bytes() if path.exists() else None) == old_file
    assert saved(pch) == old_settings and ui.mode_icons["normal"] == before and images(ui) == old_images
    assert not list(path.parent.glob("*.tmp"))
    assert color_problems(ui.root) == ([], [])


def test_error_does_not_turn_pictures_on(ui, fail_with):
    settings(ui)
    ui.v_show_icons.set(False)
    ui.toggle_show_icons()
    fail_with("bad")
    assert ui.v_show_icons.get() is False and images(ui) == []


@pytest.mark.parametrize("action", ["picture", "icon", "reset", "mode", "language"])
def test_error_disappears(ui, fakes, draw, fail_with, action):
    settings(ui)
    fail_with("bad")
    assert hint(ui)[1] == ERR
    {"picture": lambda: choose_picture(ui, fakes, draw(GREY)), "icon": lambda: ui.pick_icon("divine_orb"),
     "reset": lambda: click(ui, ui.t("set_reset")), "mode": lambda: ui.set_settings_kind("map"),
     "language": lambda: ui.on_lang("de")}[action]()
    assert hint(ui) == (ui.t("set_hint"), DIM)


def test_picture_survives_restart_without_source(start_app, folder, fakes, pch, draw):
    a = start_app({**OLD_SETTINGS, "lang": "en"})
    a.open_settings()
    path = draw(GREY, fmt="BMP")
    fakes.picture = path
    a.choose_custom_icon()
    a.close()
    Path(path).unlink()
    data = saved(pch)
    assert data["mode_icons"] == {"normal": "custom", "map": "map_t16"} and data["show_icons"] is True
    assert SECRET_DIR not in str(data) and SECRET_FILE not in str(data)
    assert {k: data[k] for k in OLD_SETTINGS} == OLD_SETTINGS
    b = start_app(data)
    assert b.mode_icons == data["mode_icons"] and images(b)[0] == GREY
    b.open_settings()
    assert images(b) == [GREY] and "My picture" in texts(b)


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize("damage", ["missing", "empty", "text", "bomb", "folder"])
def test_lost_picture_shows_default_and_keeps_choice(ui, pch, logs, damage):
    path = Path(ui.custom_icon_path("normal"))
    path.parent.mkdir(exist_ok=True)
    if damage == "folder":
        path.mkdir()
    elif damage == "bomb":
        huge_png(path, 30_000, 30_000)
    elif damage != "missing":
        path.write_bytes(b"" if damage == "empty" else b"not a picture")
    try:
        ui.mode_icons["normal"] = CUSTOM_ICON
        ui.choose(None)
        assert shown_colors(ui) == [None, "exalted_orb", "map_t16"]
        settings(ui)
        assert shown_colors(ui) == ["exalted_orb"]
        ui.set_settings_kind("map")
        ui.pick_icon("vaal_orb")
        assert saved(pch)["mode_icons"] == {"normal": "custom", "map": "vaal_orb"}
        assert path.name not in "\n".join(logs) and str(path.parent) not in "\n".join(logs)
    finally:
        if damage == "folder":
            path.rmdir()


@pytest.mark.parametrize("how", ["reset", "icon"])
def test_leaving_custom_keeps_the_file(ui, fakes, pch, draw, how):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    if how == "reset":
        click(ui, ui.t("set_reset"))
    else:
        ui.pick_icon("divine_orb")
    name = "exalted_orb" if how == "reset" else "divine_orb"
    assert ui.mode_icons["normal"] == name == saved(pch)["mode_icons"]["normal"]
    assert shown_colors(ui) == [name] and "My picture" not in texts(ui)
    assert Path(ui.custom_icon_path("normal")).is_file()


def test_custom_is_set_only_through_the_dialog(ui):
    settings(ui)
    ui.pick_icon("custom")
    assert ui.mode_icons == DEFAULT_ICONS


def test_hover_returns_to_my_picture(ui, fakes, draw):
    grid = settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    pointer(grid, "divine_orb", "<Motion>")
    assert ICONS["divine_orb"] in texts(ui) and "My picture" not in texts(ui)
    grid.canvas.event_generate("<Leave>")
    ui.root.update()
    assert "My picture" in texts(ui) and ICONS["divine_orb"] not in texts(ui)


def test_my_picture_caption_is_translated(ui, fakes, draw):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    ui.on_lang("de")
    assert tr("de", "set_custom") in texts(ui) and images(ui) == [GREY]


@pytest.mark.parametrize("exists", [True, False], ids=["empty folder", "no folder"])
def test_works_without_bundled_icons(ui, folder, fakes, pch, draw, exists):
    for path in folder.glob("*.png"):
        path.unlink()
    if not exists:
        folder.rmdir()
    ui.choose(None)
    ui.open_settings()
    choose_picture(ui, fakes, draw(GREY))
    assert images(ui) == [GREY] and saved(pch)["mode_icons"]["normal"] == "custom"
    ui.set_settings_kind("map")
    assert images(ui) == []
    ui.v_show_icons.set(False)
    ui.toggle_show_icons()
    click(ui, ui.t("back"))
    assert images(ui) == []
    ui.open_settings()
    click(ui, ui.t("set_reset"))
    assert ui.mode_icons == DEFAULT_ICONS and ui.v_show_icons.get()


def test_path_is_computed_when_asked(ui, monkeypatch, tmp_path):
    monkeypatch.setattr(helper, "SETTINGS", str(tmp_path / "other" / "settings.json"))
    assert Path(ui.custom_icon_path("map")) == tmp_path / "other" / "custom_map.png"


def test_log_has_result_but_no_path(ui, fakes, logs, draw, fail_with):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    for error in ("bad", "big", "save"):
        before = len(logs)
        fail_with(error)
        assert any(error in line and "normal" in line for line in logs[before:]), error
    choose_picture(ui, fakes, SECRET_PATH)  # файла уже нет
    ui.choose(None)
    text = "\n".join(logs)
    assert [part for part in ("Secret", SECRET_FILE, "Users", "AppData", "source") if part in text] == []


# ================ галочка ================
def checkbox(a):
    found = [w for w in walk(a.root) if isinstance(w, ctk.CTkCheckBox) and w.cget("text") == a.t("set_show")]
    assert len(found) == 1
    return found[0]


def test_checkbox_hides_and_returns_pictures(ui, pch):
    settings(ui)
    box = checkbox(ui)
    assert box.get() and shown_colors(ui) == ["exalted_orb"]
    place = box.winfo_rooty()
    box.toggle()  # то же, что клик: меняет переменную и вызывает команду
    ui.root.update()
    assert shown_colors(ui) == [] and saved(pch)["show_icons"] is False
    assert checkbox(ui).winfo_rooty() == place, "галочка убежала из-под курсора"
    assert ui.icon_grid.selected == "exalted_orb"
    click(ui, ui.t("back"))
    assert shown_colors(ui) == [None], "должен остаться только логотип"
    for kind in ("ch_normal", "ch_map"):
        assert [w for w in walk(ui.root) if isinstance(w, ctk.CTkButton) and w.cget("text") == ui.t(kind)]
    ui.open_settings()
    assert not checkbox(ui).get()
    checkbox(ui).toggle()
    assert shown_colors(ui) == ["exalted_orb"] and saved(pch)["show_icons"] is True
    click(ui, ui.t("back"))
    assert shown_colors(ui) == [None, "exalted_orb", "map_t16"]


def test_checkbox_does_not_change_the_choice(ui, fakes, pch, draw):
    settings(ui)
    choose_picture(ui, fakes, draw(GREY))
    checkbox(ui).toggle()
    assert images(ui) == [] and "My picture" in texts(ui)
    assert saved(pch)["mode_icons"] == ui.mode_icons == {"normal": "custom", "map": "map_t16"}
    ui.set_settings_kind("map")
    ui.on_lang("de")
    assert images(ui) == [] and not checkbox(ui).get()
    checkbox(ui).toggle()
    ui.set_settings_kind("normal")
    assert images(ui) == [GREY]


@pytest.mark.parametrize("action", ["icon", "same icon", "picture", "reset"])
def test_choice_turns_pictures_on(ui, fakes, pch, draw, action):
    settings(ui)
    checkbox(ui).toggle()
    assert not ui.v_show_icons.get()
    {"icon": lambda: ui.pick_icon("divine_orb"), "same icon": lambda: ui.pick_icon("exalted_orb"),
     "picture": lambda: choose_picture(ui, fakes, draw(GREY)),
     "reset": lambda: click(ui, ui.t("set_reset"))}[action]()
    assert checkbox(ui).get() and ui.v_show_icons.get() and saved(pch)["show_icons"] is True
    assert len(images(ui)) == 1


def test_off_survives_restart(start_app, folder, pch):
    a = start_app({**OLD_SETTINGS, "lang": "en", "hotkey": "F7"})
    a.open_settings()
    checkbox(a).toggle()
    a.close()
    data = saved(pch)
    assert data["show_icons"] is False
    assert {k: data[k] for k in (*OLD_SETTINGS, "hotkey")} == {**OLD_SETTINGS, "hotkey": "F7"}
    b = start_app(data)
    assert not b.v_show_icons.get() and shown_colors(b) == [None]


@pytest.mark.parametrize("value", [None, 0, 1, "", "false", "no", [], {}, 0.0, True, "absent"], ids=repr)
def test_only_false_turns_pictures_off(start_app, folder, value):
    a = start_app({"lang": "en"} if value == "absent" else {"lang": "en", "show_icons": value})
    assert a.v_show_icons.get() is True and a.settings_data()["show_icons"] is True
    assert shown_colors(a) == [None, "exalted_orb", "map_t16"]


def test_real_file_dialog_is_never_opened(fakes):
    """Страховка: подменён и сам класс, через который tkinter показывает системные диалоги."""
    from tkinter import commondialog, filedialog
    assert filedialog.askopenfilename() == ""
    with pytest.raises(AssertionError):
        commondialog.Dialog().show()
    fakes.reset()


def test_exif_helper_is_used_on_real_pillow():
    """Проверка самих тестов: поворот 6 в этой версии Pillow означает то же, что в тестах выше."""
    im = halves((4, 2), RED, BLUE)
    im.getexif()[0x0112] = 6
    turned = ImageOps.exif_transpose(im)
    assert turned.size == (2, 4) and turned.getpixel((0, 0)) == RED


# ================ повреждённые метаданные и сбои ================
@pytest.mark.parametrize("fmt", ["PNG", "WEBP", "JPEG"])
def test_broken_exif_does_not_reject_a_good_picture(tmp_path, dest, fmt):
    source = tmp_path / "source.bin"
    Image.new("RGB", (60, 40), RED).save(source, fmt, exif=b"Exif\0\0garbage garbage")
    im = convert(source, dest)
    assert im.size == (60, 40) and near(center(im), RED)


def test_program_closed_while_dialog_was_open(ui, fakes, tmp_path, monkeypatch):
    source = tmp_path / "mine.png"
    Image.new("RGB", (60, 40), RED).save(source)
    settings(ui)
    before = dict(ui.mode_icons)

    def closed():
        raise helper.tk.TclError("application has been destroyed")

    def choose(**_options):
        monkeypatch.setattr(ui.root, "winfo_exists", closed)
        return str(source)

    monkeypatch.setattr("tkinter.filedialog.askopenfilename", choose)
    ui.choose_custom_icon()
    assert ui.mode_icons == before
    assert not os.path.exists(ui.custom_icon_path("normal"))
