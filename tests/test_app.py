"""Окно приложения: языки, обрезание текста, настройки, уровень предмета, цели, слежение."""
import os
import re
import time
import tkinter as tk
from tkinter import font as tkfont

import customtkinter as ctk
import pytest
from conftest import (
    LANG_NAMES,
    LANGS,
    MIN_SIZE,
    SCREENS,
    click,
    key_event,
    pick_mod,
    saved,
    swallowed,
    switch,
    walk,
)

import poe_i18n
from poe_hotkeys import ALLOWED_TEXT

BIG_SIZE = "1260x900"
FONTS = {"th": "Leelawadee UI", "ja": "Yu Gothic UI", "ko": "Malgun Gothic", "zh_CN": "Microsoft YaHei UI"}
LIFE = ("IncreasedLife|+# to maximum life", "prefix")


# ---------------- обрезание текста ----------------
def _hidden_on_purpose(widget):
    """Виджет или его контейнер снят с раскладки самой программой (pack_forget)."""
    while widget.master is not None:
        if not widget.winfo_manager():
            return True
        widget = widget.master
    return False


def _outside(widget):
    """Имя контейнера, за край которого выходит виджет (по вертикали прокручиваемое не считается)."""
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    right, bottom = x + widget.winfo_width(), y + widget.winfo_height()
    vertical, parent = True, widget.master
    while parent is not None:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        if parent.winfo_class() == "Canvas":
            vertical = False
        if x < px - 1 or right > px + parent.winfo_width() + 1:
            return f"{parent.winfo_class()} по ширине"
        if vertical and (y < py - 1 or bottom > py + parent.winfo_height() + 1):
            return f"{parent.winfo_class()} по высоте"
        parent = parent.master
    return None


def clipped_texts(window):
    """Все надписи и подсказки полей внутри window, которым не хватило отведённого места."""
    window.update()
    bad = []
    for w in walk(window):
        if isinstance(w, ctk.CTkEntry) and w.cget("placeholder_text") and w.winfo_ismapped():
            hint = w.cget("placeholder_text")
            need = tkfont.Font(root=window, font=w._entry.cget("font")).measure(hint)
            if need > w._entry.winfo_width():
                bad.append((hint, f"подсказка {need} > {w._entry.winfo_width()}"))
        if w.winfo_class() != "Label" or not w.cget("text") or _hidden_on_purpose(w):
            continue
        text = str(w.cget("text"))
        if not w.winfo_ismapped():
            bad.append((text, "не поместился совсем"))
        elif w.winfo_reqwidth() > w.winfo_width() + 1:
            bad.append((text, f"ширина {w.winfo_reqwidth()} > {w.winfo_width()}"))
        elif w.winfo_reqheight() > w.winfo_height() + 1:
            bad.append((text, f"высота {w.winfo_reqheight()} > {w.winfo_height()}"))
        elif _outside(w):
            bad.append((text, "выходит за " + _outside(w)))
    return bad


def _capture_statuses(a):
    return [a.t("hk_press", keys=ALLOWED_TEXT), a.t("hk_denied", keys=ALLOWED_TEXT),
            a.t("hk_failed", key="F12", old="F11")]


def _long_statuses(a, screen):
    """Самые длинные сообщения, которые программа показывает на этом экране."""
    if screen == "map":
        found = a.t("res_map_ok_unknown", what="x" * 110) + f"  [Q 120% · R 80% · P 40%] [{a.t('ms', n=1999)}]"
        missed = a.t("res_map_banned", what="Rare Monsters " * 7) + f"  [Q 120%] [{a.t('ms', n=1999)}]"
        plain = ["map_need_filter"]
    else:
        found = a.t("res_found", n=6) + f" [{a.t('ms', n=1999)}]"
        missed = a.t("res_foreign", n=5, what="Adds # to # Damage; " * 5) + f" [{a.t('ms', n=1999)}]"
        plain = ["need_target", "no_db"]
    texts = [a.t(k) for k in plain + ["st_off", "st_on", "st_unlocked", "wait_server", "not_copied"]]
    return texts + _capture_statuses(a) + [a.t("stop_found", msg=found, n=1234),
                    a.t("keep_rolling", n=1234, msg=missed, cur="Orb of Alteration (+ Augmentation)")]


