"""Общая обвязка тестов: временный APPDATA, подмена всего, что трогает систему, один App на сессию.

Тесты не должны мешать работе за компьютером, поэтому настоящих хуков, нажатий, звука, диалогов и буфера
обмена здесь нет, а окно живёт далеко за пределами экрана и не забирает фокус.
"""
import colorsys
import io
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(prefix="poe_tests_", ignore_cleanup_errors=True)
os.environ["APPDATA"] = _TMP.name  # до импорта модулей проекта: пути к настройкам и логу считаются при импорте
sys.path.insert(0, str(ROOT))

import tkinter as tk

import customtkinter as ctk
import pytest

LANGS = ("en", "ru", "uk", "pt_BR", "de", "fr", "es", "th", "ja", "ko", "zh_CN")
LANG_NAMES = {"en": "English", "ru": "Русский", "uk": "Українська", "pt_BR": "Português (BR)",
              "de": "Deutsch", "fr": "Français", "es": "Español", "th": "ไทย", "ja": "日本語",
              "ko": "한국어", "zh_CN": "简体中文"}
SCREENS = (None, "normal", "map")
MIN_SIZE = "1120x760"
OFFSCREEN = "+-20000+-20000"


DB_FILE = ROOT / "poe_mods_db.json"  # собирается build_db.py, в репозитории её нет
SECRET_PATH = r"C:\Users\Secret Name\AppData\file"  # такого в логе быть не должно


def require_db():
    """Без базы тест пропускается, а на сервере (CI) падает: иначе проверка была бы зелёной впустую."""
    if DB_FILE.exists():
        return
    reason = "no poe_mods_db.json: run python build_db.py"
    if os.environ.get("CI"):
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


def pytest_collection_modifyitems(items):
    """Маркер gui у всего, чему нужно окно: на сервере GitHub эти тесты не запускаются."""
    for item in items:
        if "root" in getattr(item, "fixturenames", ()):
            item.add_marker("gui")


class SuppressedEvent(Exception):
    """pynput глушит событие исключением: заглушка ведёт себя так же."""


class FakeListener:
    """Слушатель мыши или клавиатуры, который ничего не слушает."""

    def __init__(self, on_click=None, win32_event_filter=None, **_kw):
        self.on_click, self.event_filter = on_click, win32_event_filter
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def suppress_event(self):
        raise SuppressedEvent


class FakeClock:
    """Стоит вместо модуля time: sleep мгновенный, но сдвигает часы и выполняет назначенные события."""

    def __init__(self, owner=None):
        self.owner = owner  # если задан, часы двигает только этот поток, остальные ждут по-настоящему
        self.now = 1000.0
        self.events = []  # (когда, что сделать)

    def __getattr__(self, name):  # strftime, localtime и прочее нужны потоку лога
        return getattr(time, name)

    def time(self):
        return self.now

    monotonic = perf_counter = time

    def at(self, delay, action):
        self.events.append((self.now + delay, action))

    def sleep(self, seconds):
        if self.owner not in (None, threading.current_thread()):
            time.sleep(min(seconds, 0.005))
            return
        end = self.now + max(seconds, 0)
        while due := [e for e in self.events if e[0] <= end]:
            event = min(due, key=lambda e: e[0])
            self.events.remove(event)
            self.now = max(self.now, event[0])
            event[1]()
        self.now = end


