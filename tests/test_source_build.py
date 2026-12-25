"""Запуск из исходников: базы и картинок игры в репозитории нет, версия видна в логе."""
import ast
import io
import re
import sys

import pytest
from conftest import ROOT, HiddenTop

import build_db
import poe_core

LANGUAGE = {"lang": "en"}


@pytest.fixture
def bare_app(pch, root, fakes, logs, monkeypatch, tmp_path):
    """Программа из чистой копии: без poe_mods_db.json и без assets/modes. Базы тестам не нужно."""
    real = pch.asset_path
    monkeypatch.setattr(pch, "load_db", lambda: None)
    monkeypatch.setattr(pch, "load_settings", lambda: dict(LANGUAGE))
    monkeypatch.setattr(pch, "asset_path",
                        lambda *parts: str(tmp_path.joinpath(*parts)) if parts[0] == "modes" else real(*parts))
    session_hotkeys, fakes.hotkeys = fakes.hotkeys, {}
    root.callback_errors.clear()
    top = HiddenTop(root)
    top.withdraw()
    app = pch.App(top)
    top.update()
    yield app
    app.sync_cfg = lambda: None  # останавливаем повтор по таймеру
    top.destroy()
    fakes.hotkeys = session_hotkeys
    fakes.reset()
    errors = list(root.callback_errors)
    root.callback_errors.clear()
    assert not errors, f"исключения в обработчиках tkinter: {[repr(e[1]) for e in errors]}"
    assert fakes.violations == []


def test_main_screen_and_settings_open_without_mode_pictures(bare_app):
    app = bare_app
    assert app.spam_kind is None and not app.settings_open
    assert app.mode_image("normal") is None and app.mode_image("map") is None
    app.open_settings()
    app.root.update()
    assert app.settings_open
    for kind in ("map", "normal"):
        app.set_settings_kind(kind)
        app.root.update()
        assert not app.icon_grid or not app.icon_grid.cells
    app.choose(None)
    app.root.update()
    assert not app.settings_open


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_modes_open_without_database(bare_app, kind):
    bare_app.choose(kind)
    bare_app.root.update()
    assert bare_app.spam_kind == kind


def test_version_is_written_to_the_log_on_start(bare_app, logs):
    assert re.fullmatch(r"\d+\.\d+\.\d+", poe_core.VERSION)
    started = [line for line in logs if "запуск" in line]
    assert len(started) == 1
    assert re.search(rf"(?<![\d.]){re.escape(poe_core.VERSION)}(?![\d.])", started[0]), started[0]


def test_build_db_messages_survive_a_western_console(monkeypatch, tmp_path):
    """В GitHub Actions вывод идёт в cp1252: сообщение не должно ронять сборку базы."""
    def download(_url, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")

    monkeypatch.setattr(build_db.urllib.request, "urlretrieve", download)
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert build_db.load(str(tmp_path), "mods.json") == {}


def test_build_db_prints_only_ascii():
    tree = ast.parse((ROOT / "build_db.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "print"]
    texts = [n.value for c in calls for n in ast.walk(c) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert len(calls) == 2 and all(t.isascii() for t in texts)