@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("screen", SCREENS, ids=["chooser", "normal", "map"])
def test_text_is_not_clipped(session_app, root, screen, code):
    a = session_app
    a.stop_capture()
    assert a.set_hotkey("F12")  # самая широкая подпись клавиши
    switch(a, code, screen, MIN_SIZE)
    if screen:
        assert "F12" in a.btn.cget("text") and "F12" in a.hk_btn.cget("text")
    assert (root.winfo_width(), root.winfo_height()) == (1120, 760)
    if screen == "normal":
        a.targets = []
        if not a.v_base.get().startswith("Coral Ring"):
            a.on_category("Jewellery", "Ring", "Coral Ring")
        pick_mod(a, "maximum Life", 1)
        a.add_target()
    bad = {}
    for size in (MIN_SIZE, BIG_SIZE):
        root.geometry(size)
        found = []
        if screen:
            for active in (True, False):
                a.active = active
                a.style_start_button()
                found += clipped_texts(a.btn.master)
            # большое окно шире малого, поэтому в нём хватает новых статусов смены клавиши
            for status in _long_statuses(a, screen) if size == MIN_SIZE else _capture_statuses(a):
                a.set_status_raw(status, "white")
                found += clipped_texts(a.btn.master)
        found += clipped_texts(root)
        bad.update({f"[{size}] {text}": why for text, why in found})
    root.geometry(MIN_SIZE)
    assert bad == {}


@pytest.mark.parametrize("size", [MIN_SIZE, BIG_SIZE])
def test_custom_mod_text_field_is_visible(app, root, size):
    """Подпись и поле «свой текст мода» под списком модов должны помещаться в окно."""
    root.geometry(size)
    root.update()
    label = next(w for w in walk(root) if isinstance(w, ctk.CTkLabel) and w.cget("text") == app.t("custom_lbl"))
    entry = next(w for w in walk(root) if isinstance(w, ctk.CTkEntry)
                 and w.cget("placeholder_text") == app.t("custom_ph"))
    visible = label.winfo_ismapped(), entry.winfo_ismapped()
    root.geometry(MIN_SIZE)
    assert visible == (True, True)


@pytest.mark.parametrize("size", [MIN_SIZE, BIG_SIZE])
@pytest.mark.parametrize("screen", ["normal", "map"])
def test_every_list_shows_at_least_one_row(app, root, screen, size):
    if screen == "map":
        app.choose("map")
    else:
        pick_mod(app, "maximum Life", 1)
        app.add_target()
    root.geometry(size)
    root.update()
    names = ("lb_mods", "lb_tiers", "lb_targets") if screen == "normal" else ("lb_map", "lb_bans")
    row = tkfont.Font(root=root, font=app.lb_mods.cget("font") if screen == "normal"
                      else app.lb_map.cget("font")).metrics("linespace")
    small = {n: getattr(app, n).winfo_height() for n in names if getattr(app, n).winfo_height() < row}
    root.geometry(MIN_SIZE)
    assert small == {}, f"высота строки {row}"


def test_clipping_detector_sees_narrow_and_overflowing_text(app, root):
    """Проверка самой проверки: заведомо длинный текст должен быть найден."""
    long = "Очень длинный текст " * 12
    app.lb_hint.configure(text=long, wraplength=0)
    assert any(text == long for text, _ in clipped_texts(root))
    app.lb_hint.configure(text=app.t("pick_mod"), wraplength=340)
    box = ctk.CTkFrame(root, width=50, height=20)
    box.place(x=10, y=10)
    label = tk.Label(box, text="не помещается в 50 точек")
    label.place(x=0, y=0)
    assert any("не помещается" in text for text, _ in clipped_texts(root))
    box.destroy()