class FakeSystem:
    """Буфер обмена, хоткеи, звук и диалоги в памяти."""

    def __init__(self):
        self.hotkeys = {}        # хэндл -> (клавиша, обработчик)
        self.reset()

    def reset(self):
        self.clipboard = ""
        self.item_text = ""      # что «скопирует» игра
        self.copies = self.beeps = self.unhooks = 0
        self.questions = []
        self.answer = True
        self.calls = []          # ("add" | "remove", клавиша) в порядке вызова
        self.busy_keys = set()   # эти клавиши не регистрируются
        self.remove_error = None
        self.picture = ""        # что «выберет» человек в диалоге файла; "" - отмена
        self.dialogs = []        # с какими параметрами открывали диалог файла
        self.on_dialog = None    # что происходит, пока диалог открыт
        self.copy_ok = True      # что вернёт copy_item: False - Ctrl или Alt пропали во время копирования
        self.on_copy = None      # что происходит во время копирования, получает gap
        self.mods = (False, False)  # Alt и Shift, которые «держит» человек
        self.finishes = 0
        self.on_finish = None
        self.violations = []     # попытки настоящего ввода, даже если программа проглотила исключение

    def copy_item(self, gap=0.03):
        self.copies += 1
        if self.on_copy:
            self.on_copy(gap)
        self.clipboard = self.item_text
        return self.copy_ok

    def modifiers_held(self):
        return self.mods

    def start_modifier_watch(self):
        listener = FakeListener()
        listener.start()
        return listener

    def finish_copying(self, timeout=0.5):
        self.finishes += 1
        if self.on_finish:
            self.on_finish()

    def set_clipboard(self, text):
        self.clipboard = text

    def add_hotkey(self, key, callback, *_a, **_kw):
        self.calls.append(("add", key))
        if key in self.busy_keys:
            raise ValueError(f"cannot map {key}: {SECRET_PATH}")
        handle = object()
        self.hotkeys[handle] = (key, callback)
        return handle

    def remove_hotkey(self, handle):
        key, _ = self.hotkeys[handle]  # неизвестный хэндл -> KeyError, как в keyboard
        self.calls.append(("remove", key))
        if self.remove_error:
            raise self.remove_error
        del self.hotkeys[handle]

    def registered(self):
        return sorted(key for key, _ in self.hotkeys.values())

    def fire(self, key):
        """Глобальное нажатие: срабатывают все обработчики этой клавиши."""
        for name, callback in list(self.hotkeys.values()):
            if name == key:
                callback()

    def ask(self, _title, message, **_kw):
        self.questions.append(message)
        return self.answer

    def pick_file(self, **options):
        self.dialogs.append(options)
        if self.on_dialog:
            self.on_dialog()
        return self.picture

    def beep(self, *_a):
        self.beeps += 1

    def unhook(self):
        self.unhooks += 1
        self.hotkeys.clear()

    def forbid(self, name):
        def call(*_a, **_kw):
            self.violations.append(name)
            raise AssertionError(f"тест попытался использовать настоящий ввод: {name}")
        return call


@pytest.fixture(scope="session")
def fakes():
    """Подменяет системные функции ДО создания App и до конца сессии."""
    import winsound
    from tkinter import commondialog, filedialog, messagebox

    import keyboard
    import pyperclip
    from pynput import keyboard as pynput_keyboard
    from pynput import mouse

    import poe_core

    fake = FakeSystem()
    mp = pytest.MonkeyPatch()
    mp.setattr(keyboard, "add_hotkey", fake.add_hotkey)
    mp.setattr(keyboard, "remove_hotkey", fake.remove_hotkey)
    mp.setattr(keyboard, "unhook_all", fake.unhook)
    for name in ("hook", "hook_key", "on_press", "on_release", "on_press_key", "on_release_key", "block_key",
                 "remap_key", "remap_hotkey", "read_key", "read_hotkey", "read_event", "wait", "record",
                 "unhook", "unhook_all_hotkeys", "press", "release", "send", "press_and_release", "write"):
        mp.setattr(keyboard, name, fake.forbid(name))
    mp.setattr(mouse, "Listener", FakeListener)
    mp.setattr(mouse, "Controller", fake.forbid("mouse.Controller"))
    for name in ("Listener", "Controller"):
        mp.setattr(pynput_keyboard, name, fake.forbid(f"pynput.keyboard.{name}"))
    mp.setattr(winsound, "MessageBeep", fake.beep)
    mp.setattr(messagebox, "askyesno", fake.ask)
    mp.setattr(filedialog, "askopenfilename", fake.pick_file)
    for name in ("askopenfilenames", "askopenfile", "askopenfiles", "asksaveasfilename", "asksaveasfile",
                 "askdirectory"):
        mp.setattr(filedialog, name, fake.forbid(name))
    mp.setattr(commondialog.Dialog, "show", fake.forbid("Dialog.show"))  # через него идут все настоящие диалоги
    mp.setattr(pyperclip, "copy", fake.set_clipboard)
    mp.setattr(pyperclip, "paste", lambda: fake.clipboard)
    mp.setattr(os, "startfile", fake.forbid("startfile"), raising=False)
    replaced = ("copy_item", "start_modifier_watch", "modifiers_held", "finish_copying")
    fake.real = {name: getattr(poe_core, name) for name in (*replaced, "_key", "_is_down")}  # для test_modifiers
    for name in ("_key", "_is_down"):
        mp.setattr(poe_core, name, fake.forbid(name))
    import poe_craft_helper  # сначала импорт: иначе он забрал бы подмены вместо проверки имён контракта
    for name in replaced:
        for module in (poe_core, poe_craft_helper):
            mp.setattr(module, name, getattr(fake, name))
    yield fake
    mp.undo()


@pytest.fixture(scope="session")
def pch(fakes):
    """Модуль приложения с уже подменённой системой."""
    import poe_craft_helper
    return poe_craft_helper


