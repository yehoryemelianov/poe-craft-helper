"""Своя клавиша слежения: список, захват, регистрация, настройки. Плюс скарабы и содержимое лога."""
import ast
import json
import os
import tkinter as tk
from pathlib import Path

import customtkinter as ctk
import pytest
from conftest import (
    LANGS,
    ROOT,
    SECRET_PATH,
    click,
    key_event,
    saved,
    swallowed,
    switch,
    walk,
)

import poe_craft_helper as helper
import poe_hotkeys as hk
import poe_maps as maps
from poe_i18n import tr
from poe_theme import CARD2, ERR, SEL_BG, WARN

ALLOWED = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F11", "F12")
DENIED = ["F8", "F9", "F10", *(f"F{n}" for n in range(13, 25)), "F0", "a", "c", "1", "space", "Return", "Tab",
          "Control_L", "Alt_L", "Shift_L", "Home", "Insert", "Up", "KP_1", "Cyrillic_ef", "Cyrillic_a", "??"]


# ---------------- список клавиш ----------------
def test_contract_constants():
    assert (hk.DEFAULT_HOTKEY, hk.UNLOCK_HOTKEY) == ("F6", "F9")
    assert hk.ALLOWED_HOTKEYS == ALLOWED
    assert hk.ALLOWED_TEXT == "F1-F7, F11, F12"


@pytest.mark.parametrize("key", ALLOWED)
def test_allowed_key_is_normalized(key):
    for value in (key, key.lower(), f"  {key.lower()}\t"):
        assert hk.normalize_hotkey(value) == key
        assert hk.initial_hotkey(value) == key


@pytest.mark.parametrize("value", [*DENIED, "Escape", "", " ", "F", "F 7", "F07", "F6F7", "ctrl+f7", "F6, F9", "А6",
                                   "\u06f6", None, 0, 6, 1.5, True, [], ["F7"], {}, {"F7": 1}, b"F7"], ids=ascii)
def test_garbage_and_denied_keys(value):
    assert hk.normalize_hotkey(value) is None
    assert hk.initial_hotkey(value) == "F6"