# ---------------- язык ----------------
def test_language_menu_lists_native_names(app):
    assert isinstance(app.om_lang, ctk.CTkOptionMenu)
    assert list(app.om_lang.cget("values")) == [LANG_NAMES[c] for c in LANGS]
    assert app.om_lang.get() == "English"


@pytest.mark.parametrize("code", LANGS)
def test_menu_choice_switches_window_at_once(session_app, root, code):
    a = session_app
    if a.spam_kind is not None:
        a.choose(None)
    a.om_lang._dropdown_callback(LANG_NAMES[code])  # то же, что клик по пункту списка
    root.update()
    assert a.lang == code
    assert a.om_lang.get() == LANG_NAMES[code]
    shown = {w.cget("text") for w in walk(root) if w.winfo_class() == "Label"}
    assert {poe_i18n.tr(code, k) for k in ("ch_title", "ch_normal", "ch_map", "ch_normal_desc")} <= shown
    title = next(w for w in walk(root) if isinstance(w, ctk.CTkLabel) and w.cget("text") == a.t("ch_title"))
    assert title.cget("font")[0] == FONTS.get(code, "Segoe UI")


def test_same_language_does_not_rebuild(app):
    button = app.btn
    app.on_lang("en")
    assert app.btn is button and button.winfo_exists()


def test_game_terms_stay_english(app):
    switch(app, "ja", "normal")
    shown = {w.cget("text") for w in walk(app.root) if w.winfo_class() == "Label"}
    assert {"Prefixes", "Suffixes", "Implicits", "STR", "DEX", "INT", "Jewellery", "Shaper"} <= shown
    assert app.v_base.get().startswith("Coral Ring")
    switch(app, "ja", "map")
    shown = {w.cget("text") for w in walk(app.root) if w.winfo_class() == "Label"}
    assert {"Item Quantity", "Monster Pack Size", "T16.5 / T17"} <= shown


def test_item_setup_and_targets_survive_language_change(app):
    app.on_ilvl(70)
    app.v_inf["shaper"].set(True)
    app.on_inf("shaper")
    pick_mod(app, "maximum Life", 1)
    app.add_target()
    app.v_tab.set("Suffixes")
    app.refresh_mods()
    pick_mod(app, "to Strength", 3)
    app.add_target()
    app.seg_logic._command(app.t("logic_all"))
    app.seg_speed._command(app.t("safe"))
    app.v_search.set("strength")
    app.v_text.set("my text")
    before = [dict(t) for t in app.targets]
    switch(app, "de")
    assert app.targets == before and len(app.target_rules) == 2
    assert app.lb_targets.size() == 2
    assert (app.v_cat.get(), app.v_cls.get()) == ("Jewellery", "Ring")
    assert app.cur_base()["name"] == "Coral Ring"
    assert app.v_ilvl.get() == 70 and app.e_ilvl.get() == "70" and round(app.sl.get()) == 70
    assert app.inf_order == ["shaper"]
    assert (app.v_search.get(), app.v_text.get()) == ("strength", "my text")
    assert app.cur_key == ("Strength|+# to strength", "suffix") and app.tier_index() == 3
    assert app.v_tab.get() == "Suffixes" and app.rules
    assert app.logic_key == "all" and app.seg_logic.get() == poe_i18n.tr("de", "logic_all")
    assert app.speed_key == "safe" and app.seg_speed.get() == poe_i18n.tr("de", "safe")
    assert app.lb_target.cget("text").startswith(poe_i18n.tr("de", "target_all", n=2, t="")[:10])


def test_map_filter_survives_language_change(app):
    app.choose("map")
    app.map_banned = [app.map_vocab[0]["key"]]
    app.map_custom = ["reflect"]
    app.v_mins["quantity"].set("80")
    app.bans_changed()
    switch(app, "ko", "map")
    assert app.map_mins() == {"quantity": 80} and app.lb_bans.size() == 2
    assert app.lb_target.cget("text").startswith(poe_i18n.tr("ko", "map_banned_n", n=2))


