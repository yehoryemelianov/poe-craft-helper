"""Иконка: файл цел, применяется к окну и попадает в сборку."""
import struct
from pathlib import Path

import pytest

import poe_craft_helper as helper

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "assets" / "icon.ico"


def test_icon_has_sizes_for_title_bar_and_taskbar():
    data = ICON.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 24, 32, 48, 256} <= sizes


def test_icon_is_applied_to_window(monkeypatch):
    calls = []

    class Root:
        def iconbitmap(self, bitmap=None, default=None):
            calls.append(Path(bitmap or default))

    taskbar = []
    monkeypatch.setattr(helper, "set_taskbar_icon", lambda root, path: taskbar.append(Path(path)))
    helper.set_app_icon(Root())
    assert calls == [ICON, ICON] and taskbar == [ICON]


def test_missing_icon_does_not_stop_the_app():
    class Root:
        def iconbitmap(self, bitmap=None, default=None):
            raise helper.tk.TclError("no icon")

    helper.set_app_icon(Root())


def test_logo_loads_and_survives_missing_file(monkeypatch):
    assert helper.load_logo(34).cget("size") == (34, 34)
    monkeypatch.setattr(helper, "icon_path", lambda: str(ROOT / "assets" / "нет.ico"))
    assert helper.load_logo(34) is None


def _logos(widget):
    found = []
    for child in widget.winfo_children():
        if isinstance(child, helper.ctk.CTkLabel) and child.cget("image"):
            found.append(child)
        found += _logos(child)
    return found


def test_images_only_on_main_screen(app):
    if not any((ROOT / "assets" / "modes").glob("*.png")):
        pytest.skip("в assets/modes нет картинок")
    app.choose(None)
    assert len(_logos(app.root)) == 3  # логотип и по иконке на режим
    for kind in ("normal", "map"):
        app.choose(kind)
        assert _logos(app.root) == []
    app.choose(None)
    app.open_settings()
    assert len(_logos(app.root)) == 1  # карточка выбранного режима, логотипа нет


def test_main_screen_works_without_images(app, monkeypatch):
    monkeypatch.setattr(helper, "asset_path", lambda *parts: str(ROOT / "нет" / parts[-1]))
    app.choose(None)
    assert _logos(app.root) == []


def test_build_script_bundles_icon():
    text = (ROOT / "build.ps1").read_text(encoding="utf-8")
    assert '--icon "$root\\assets\\icon.ico"' in text
    assert '--add-data "$root\\assets\\icon.ico;assets"' in text
    assert "$root\\assets\\modes;assets\\modes" in text