def test_module_has_no_gui_or_hook_imports():
    tree = ast.parse((ROOT / "poe_hotkeys.py").read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {n for n in names if n and n.split(".")[0] in ("tkinter", "customtkinter", "keyboard", "poe_core")}


# ---------------- помощники ----------------
def press(a, key):
    return a.on_capture_press(key_event(key, a.root))


def release(a, key):
    return a.on_capture_release(key_event(key, a.root))


def fire(a, fakes, key):
    """Глобальное нажатие в игре; возвращает, включено ли слежение."""
    fakes.fire(key)
    a.root.update()
    return a.active


def status(a):
    return a.status.cget("text"), a.status.cget("text_color")


def assert_cancelled(a, fakes, before=None):
    """Захвата нет, клавиша прежняя, поздние события захвата ничего не меняют."""
    assert not a.capturing
    assert a.hk_btn.cget("fg_color") == CARD2
    if before:
        assert status(a) == before
    press(a, "F7")
    release(a, "F7")
    assert (a.hotkey, fakes.registered(), fakes.calls) == ("F6", ["F6", "F9"], [])


@pytest.fixture
def ready(app):
    """Есть цель, поэтому клавиша слежения действительно может его включить."""
    app.v_text.set("life")
    return app


@pytest.fixture(autouse=True)
def other_window_active(monkeypatch):
    """Событие FocusOut в тестах означает настоящий уход в другое окно."""
    monkeypatch.setattr(helper.App, "window_has_focus", lambda self: False)


@pytest.fixture
def capture(ready):
    ready.hk_btn.invoke()
    assert ready.capturing
    return ready


# ---------------- захват ----------------
@pytest.mark.parametrize("screen", ["normal", "map"])
def test_capture_start_shows_prompt(app, screen):
    switch(app, "en", screen)
    app.hk_btn.invoke()
    assert app.capturing
    assert status(app) == (app.t("hk_press", keys=hk.ALLOWED_TEXT), WARN)
    assert app.hk_btn.cget("fg_color") == SEL_BG


def test_capture_moves_focus_to_window(ready, root, monkeypatch):
    """Без этого клавиша ушла бы в поле ввода."""
    calls = []
    monkeypatch.setattr(root, "focus_set", lambda: calls.append(1))
    ready.start_capture()
    assert calls == [1]


def test_late_focus_event_after_fast_click_does_not_cancel(capture, monkeypatch):
    """Событие от нажатия приходит после начала захвата, хотя фокус окно не теряло."""
    monkeypatch.setattr(capture, "window_has_focus", lambda: True)
    capture.on_capture_focus_out(key_event(None, capture.root))
    assert capture.capturing
    monkeypatch.setattr(capture, "window_has_focus", lambda: False)
    capture.on_capture_focus_out(key_event(None, capture.root))
    assert not capture.capturing


@pytest.mark.parametrize("key", ALLOWED)
def test_choose_key(capture, fakes, key):
    before = "Off"
    assert press(capture, key) == "break"
    assert capture.capturing and capture.hotkey == "F6" and fakes.calls == []  # регистрация только на отпускании
    assert release(capture, key) == "break"
    assert not capture.capturing and capture.hotkey == key
    assert fakes.calls == ([] if key == "F6" else [("add", key), ("remove", "F6")])
    assert fakes.registered() == sorted([key, "F9"])
    assert capture.status.cget("text") == before and capture.hk_btn.cget("fg_color") == CARD2
    assert not capture.active
    assert fire(capture, fakes, key)
    assert not fire(capture, fakes, key)


def test_new_key_works_and_old_one_does_not(capture, fakes):
    press(capture, "F7")
    release(capture, "F7")
    assert not fire(capture, fakes, "F6")
    assert fire(capture, fakes, "F7")


def test_holding_new_key_registers_once_and_does_not_start(capture, fakes):
    for _ in range(30):  # автоповтор удержанной клавиши
        press(capture, "F7")
        assert not fire(capture, fakes, "F7")
    assert fakes.calls == [] and capture.capturing
    release(capture, "F7")
    capture.root.update()
    assert fakes.calls == [("add", "F7"), ("remove", "F6")] and not capture.active


def test_old_key_does_not_start_tracking_during_capture(capture, fakes):
    assert not fire(capture, fakes, "F6")
    assert capture.capturing
    capture.stop_capture()
    assert fire(capture, fakes, "F6")


@pytest.mark.parametrize("key", DENIED)
def test_denied_key_keeps_capture(capture, fakes, key):
    assert press(capture, key) == "break"
    assert status(capture) == (capture.t("hk_denied", keys=hk.ALLOWED_TEXT), ERR)
    release(capture, key)
    assert capture.capturing and capture.hotkey == "F6" and fakes.calls == []
    press(capture, "F7")
    release(capture, "F7")
    assert capture.hotkey == "F7"


def test_denied_key_forgets_pressed_one(capture, fakes):
    press(capture, "F7")
    press(capture, "a")
    release(capture, "F7")
    assert capture.capturing and capture.hotkey == "F6" and fakes.calls == []


def test_release_without_press_is_ignored(capture, fakes):
    release(capture, "F7")  # клавишу зажали ещё до начала захвата
    press(capture, "F5")
    release(capture, "F7")
    assert capture.capturing and capture.hotkey == "F6" and fakes.calls == []
    release(capture, "F5")
    assert capture.hotkey == "F5"


def test_shift_with_key_sets_plain_key(capture, fakes):
    press(capture, "Shift_L")
    press(capture, "F7")
    release(capture, "F7")
    release(capture, "Shift_L")
    assert capture.hotkey == "F7" and fakes.registered() == ["F7", "F9"]


# ---------------- отмена ----------------
def _esc(a):
    assert press(a, "Escape") == "break"
    release(a, "Escape")


CANCELS = {
    "esc": _esc,
    "esc после нажатой": lambda a: (press(a, "F7"), _esc(a)),
    "повторный клик": lambda a: a.hk_btn.invoke(),
    "клик мимо": lambda a: a.on_capture_click(key_event(None, a.status)),
    "потеря фокуса": lambda a: a.on_capture_focus_out(key_event(None, a.root)),
}


@pytest.mark.parametrize("cancel", CANCELS.values(), ids=CANCELS)
def test_cancel_restores_status_and_key(ready, fakes, cancel):
    ready.set_status_key("not_copied", WARN)
    before = status(ready)
    ready.hk_btn.invoke()
    assert status(ready) != before
    cancel(ready)
    assert_cancelled(ready, fakes, before)
    assert fire(ready, fakes, "F6")


def test_cancel_after_denied_key_restores_status(capture, fakes):
    press(capture, "a")
    _esc(capture)
    assert_cancelled(capture, fakes)
    assert capture.status.cget("text") == capture.t("st_off")


def test_focus_change_inside_window_does_not_cancel(capture):
    for widget in (capture.e_ilvl, capture.e_ilvl._entry, capture.lb_mods):
        capture.on_capture_focus_out(key_event(None, widget))
        assert capture.capturing


def test_click_on_key_button_itself_does_not_cancel(capture):
    for widget in walk(capture.hk_btn):
        capture.on_capture_click(key_event(None, widget))
        assert capture.capturing


def test_stop_capture_twice_keeps_newer_status(capture):
    capture.stop_capture()
    capture.set_status_key("need_target", ERR)
    capture.stop_capture()
    assert capture.status.cget("text") == capture.t("need_target")


@pytest.mark.parametrize("action", [
    lambda a: a.choose("map"), lambda a: a.choose(None), lambda a: a.choose("normal"),
    lambda a: click(a, a.t("back")), lambda a: a.on_lang("de"), lambda a: a.on_lang("en")],
    ids=["карты", "выбор", "предметы", "назад", "немецкий", "тот же язык"])
def test_screen_or_language_change_cancels(capture, fakes, action):
    action(capture)
    capture.root.update()
    assert not capture.capturing
    if capture.spam_kind:
        assert_cancelled(capture, fakes, (capture.t("st_off"), capture.status.cget("text_color")))
    else:
        press(capture, "F7")
        release(capture, "F7")
    assert capture.hotkey == "F6" and fakes.calls == []


@pytest.mark.parametrize("answer", [True, False])
def test_reset_cancels(capture, fakes, answer):
    fakes.answer = answer
    click(capture, capture.t("reset_all"))
    assert len(fakes.questions) == 1
    assert_cancelled(capture, fakes, (capture.t("st_off"), capture.status.cget("text_color")))


def test_start_button_cancels_and_starts(capture, fakes):
    capture.btn.invoke()
    assert capture.active and capture.status.cget("text") == capture.t("st_on")
    assert_cancelled(capture, fakes)


def test_events_outside_capture_do_nothing(ready, fakes):
    before = status(ready)
    for handler in (ready.on_capture_press, ready.on_capture_release):
        for key in ("F7", "Escape", "a"):
            assert handler(key_event(key, ready.root)) is None  # не "break": поля ввода должны работать
    ready.on_capture_focus_out(key_event(None, ready.root))
    ready.on_capture_click(key_event(None, ready.status))
    ready.stop_capture()
    assert_cancelled(ready, fakes, before)


# ---------------- привязки окна ----------------
def tk_event(root, sequence, keysym="??"):
    """Выполняет привязку окна так, как это сделал бы Tk: без нажатий и без фокуса."""
    script = root.bind(sequence)
    assert script, f"нет привязки {sequence}"
    kind = {"<KeyPress>": "2", "<KeyRelease>": "3", "<FocusOut>": "10"}[sequence]
    for field, value in (("%W", str(root)), ("%K", keysym), ("%T", kind)):
        script = script.replace(field, value)
    for field in "#bfhkstwxyAENXYD":
        script = script.replace("%" + field, "0")
    root.tk.call("catch", script)


def test_window_bindings_reach_capture(capture, root, fakes):
    tk_event(root, "<KeyPress>", "F7")
    assert fakes.calls == []
    tk_event(root, "<KeyRelease>", "F7")
    assert capture.hotkey == "F7" and not capture.capturing
    capture.hk_btn.invoke()
    tk_event(root, "<FocusOut>")
    assert not capture.capturing and capture.hotkey == "F7"


@pytest.mark.parametrize("where", ["status", "lb_mods", "lb_tiers", "lb_targets"])
def test_click_anywhere_in_window_cancels(capture, root, fakes, where):
    widget = getattr(capture, where)
    getattr(widget, "_label", widget).event_generate("<Button-1>", x=3, y=3)
    root.update()
    assert_cancelled(capture, fakes)


def _mouse_click(root, button):
    """Клик как от мыши: между нажатием и отпусканием окно успевает обработать смену фокуса."""
    canvas = button._canvas
    canvas.event_generate("<Enter>")  # кнопка принимает отпускание, только если курсор над ней
    canvas.event_generate("<Button-1>", x=5, y=5)
    root.update()
    canvas.event_generate("<ButtonRelease-1>", x=5, y=5)
    root.update()


def test_mouse_click_on_key_button_starts_capture(ready, root):
    _mouse_click(root, ready.hk_btn)
    assert ready.capturing


def test_second_mouse_click_on_key_button_cancels(ready, root, fakes):
    _mouse_click(root, ready.hk_btn)
    _mouse_click(root, ready.hk_btn)
    assert_cancelled(ready, fakes)


# ---------------- регистрация ----------------
def test_same_key_is_not_registered_again(ready, fakes):
    assert ready.set_hotkey("F6") is True
    assert fakes.calls == []


def test_failed_registration_keeps_old_key(capture, fakes, logs):
    fakes.busy_keys = {"F7"}
    press(capture, "F7")
    release(capture, "F7")
    assert not capture.capturing and capture.hotkey == "F6"
    assert fakes.calls == [("add", "F7")] and fakes.registered() == ["F6", "F9"]
    assert status(capture) == (capture.t("hk_failed", key="F7", old="F6"), ERR)
    assert "F6" in capture.btn.cget("text") and "F6" in capture.hk_btn.cget("text")
    assert fire(capture, fakes, "F6")
    capture.toggle()
    fakes.busy_keys = set()
    assert capture.set_hotkey("F7") is True  # прежний хэндл цел и снимается
    assert fakes.registered() == ["F7", "F9"]
    assert SECRET_PATH not in "\n".join(logs) and "Secret Name" not in "\n".join(logs)


def test_failed_removal_leaves_old_key_harmless(ready, fakes, logs):
    fakes.remove_error = KeyError(SECRET_PATH)
    assert ready.set_hotkey("F7") is True
    assert ready.hotkey == "F7" and fakes.registered() == ["F6", "F7", "F9"]
    assert not fire(ready, fakes, "F6")
    assert fire(ready, fakes, "F7")
    assert any("KeyError" in line for line in logs)
    assert "Secret Name" not in "\n".join(logs)
    fakes.remove_error = None  # убрать застрявшую клавишу, чтобы не мешала следующим тестам
    stale = next(h for h, (key, _) in fakes.hotkeys.items() if key == "F6")
    fakes.remove_hotkey(stale)


def test_return_to_key_that_was_not_removed_toggles_once(start_app, fakes):
    a = start_app({"lang": "en"})
    a.choose("normal")
    a.v_text.set("life")
    fakes.remove_error = KeyError("F6")
    assert a.set_hotkey("F7")
    fakes.remove_error = None
    assert a.set_hotkey("F6") and a.hotkey == "F6"
    toggles = []
    toggle = a.toggle
    a.toggle = lambda: (toggles.append(1), toggle())
    assert fire(a, fakes, "F6") and len(toggles) == 1
    assert not fire(a, fakes, "F6") and len(toggles) == 2
    assert not fire(a, fakes, "F7")


def test_global_keys_act_only_in_window_thread(ready, fakes, root):
    """Обработчик зовёт чужой поток: он лишь ставит задачу окну, а состояние меняет цикл tkinter."""
    fakes.fire("F6")
    assert not ready.active
    root.update()
    assert ready.active
    ready.locked = True
    fakes.fire("F9")
    assert ready.locked
    root.update()
    assert not ready.locked and ready.active


def test_f9_survives_every_change(ready, fakes, pch, monkeypatch):
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: True)
    f9 = [h for h, (key, _) in fakes.hotkeys.items() if key == "F9"]
    for key in (*ALLOWED, "F6"):
        assert ready.set_hotkey(key)
        assert [h for h, (name, _) in fakes.hotkeys.items() if name == "F9"] == f9
        assert fire(ready, fakes, key)
        ready.locked = True
        assert swallowed(ready, 0x201) and swallowed(ready, 0x202)
        assert fire(ready, fakes, "F9") and not ready.locked
        assert not swallowed(ready, 0x201)
        assert not fire(ready, fakes, key)
    assert fakes.unhooks == 0