def test_language_change_while_tracking_keeps_tracking(app):
    app.v_text.set("life")
    app.toggle()
    switch(app, "fr")
    assert app.active
    assert app.btn.cget("text") == poe_i18n.tr("fr", "stop_btn", key="F6")
    assert app.status.cget("text") == poe_i18n.tr("fr", "st_on")


def _lock_after_roll(a, pch, monkeypatch):
    """Состояние «мод выпал»: слежение идёт, клики заблокированы, игра на переднем плане."""
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: True)
    a.toggle()
    assert a.active
    a.locked, a.last_text, a.rolls = True, "rolled item", 7


def _assert_still_locked(a):
    assert a.active and a.locked
    assert (a.last_text, a.rolls) == ("rolled item", 7)
    assert swallowed(a, 0x201) and swallowed(a, 0x202)


def test_language_change_keeps_block_and_targets(app, pch, monkeypatch):
    pick_mod(app, "maximum Life", 1)
    app.add_target()
    _lock_after_roll(app, pch, monkeypatch)
    targets, rules = [dict(t) for t in app.targets], list(app.target_rules)
    assert len(targets) == len(rules) == 1
    switch(app, "de")
    assert app.targets == targets and app.target_rules == rules
    _assert_still_locked(app)


def test_language_change_keeps_block_and_map_filter(app, pch, monkeypatch):
    app.choose("map")
    banned = [app.map_vocab[0]["key"]]
    app.map_banned, app.map_custom = list(banned), ["reflect"]
    app.v_mins["quantity"].set("80")
    app.bans_changed()
    _lock_after_roll(app, pch, monkeypatch)
    switch(app, "de", "map")
    assert (app.map_banned, app.map_custom, app.map_mins()) == (banned, ["reflect"], {"quantity": 80})
    _assert_still_locked(app)


@pytest.mark.parametrize("code", LANGS)
def test_speed_and_logic_buttons_work_in_every_language(session_app, code):
    """Программа различает эти кнопки по переведённому тексту."""
    a = session_app
    if a.spam_kind != "normal":
        a.choose("normal")
    old, a.lang = a.lang, code
    try:
        for shown, attr, value in (("safe", "speed_key", "safe"), ("fast", "speed_key", "fast")):
            a.on_speed(a.t(shown))
            assert getattr(a, attr) == value
        for value in ("all", "any"):
            a.on_logic(a.t("logic_" + value))
            assert a.logic_key == value
    finally:
        a.lang = old


# ---------------- настройки ----------------
OLD_SETTINGS = {"cat": "Jewellery", "cls": "Ring", "base": "Coral Ring", "ilvl": 77, "influences": ["elder"],
                "mode": "only", "currency": "Chaos Orb", "sound": False, "speed": "safe", "logic": "all",
                "attr": "all", "poe_only": False, "ench": "",
                "map": {"banned": [], "custom": ["reflect"], "mins": {"quantity": 90}, "group": "T16.5 / T17"}}


def test_settings_live_in_temporary_appdata(pch):
    assert pch.SETTINGS.startswith(os.environ["APPDATA"]) and "poe_tests_" in pch.SETTINGS


@pytest.mark.parametrize("old, new", [("RU", "ru"), ("EN", "en"), ("UA", "uk"), ("zh_CN", "zh_CN")])
def test_saved_language_migrates_and_other_settings_stay(pch, start_app, old, new):
    a = start_app({**OLD_SETTINGS, "lang": old})
    assert a.lang == new
    assert a.om_lang.get() == LANG_NAMES[new]
    a.close()
    data = saved(pch)
    assert data["lang"] == new
    # база в этом запуске не открывалась, но её имя тоже должно сохраниться
    assert {k: data[k] for k in OLD_SETTINGS} == OLD_SETTINGS