class _Hidden:
    """Окно без рамки за пределами экрана; topmost и захват фокуса отключены."""

    def geometry(self, spec=None):
        if spec is None:
            return super().geometry()
        super().geometry(spec)
        self.tk.call("wm", "geometry", self._w, OFFSCREEN)
        return None

    def attributes(self, *args):
        return None if "-topmost" in args else super().attributes(*args)

    wm_attributes = attributes

    def focus_force(self):  # настоящий отнял бы фокус у игры
        self.focus_set()


class HiddenRoot(_Hidden, ctk.CTk):
    _deactivate_windows_window_header_manipulation = True


class HiddenTop(_Hidden, ctk.CTkToplevel):
    _deactivate_windows_window_header_manipulation = True


@pytest.fixture(scope="session")
def root(fakes):
    ctk.deactivate_automatic_dpi_awareness()
    ctk.set_widget_scaling(1)
    ctk.set_window_scaling(1)
    window = HiddenRoot()
    window.overrideredirect(True)  # такое окно Windows не активирует при показе
    window.callback_errors = []
    window.report_callback_exception = lambda *exc: window.callback_errors.append(exc)
    window.geometry(MIN_SIZE)
    yield window
    try:
        window.destroy()
    except tk.TclError:
        pass


@pytest.fixture(scope="session")
def session_app(root, pch, fakes):
    require_db()
    application = pch.App(root)
    # фоновый эталон при включении слежения тестам не нужен: проверяем его отдельно
    application.real_take_baseline = application.take_baseline
    application.take_baseline = lambda: None
    root.geometry(MIN_SIZE)
    root.update()
    return application


@pytest.fixture
def app(session_app, root, fakes):
    """Тот же App, приведённый к исходному состоянию: English, экран предметов, целей нет."""
    yield from clean_app(session_app, root, fakes, "normal")


@pytest.fixture
def main_app(session_app, root, fakes):
    """То же состояние, но на главном экране: без долгой постройки экрана предметов."""
    yield from clean_app(session_app, root, fakes, None)


def drop_custom_pictures():
    import poe_craft_helper
    for path in Path(poe_craft_helper.SETTINGS).parent.glob("custom_*.png*"):
        path.unlink()


def clean_app(a, root, fakes, kind):
    from poe_icons import DEFAULT_ICONS
    from poe_theme import DIM
    from poe_ui import set_ui_lang

    fakes.reset()
    a.stop_capture()
    if a.active:
        a.toggle()
    if a.hotkey != "F6":
        a.set_hotkey("F6")
    fakes.reset()
    assert (a.hotkey, fakes.registered()) == ("F6", ["F6", "F9"])
    ready = kind == a.spam_kind == "normal" and a.lang == "en" and a.v_base.get().startswith("Coral Ring")
    a.spam_kind = None  # пока экран «закрыт», смена переменных не перерисовывает списки
    a.locked = a.busy = a.swallowed = False
    a.last_text, a.last_pos, a.rolls = "", None, 0
    a.unresolved, a.click_mods = False, (False, False)
    a.targets, a.target_rules = [], []
    a.speed_key, a.logic_key = "fast", "any"
    a.map_banned, a.map_custom = [], []
    a.mode_icons, a.settings_kind = dict(DEFAULT_ICONS), "normal"
    a.v_show_icons.set(True)
    drop_custom_pictures()
    a.settings_open = False  # сам экран, если открыт, закроет choose ниже
    a.collapsed.clear()
    a.inf_order = []
    for var in a.v_inf.values():
        var.set(False)
    a.v_mode.set("any")
    a.v_sound.set(True)
    a.v_poe_only.set(True)
    a.v_ilvl.set(83)
    a.v_attr.set("all")
    a.v_tab.set("Prefixes")
    for var in (a.v_text, a.v_search, a.v_map_search, a.v_map_custom, *a.v_mins.values()):
        var.set("")
    a.v_cat.set("Jewellery")
    a.v_cls.set("Ring")
    a.base_list, a.v_base_name = [], "Coral Ring"
    set_ui_lang("en")
    if ready:  # окно уже то, что нужно: обновляем только содержимое, без перестройки
        a.spam_kind = "normal"
        a.base_list = list(a.class_bases)
        a.set_ilvl_entry(83)
        a.sl.set(83)
        a.seg_speed.set(a.t("fast"))
        a.seg_logic.set(a.t("logic_any"))
        a.style_start_button()
        a.refresh_mods(keep_sel=False)
        a.refresh_target_list()
        a.set_status_key("st_off", DIM)
        a.update_target()
    else:
        a.lang = "en"
        a.choose(kind)
    root.update()
    root.callback_errors.clear()
    yield a
    errors = list(root.callback_errors)
    root.callback_errors.clear()
    assert not errors, f"исключения в обработчиках tkinter: {[repr(e[1]) for e in errors]}"
    assert fakes.violations == []