def test_f9_unlocks_during_capture_and_is_not_assigned(capture, fakes):
    capture.locked = True
    fire(capture, fakes, "F9")
    press(capture, "F9")
    release(capture, "F9")
    assert not capture.locked and capture.capturing and capture.hotkey == "F6"


def test_key_button_is_disabled_while_tracking(ready, fakes):
    ready.toggle()
    assert ready.hk_btn.cget("state") == "disabled"
    ready.hk_btn.invoke()
    ready.start_capture()
    assert ready.active and not ready.capturing
    assert_cancelled(ready, fakes, (ready.t("st_on"), ready.status.cget("text_color")))
    switch(ready, "ja")
    assert ready.active and ready.hk_btn.cget("state") == "disabled"
    ready.toggle()
    assert ready.hk_btn.cget("state") == "normal"
    ready.hk_btn.invoke()
    assert ready.capturing


# ---------------- надписи ----------------
@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("screen, hint", [("normal", "hint_bottom"), ("map", "map_hint_bottom")])
def test_all_texts_show_current_key(session_app, code, screen, hint):
    app = session_app
    app.stop_capture()
    switch(app, code, screen)
    for key in ("F12", "F7"):
        assert app.set_hotkey(key)
        for active, name in ((False, "start_btn"), (True, "stop_btn")):
            app.active = active
            app.style_start_button()
            assert app.btn.cget("text") == tr(code, name, key=key)
            assert key in app.btn.cget("text")
        app.active = False
        app.style_start_button()
        assert app.hk_btn.cget("text") == tr(code, "hk_btn", key=key) and key in app.hk_btn.cget("text")
        assert app.lb_bottom_hint.cget("text") == tr(code, hint, key=key)
        shown = [str(w.cget("text")) for w in walk(app.root) if w.winfo_class() == "Label"]
        assert [t for t in shown if "F6" in t or "{" in t] == []
        assert any("F9" in t for t in shown)