@pytest.mark.parametrize("settings", [{}, {"lang": None}, {"lang": "xx"}, {"lang": 5}, {"lang": ["ru"]},
                                      "не json"], ids=repr)
def test_without_valid_language_windows_language_is_used(start_app, monkeypatch, settings):
    monkeypatch.setattr(poe_i18n, "detect_os_lang", lambda: "ko")
    assert start_app(settings).lang == "ko"


def test_chosen_language_is_saved_on_close_and_loaded_again(pch, start_app, fakes):
    a = start_app({"lang": "en"})
    a.on_lang("ja")
    assert saved(pch)["lang"] == "en"  # запись только при закрытии
    a.close()
    assert saved(pch)["lang"] == "ja"
    assert a.listener.stopped and not a.root.winfo_exists()
    with open(pch.SETTINGS, encoding="utf-8") as f:
        assert start_app(f.read()).lang == "ja"


# ---------------- уровень предмета ----------------
def test_valid_ilvl_accepts_empty_and_1_to_100(pch):
    assert [t for t in ["", *map(str, range(1, 101))] if not pch.App.valid_ilvl(t)] == []


@pytest.mark.parametrize("text", ["0", "00", "01", "101", "122", "1000", "-", "-5", "+5", "a", "5a", "1.5",
                                  "1,5", "1e1", " ", " 5", "5 ", "5\n", "٣", "５", "²"], ids=ascii)
def test_valid_ilvl_rejects(pch, text):
    assert not pch.App.valid_ilvl(text)


def type_ilvl(a, text):
    a.e_ilvl.delete(0, "end")
    for ch in text:
        a.e_ilvl.insert("end", ch)


@pytest.mark.parametrize("typed, shown", [("55", 55), ("1", 1), ("100", 100), ("122", 12), ("101", 10),
                                          ("0", 83), ("abc", 83), ("7x", 7), ("-5", 5), ("", 83)])
def test_typed_ilvl_updates_slider(app, typed, shown):
    type_ilvl(app, typed)
    app.on_ilvl_return()
    assert app.e_ilvl.get() == str(shown)
    assert app.v_ilvl.get() == shown
    assert round(app.sl.get()) == shown


def test_ilvl_is_applied_after_pause_without_enter(app, root):
    type_ilvl(app, "44")
    app.on_ilvl_key(key_event("4"))
    assert app.v_ilvl.get() == 83  # ещё набирает
    end = time.time() + 3
    while app.v_ilvl.get() != 44 and time.time() < end:
        root.update()
        time.sleep(0.01)
    assert app.v_ilvl.get() == 44 and round(app.sl.get()) == 44


def test_slider_updates_field_and_field_still_validates(app):
    app.on_ilvl(42.4)
    assert app.e_ilvl.get() == "42" and app.v_ilvl.get() == 42
    app.e_ilvl.insert("end", "x")
    assert app.e_ilvl.get() == "42"


# ---------------- цели и слежение ----------------
def test_add_update_and_remove_target(app):
    pick_mod(app, "maximum Life", 1)
    click(app, app.t("add_target"))
    assert [(t["key"], t["best"]) for t in app.targets] == [(LIFE, 2)]
    pick_mod(app, "maximum Life", 2)
    app.add_target()
    assert [t["best"] for t in app.targets] == [3]  # тот же мод обновляет тир, а не дублируется
    app.remove_target_at(5)
    assert len(app.targets) == 1
    app.remove_target_at(0)
    assert app.targets == [] and app.target_rules == []
    app.refresh_mods(keep_sel=False)  # и выбранного мода тоже нет
    assert app.lb_target.cget("text") == app.t("target_none")


def test_add_target_without_mod_does_nothing(app):
    app.add_target()
    assert app.targets == []


def test_start_without_target_is_refused(app):
    click(app, app.t("start_btn", key="F6"))
    assert not app.active
    assert app.status.cget("text") == app.t("need_target")