@pytest.fixture
def start_app(pch, session_app, root, fakes):
    """Второй App на скрытом окне: запуск программы с заданным settings.json и своим набором хоткеев."""
    import poe_ui
    made = []
    session_hotkeys = fakes.hotkeys
    fakes.reset()
    drop_custom_pictures()

    def start(settings):
        os.makedirs(os.path.dirname(pch.SETTINGS), exist_ok=True)
        with open(pch.SETTINGS, "w", encoding="utf-8") as f:
            f.write(settings if isinstance(settings, str) else json.dumps(settings))
        fakes.hotkeys = {}
        top = HiddenTop(root)
        top.withdraw()
        a = pch.App(top)
        a.take_baseline = lambda: None
        made.append(a)
        return a

    yield start
    for a in made:
        a.sync_cfg = lambda: None  # останавливаем повтор по таймеру
        if a.root.winfo_exists():
            a.root.destroy()
    fakes.hotkeys = session_hotkeys
    fakes.reset()
    poe_ui.set_ui_lang(session_app.lang)


@pytest.fixture
def logs(pch, monkeypatch):
    """Все записи в лог за время теста."""
    import poe_core
    import poe_maps_ui
    import poe_settings_ui

    lines = []
    for module in (pch, poe_core, poe_maps_ui, poe_settings_ui):
        if module is not poe_settings_ui or hasattr(module, "log"):  # экран настроек в лог может и не писать
            monkeypatch.setattr(module, "log", lines.append)
    return lines


# ---------------- картинки режимов ----------------
def color_of(name):
    """Свой цвет у каждой нарисованной иконки: по нему видно, что показано."""
    from poe_icons import ICONS
    hue = list(ICONS).index(name) / len(ICONS)
    return tuple(round(255 * c) for c in colorsys.hsv_to_rgb(hue, 1, 1))


@pytest.fixture(scope="session")
def pictures():
    from PIL import Image

    from poe_icons import ICONS
    result = {}
    for name in ICONS:
        buffer = io.BytesIO()
        Image.new("RGBA", (78, 78), (*color_of(name), 255)).save(buffer, "PNG")
        result[name] = buffer.getvalue()
    return result


def modes_folder(tmp_path, monkeypatch, pictures):
    """Временная папка вместо assets/modes: настоящие картинки тестам не нужны."""
    import poe_craft_helper as helper
    modes = tmp_path / "modes"
    modes.mkdir()
    for name, data in pictures.items():
        (modes / f"{name}.png").write_bytes(data)
    real = helper.asset_path
    monkeypatch.setattr(helper, "asset_path",
                        lambda *parts: str(tmp_path.joinpath(*parts)) if parts[0] == "modes" else real(*parts))
    return modes


@pytest.fixture
def folder(tmp_path, monkeypatch, pictures):
    """Папка со всеми картинками; файл тестов может подменить её меньшей."""
    return modes_folder(tmp_path, monkeypatch, pictures)


@pytest.fixture
def ui(main_app, folder):
    """Главный экран с временными картинками и пустым кэшем."""
    app = main_app
    app.icon_cache.clear()
    app.choose(None)
    yield app
    app.root.geometry(MIN_SIZE)
    app.choose(None)
    app.icon_cache.clear()  # другим тестам нужны настоящие картинки


def saved(pch):
    with open(pch.SETTINGS, encoding="utf-8") as f:
        return json.load(f)


def switch(a, lang, kind="normal", size=None):
    """Открывает нужный экран на нужном языке за одну перестройку, если это возможно."""
    if a.spam_kind != kind or a.settings_open:  # на экране настроек spam_kind тоже None
        a.choose(kind)
    if a.lang != lang:
        a.on_lang(lang)
    if size:
        a.root.geometry(size)
    a.root.update()


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def click(a, text):
    """Нажимает кнопку с точно таким текстом (через её команду, без мыши)."""
    found = [w for w in walk(a.root) if isinstance(w, ctk.CTkButton) and w.cget("text") == text]
    assert len(found) == 1, f"кнопок с текстом {text!r}: {len(found)}"
    found[0].invoke()


def pick_mod(a, needle, tier=0):
    """Выбирает мод и тир так же, как клик по спискам."""
    row = next(i for i, (kind, key) in enumerate(a.rows)
               if kind == "mod" and needle in a.all_groups[key]["mods"][0]["text"])
    a.lb_mods.selection_set(row)
    a.on_mod()
    a.lb_tiers.selection_set(tier)
    a.on_tier()


def swallowed(a, msg):
    """Проглотил ли фильтр мыши событие msg."""
    try:
        a.mouse_filter(msg, None)
    except SuppressedEvent:
        return True
    return False


def key_event(keysym, widget=None):
    return SimpleNamespace(keysym=keysym, widget=widget)