def test_key_survives_rebuild(app):
    app.set_hotkey("F11")
    button = app.hk_btn
    switch(app, "de", "map")
    assert app.hk_btn is not button and "F11" in app.hk_btn.cget("text")
    assert "F11" in app.btn.cget("text") and "F11" in app.lb_bottom_hint.cget("text")


# ---------------- настройки ----------------
@pytest.mark.parametrize("value, expected", [("F7", "F7"), (" f7 ", "F7"), ("f12", "F12"), ("F9", "F6"),
                                             ("ctrl+f7", "F6"), ("", "F6"), (None, "F6"), (7, "F6"),
                                             (["F7"], "F6"), ({"key": "F7"}, "F6")], ids=repr)
def test_hotkey_from_settings(start_app, pch, fakes, value, expected):
    a = start_app({"lang": "en", "hotkey": value})
    assert a.hotkey == expected and fakes.registered() == sorted([expected, "F9"])
    a.close()
    assert saved(pch)["hotkey"] == expected
    assert fakes.unhooks == 1


@pytest.mark.parametrize("settings", [{"lang": "en"}, "", "не json", '{"hotkey": "F7"'], ids=repr)
def test_missing_or_broken_settings_use_f6(start_app, fakes, settings):
    assert start_app(settings).hotkey == "F6"
    assert fakes.registered() == ["F6", "F9"]