def test_start_uses_selected_mod_and_stop(app):
    pick_mod(app, "maximum Life", 0)
    app.toggle()
    assert app.active and len(app.targets) == 1
    assert app.btn.cget("text") == app.t("stop_btn", key="F6")
    app.toggle()
    assert not app.active and app.btn.cget("text") == app.t("start_btn", key="F6")


def test_map_start_requires_filter(app):
    app.choose("map")
    app.toggle()
    assert not app.active and app.status.cget("text") == app.t("map_need_filter")
    app.v_mins["quantity"].set("0")
    app.toggle()
    assert not app.active  # ноль не минимум
    app.v_mins["quantity"].set("80%")
    app.toggle()
    assert app.active


def test_map_bans_by_click_and_by_text(app):
    app.choose("map")
    row = next(i for i, key in enumerate(app.map_rows) if key)
    for expected in (1, 0):  # повторный клик снимает запрет
        app.lb_map.selection_set(row)
        app.on_map_pick()
        assert len(app.map_banned) == expected
    for text in ("  ", "reflect", "reflect"):
        app.v_map_custom.set(text)
        app.add_custom_ban()
    assert app.map_custom == ["reflect"]
    app.remove_ban_at(0)
    assert app.map_custom == []


@pytest.mark.parametrize("answer, left", [(False, 1), (True, 0)])
def test_reset_asks_first_in_current_language(app, fakes, answer, left):
    switch(app, "es")
    pick_mod(app, "maximum Life", 0)
    app.add_target()
    fakes.answer = answer
    click(app, app.t("reset_all"))
    assert fakes.questions == [poe_i18n.tr("es", "reset_confirm")]
    assert len(app.targets) == left


def test_f6_toggles_and_f9_unlocks(app, root, fakes):
    app.v_text.set("life")

    def press(key):
        fakes.fire(key)
        root.update()
        return app.active, app.locked

    assert press("F9") == (False, False)  # F9 не включает слежение
    assert press("F6") == (True, False)
    app.locked = True
    assert press("F9") == (True, False)  # F9 снимает блокировку, слежение продолжается
    assert press("F6") == (False, False)


def test_listener_registered(app):
    assert app.listener.started
    assert app.listener.event_filter == app.mouse_filter and app.listener.on_click == app.on_click


def test_leaving_screen_stops_tracking(app):
    app.v_text.set("life")
    app.toggle()
    app.locked = True
    click(app, app.t("back"))
    assert app.spam_kind is None and not app.active and not app.locked


@pytest.mark.parametrize("code", LANGS)
def test_status_shows_localized_milliseconds(session_app, root, pch, fakes, monkeypatch, code):
    a = session_app
    fakes.reset()
    if a.spam_kind != "normal":
        a.choose("normal")
    monkeypatch.setattr(a, "lang", code)
    monkeypatch.setattr(a, "targets", [])
    monkeypatch.setattr(a, "active", True)  # проверка бывает только при включённом слежении
    monkeypatch.setitem(pch.SPEEDS, "fast", {"first": 0, "gap": 0, "poll": 0.001, "retry": 0, "max": 0.1})
    a.cfg = {**a.cfg, "kind": "normal", "speed": "fast", "text": "maximum life", "mode": "any",
             "logic": "any", "sound": False, "currency": "Chaos Orb"}
    a.last_text = "old"
    fakes.item_text = ('Rarity: Magic\nCoral Ring\n--------\n'
                       '{ Suffix Modifier "of the Brute" (Tier: 9) }\n+9(8-12) to Strength')
    a.read_and_check()
    root.update()
    status = a.status.cget("text")
    pattern = re.escape(poe_i18n.tr(code, "ms", n=987654)).replace("987654", r"\d+")
    assert re.search(pattern, status), status
    if code not in ("ru", "uk"):
        assert not re.search("[а-яё]", status, re.IGNORECASE), status