def test_changed_key_is_saved_on_close_and_works_after_restart(start_app, pch, fakes):
    a = start_app({"lang": "en"})
    a.choose("normal")
    a.hk_btn.invoke()
    press(a, "F11")
    release(a, "F11")
    assert a.hotkey == "F11" and "hotkey" not in saved(pch)
    a.close()
    with open(pch.SETTINGS, encoding="utf-8") as f:
        b = start_app(f.read())
    b.choose("normal")
    b.v_text.set("life")
    assert "F11" in b.btn.cget("text")
    assert not fire(b, fakes, "F6") and fire(b, fakes, "F11")


def test_close_during_capture_keeps_old_key(start_app, pch, fakes):
    a = start_app({"lang": "en", "hotkey": "F5"})
    a.choose("normal")
    a.hk_btn.invoke()
    press(a, "F7")
    a.close()
    assert not a.capturing and saved(pch)["hotkey"] == "F5"
    assert fakes.registered() == [] and ("add", "F7") not in fakes.calls


def test_saved_key_that_cannot_be_registered_falls_back_to_f6(start_app, fakes, logs):
    fakes.busy_keys = {"F7"}
    a = start_app({"lang": "en", "hotkey": "F7"})
    assert a.hotkey == "F6" and fakes.registered() == ["F6", "F9"]
    a.choose("normal")
    a.v_text.set("life")
    assert "F6" in a.hk_btn.cget("text") and fire(a, fakes, "F6")
    assert "Secret Name" not in "\n".join(logs)


@pytest.mark.parametrize("stored, busy", [("F7", {"F6", "F7"}), ("F6", {"F6"})], ids=["F7 и F6", "только F6"])
def test_app_starts_when_no_key_can_be_registered(start_app, fakes, logs, stored, busy):
    fakes.busy_keys = set(busy)
    a = start_app({"lang": "en", "hotkey": stored})
    assert a._hk_track is None and fakes.registered() == ["F9"]
    a.choose("normal")
    a.v_text.set("life")
    a.btn.invoke()
    assert a.active
    a.locked = True
    assert fire(a, fakes, "F9") and not a.locked
    a.btn.invoke()
    assert not a.active
    fakes.busy_keys = set()
    assert a.set_hotkey("F6") is True
    assert a.hotkey == "F6" and a._hk_track is not None and fakes.registered() == ["F6", "F9"]
    assert fire(a, fakes, "F6")
    assert "Secret Name" not in "\n".join(logs)


# ---------------- скарабы ----------------
SCARAB_LINE = "20% more Scarabs found in Area"


def test_old_scarab_minimum_is_dropped(start_app, pch):
    a = start_app({"lang": "en", "map": {"mins": {"scarabs": 25}}})
    a.choose("map")
    a.root.update()
    assert "scarabs" not in a.v_mins and a.map_mins() == {} and a.map_has_filter() is False
    assert a.lb_target.cget("text") == a.t("map_need_filter")
    shown = [str(w.cget("text")) for w in walk(a.root) if w.winfo_class() == "Label"]
    assert "Item Quantity" in shown and not [t for t in shown if "scarab" in t.lower()]
    a.toggle()
    assert not a.active
    a.close()
    assert "scarab" not in json.dumps(saved(pch)["map"]["mins"])


def test_other_minimums_survive_next_to_scarabs(start_app, pch):
    a = start_app({"lang": "en", "map": {"mins": {"scarabs": 25, "quantity": 80}}})
    assert a.map_mins() == {"quantity": 80}
    a.close()
    assert saved(pch)["map"]["mins"] == {"quantity": 80}


def a_map(line, extra=""):
    return ("Item Class: Maps\nRarity: Rare\nDoom Pit\nStrand Map\n--------\nMap Tier: 16\n"
            f"Item Quantity: +90% (augmented)\n{extra}--------\nItem Level: 83\n--------\n"
            f'{{ Prefix Modifier "Old" (Tier: 1) }}\n{line}\n')


def test_scarab_property_is_gone():
    assert [key for key, _ in maps.PROPS] == ["quantity", "rarity", "packsize", "maps", "currency"]
    text = a_map(SCARAB_LINE, "More Scarabs: +20% (augmented)\nMore Maps: +15% (augmented)\n")
    props = maps.parse_props(text)
    assert props == {"quantity": 90, "maps": 15}
    assert maps.props_summary(props) == "Q 90% · Maps 15%"


@pytest.mark.parametrize("line, code", [(SCARAB_LINE, "map_ok"), ("Something never seen before", "map_ok_unknown")])
def test_scarab_line_is_not_unknown(line, code):
    ok, got, data = maps.check_map(a_map(line), set(), [], {"scarabs": 99}, set())
    assert (ok, got) == (True, code), data


# ---------------- лог ----------------
FOREIGN = ["password: hunter2", "https://bank.example/?token=hunter2", "x Item Class: hunter2",
           "Привет, hunter2\nRarity: Rare", '{ "password": "hunter2" }',
           '{ Prefix Modifier "hunter2" }\nhunter2 to maximum Life',
           'note hunter2\nItem Class: Maps\nRarity: Rare\n--------\n{ Prefix Modifier "hunter2" }\nhunter2 to Life']
ITEM = 'Item Class: Rings\nRarity: Magic\nCoral Ring\n--------\n{ Suffix Modifier "of the Brute" }\n+9 to Strength'


@pytest.mark.parametrize("text", [ITEM, "Rarity: Rare\nDoom Loop", "Item Class: Maps"])
def test_item_is_logged_whole(pch, text):
    assert pch.item_for_log(text) == text
    assert pch.item_for_log(f"\r\n  {text}\n\n") == text


@pytest.mark.parametrize("text", [*FOREIGN, "", "item class: rings"], ids=ascii)
def test_foreign_text_is_replaced_by_its_length(pch, text):
    assert pch.item_for_log(text) == f"(не предмет, символов: {len(text)})"


@pytest.fixture
def reader(app, pch, fakes, monkeypatch, logs):
    monkeypatch.setitem(pch.SPEEDS, "fast", {"first": 0, "gap": 0, "poll": 0.001, "retry": 0, "max": 0.1})
    monkeypatch.setattr(app, "active", True)  # проверка бывает только при включённом слежении
    base = {**app.cfg, "speed": "fast", "text": "strength", "mode": "any", "logic": "any", "sound": False,
            "currency": "Chaos Orb", "poe_only": False, "banned": frozenset(), "custom": (), "mins": {}}

    def read(kind, text):
        app.cfg = {**base, "kind": kind}
        app.last_text = "old"
        fakes.item_text = text
        app.read_and_check()
        return "\n".join(logs)

    return read


@pytest.mark.parametrize("text", FOREIGN, ids=ascii)
@pytest.mark.parametrize("kind", ["normal", "map"])
def test_foreign_clipboard_text_does_not_reach_log(reader, kind, text):
    log = reader(kind, text)
    assert f"(не предмет, символов: {len(text)})" in log
    assert "hunter2" not in log


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_game_item_is_logged_and_still_checked(reader, app, kind):
    text = ITEM if kind == "normal" else a_map(SCARAB_LINE)
    assert text in reader(kind, f"{text}\n")
    assert app.locked  # проверка получила исходный текст


def test_foreign_text_as_baseline_is_not_logged(app, fakes, logs):
    fakes.item_text = "password: hunter2"
    app.real_take_baseline()
    assert app.last_text == "password: hunter2" and "hunter2" not in "\n".join(logs)


@pytest.mark.parametrize("error", [tk.TclError(f'bitmap "{SECRET_PATH}" not defined'),
                                   FileNotFoundError(2, "No such file", SECRET_PATH)], ids=["tcl", "os"])
def test_icon_error_is_logged_without_path(pch, logs, error):
    class Root:
        def iconbitmap(self, bitmap=None, default=None):
            raise error

    pch.set_app_icon(Root())
    text = "\n".join(logs)
    assert type(error).__name__ in text
    assert "Secret Name" not in text and "Users" not in text


def test_ordinary_run_does_not_log_user_path(start_app, logs):
    a = start_app({"lang": "en", "hotkey": "F7"})
    a.choose("map")
    a.on_lang("de")
    a.set_hotkey("F12")
    a.close()
    text = "\n".join(logs)
    assert "запуск" in text
    for path in (str(Path.home()), os.environ["APPDATA"], "settings.json"):
        assert path not in text


def test_log_button_stays(app):
    buttons = [w.cget("text") for w in walk(app.root) if isinstance(w, ctk.CTkButton)]
    assert buttons.count(app.t("open_log")) == 1
