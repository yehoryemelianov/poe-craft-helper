"""Экран настроек: список иконок, их файлы, выбор, сетка, работа без картинок."""
import ast
import time
import unicodedata
from types import SimpleNamespace

import customtkinter as ctk
import pytest
from conftest import LANGS, MIN_SIZE, ROOT, click, color_of, saved, walk
from PIL import Image
from test_app import BIG_SIZE, OLD_SETTINGS, clipped_texts
from test_theme import color_problems, contrast, rgb

import poe_craft_helper as helper
import poe_icons
from poe_i18n import tr
from poe_icons import (
    CUSTOM_ICON,
    DEFAULT_ICONS,
    ICON_GROUPS,
    ICONS,
    icon_groups,
    initial_icons,
    normalize_icon,
)

MODES = ROOT / "assets" / "modes"
# порядок групп и иконок в списке
GROUPS = {
    "ig_currency": """Divine Orb, Exalted Orb, Orb of Annulment, Regal Orb, Orb of Augmentation, Orb of Transmutation,
        Orb of Scouring, Orb of Alchemy, Vaal Orb, Blessed Orb, Ancient Orb, Mirror of Kalandra, Fracturing Orb,
        Orb of Fusing, Chromatic Orb, Jeweller's Orb, Orb of Chance, Eternal Orb, Awakener's Orb, Orb of Dominance""",
    "ig_craft": """Deafening Essence of Greed, Deafening Essence of Woe, Essence of Horror, Essence of Delirium,
        Remnant of Corruption, Pristine Fossil, Dense Fossil, Faceted Fossil, Fractured Fossil,
        Prime Chaotic Resonator, Blacksmith's Whetstone, Armourer's Scrap, Gemcutter's Prism, Glassblower's Bauble,
        Grand Eldritch Ember, Grand Eldritch Ichor, Eldritch Chaos Orb, Eldritch Exalted Orb, Maven's Orb,
        Tempering Orb""",
    "ig_weapon": """Voidforge, Atziri's Disfavour, The Saviour, Paradoxica, Vaal Axe, Harbinger Bow, Spine Bow,
        Jewelled Foil, Karui Chopper, Ambusher, Vaal Sceptre, Void Sceptre, Profane Wand, Opal Wand, Prophecy Wand,
        Exquisite Blade, Coronal Maul, Kaom's Primacy, Mjölner""",
    "ig_armour": """Vaal Regalia, Glorious Plate, Hubris Circlet, Royal Burgonet, Lion Pelt, Eternal Burgonet,
        Titanium Spirit Shield, Pinnacle Tower Shield, Titan Gauntlets, Sorcerer Gloves, Sorcerer Boots,
        Titan Greaves, Spiked Gloves, Assassin's Garb, Zodiac Leather, Sadist Garb, Crown of the Inward Eye,
        Shavronne's Wrappings, Kaom's Heart, Aegis Aurora""",
    "ig_jewel": """Headhunter, Mageblood, Marble Amulet, Blue Pearl Amulet, Amber Amulet, Opal Ring, Steel Ring,
        Vermillion Ring, Diamond Ring, Unset Ring, Kalandra's Touch, Crystal Belt, Leather Belt, Watcher's Eye,
        Prismatic Jewel, Cobalt Jewel, Crimson Jewel, Viridian Jewel, Timeless Jewel, Medium Cluster Jewel,
        Small Cluster Jewel""",
    "ig_map_other": """Cortex, Hallowed Ground, Maelström of Chaos, Mao Kun, Poorjoy's Asylum, The Coward's Trial,
        The Putrid Cloister, Untainted Paradise, Vaults of Atziri, Fragment of the Hydra,
        Fragment of the Minotaur, Fragment of the Phoenix, Fragment of the Chimera, Fragment of Knowledge,
        Fragment of Shape, Simulacrum, Mortal Set, Screaming Invitation, Incandescent Invitation,
        Polaric Invitation, Writhing Invitation"""}
GROUPS = {key: [" ".join(name.split()) for name in names.split(",")] for key, names in GROUPS.items()}
# у этих карт id не выводится из названия
MAPS = {
    "ig_map": {**{f"map_t{n}": f"Map (Tier {n})" for n in range(16, 0, -1)},
               "map_nightmare": "Nightmare Map (T16.5)", "map_shaper": "Shaper Guardian Map",
               "map_valdo": "Valdo Map"}}
MAP_GROUPS = ["ig_map", "ig_map_other"]
ORDER = ["ig_currency", "ig_craft", "ig_weapon", "ig_armour", "ig_jewel", *MAP_GROUPS]
GROUPS = {key: list(MAPS[key].values()) if key in MAPS else GROUPS[key] for key in ORDER}
MAP_IDS = {title: name for group in MAPS.values() for name, title in group.items()}
KIND_ORDER = {"normal": ORDER, "map": MAP_GROUPS + ORDER[:5]}
TOTAL = 140
GARBAGE = [None, "", " ", "no_such_icon", "Exalted Orb", "DIVINE_ORB", " divine_orb", "divine_orb.png",
           "../icon", 0, 7, 1.5, float("nan"), True, b"divine_orb", [], ["divine_orb"], {}, {"divine_orb": 1},
           ("divine_orb",), {"divine_orb"}, object(), "Custom", "custom ", "custom.png", "custom_normal", ["custom"]]


def icon_id(name):
    """Имя файла по названию: нижний регистр, без диакритики и апострофов, пробелы -> _."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return MAP_IDS.get(name) or plain.lower().replace("'", "").replace("\u2019", "").replace(" ", "_")


def imported(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    return {n.split(".")[0] for n in names | {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}}


# ---------------- список и нормализация ----------------
def test_icon_list_matches_plan():
    assert [(key, [name for _, name in icons]) for key, icons in ICON_GROUPS] == list(GROUPS.items())
    assert len(ICONS) == TOTAL
    assert [len(icons) for key, icons in ICON_GROUPS if key in MAP_GROUPS] == [19, 21]


def test_ids_are_unique_and_follow_the_rule():
    pairs = [pair for _, icons in ICON_GROUPS for pair in icons]
    assert len({i for i, _ in pairs}) == len(pairs) == TOTAL
    assert list(ICONS.items()) == pairs  # тот же порядок, что в сетке
    assert {i: icon_id(name) for i, name in pairs if i != icon_id(name)} == {}


def test_defaults():
    assert DEFAULT_ICONS == {"normal": "exalted_orb", "map": "map_t16"}
    assert set(DEFAULT_ICONS.values()) <= set(ICONS)


def test_icon_modules_keep_their_borders():
    assert not imported(ROOT / "poe_icons.py") & {"tkinter", "customtkinter", "PIL", "os", "pathlib", "io"}
    assert not [n for n in ast.walk(ast.parse((ROOT / "poe_icons.py").read_text(encoding="utf-8")))
                if isinstance(n, ast.Name) and n.id == "open"]
    outside = {"tkinter", "customtkinter", "poe_core", "poe_craft_helper", "poe_settings_ui", "logging"}
    assert not imported(ROOT / "poe_custom_icon.py") & outside
    # запущенная программа это __main__: такой импорт загрузил бы её второй раз
    assert "poe_craft_helper" not in imported(ROOT / "poe_settings_ui.py")


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_every_icon_is_allowed_for_every_mode(kind):
    assert [i for i in ICONS if normalize_icon(kind, i) != i] == []


def test_custom_is_a_separate_word_not_an_icon():
    assert CUSTOM_ICON == "custom" and CUSTOM_ICON not in ICONS
    for kind, other in (("normal", "map"), ("map", "normal")):
        assert normalize_icon(kind, "custom") == "custom"
        assert initial_icons({kind: "custom"}) == {kind: "custom", other: DEFAULT_ICONS[other]}


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_group_order_for_mode(kind):
    before = ICON_GROUPS
    groups = icon_groups(kind)
    assert [key for key, _ in groups] == KIND_ORDER[kind]
    assert dict(groups) == dict(ICON_GROUPS)  # внутри групп ничего не переставлено
    assert ICON_GROUPS is before and [key for key, _ in ICON_GROUPS] == ORDER


@pytest.mark.parametrize("value", GARBAGE, ids=lambda v: ascii(v)[:24])
def test_garbage_gives_default_and_does_not_touch_other_mode(value):
    for kind, other in (("normal", "map"), ("map", "normal")):
        assert normalize_icon(kind, value) == DEFAULT_ICONS[kind]
        assert initial_icons({kind: value, other: "divine_orb"}) == {kind: DEFAULT_ICONS[kind], other: "divine_orb"}


@pytest.mark.parametrize("saved_value", [*GARBAGE, {"x": "divine_orb"}], ids=lambda v: ascii(v)[:24])
def test_garbage_settings_give_defaults(saved_value):
    assert initial_icons(saved_value) == DEFAULT_ICONS


def test_initial_icons_returns_new_dict_with_two_keys():
    source = {"normal": "vaal_orb", "map": "map_nightmare", "extra": "divine_orb"}
    result = initial_icons(source)
    assert result == {"normal": "vaal_orb", "map": "map_nightmare"}
    result["normal"] = initial_icons(None)["map"] = "mjolner"
    assert source["normal"] == "vaal_orb" and initial_icons(None) == DEFAULT_ICONS
    assert poe_icons.DEFAULT_ICONS == {"normal": "exalted_orb", "map": "map_t16"}


def test_icon_files_match_the_list():
    files = {p.stem: p for p in MODES.glob("*.png")}
    if not files:
        pytest.skip("в assets/modes нет картинок")
    assert (set(ICONS) - set(files), set(files) - set(ICONS)) == (set(), set()), "(нет файла, лишний файл)"
    empty = []
    for name, path in files.items():
        with Image.open(path) as im:
            if im.format != "PNG" or im.convert("RGBA").getchannel("A").getbbox() is None:
                empty.append(name)
    assert empty == []


# ---------------- обвязка экрана ----------------
def pump(a, seconds=10):
    """Обрабатывает события, пока сетка не догрузит картинки."""
    end = time.time() + seconds
    a.root.update()
    while a.icon_grid.pending and time.time() < end:
        a.root.update()
        time.sleep(0.002)
    a.root.update()
    assert a.icon_grid.pending == [], "картинки не догрузились"


def settings(a, kind="normal"):
    a.open_settings()
    a.set_settings_kind(kind)
    pump(a)
    return a.icon_grid


def texts(a):
    return {w.cget("text") for w in walk(a.root) if isinstance(w, ctk.CTkLabel)}


def shown_colors(a):
    """Цвета картинок в надписях окна; None у логотипа и всего, что не нарисовано здесь."""
    known, found = {color_of(i): i for i in ICONS}, []
    for w in walk(a.root):
        if isinstance(w, ctk.CTkLabel) and w.cget("image"):
            im = w.cget("image")._light_image.convert("RGBA")
            found.append(known.get(im.getpixel((im.width // 2, im.height // 2))[:3]))
    return found


def grid_texts(grid):
    c = grid.canvas
    return [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]


def pointer(grid, name, *events):
    """События мыши в центре ячейки, только внутри Tk: настоящая мышь не двигается."""
    x1, y1, x2, y2 = grid.cells[name]
    c = grid.canvas
    x, y = int((x1 + x2) / 2 - c.canvasx(0)), int((y1 + y2) / 2 - c.canvasy(0))
    assert 0 <= x < c.winfo_width() and 0 <= y < c.winfo_height(), "ячейка не видна"
    for event in events:
        c.event_generate(event, x=x, y=y)
    c.update()


def wheel(grid, delta, times=1):
    for _ in range(times):
        grid.canvas.event_generate("<MouseWheel>", delta=delta, x=20, y=20)
    grid.canvas.update()


# ---------------- экран ----------------
def test_settings_button_only_on_main_screen(ui):
    button = ui.btn_settings
    assert isinstance(button, ctk.CTkButton) and button.cget("text") == "Settings"
    ui.root.update()
    assert button.winfo_ismapped()
    assert button.winfo_rootx() + button.winfo_width() <= ui.om_lang.winfo_rootx()
    for kind in ("normal", "map"):
        ui.choose(kind)
        assert ui.btn_settings is None and ui.icon_grid is None
        assert not [w for w in walk(ui.root) if isinstance(w, ctk.CTkButton) and w.cget("text") == "Settings"]


def test_open_and_return(ui):
    assert not ui.settings_open and ui.icon_grid is None
    ui.btn_settings.invoke()
    assert ui.settings_open and ui.spam_kind is None and ui.settings_kind == "normal"
    assert ui.btn_settings is None and ui.icon_grid.winfo_exists()
    assert any(t.startswith("PoE Craft Helper") and t.endswith("Settings") for t in texts(ui))
    assert {ui.t("set_icons"), ui.t("set_hint")} <= texts(ui)
    click(ui, ui.t("back"))
    assert not ui.settings_open and ui.spam_kind is None and ui.icon_grid is None
    assert ui.btn_settings.winfo_exists() and ui.t("ch_title") in texts(ui)


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_settings_do_not_open_from_craft_screen(ui, kind):
    ui.choose(kind)
    ui.v_text.set("life")
    ui.v_mins["quantity"].set("80")
    ui.toggle()
    button = ui.btn
    ui.open_settings()
    assert not ui.settings_open and ui.icon_grid is None
    assert ui.active and ui.spam_kind == kind and ui.btn is button and button.winfo_exists()


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_choosing_mode_from_settings_closes_them(ui, kind):
    ui.open_settings()
    ui.choose(kind)
    assert not ui.settings_open and ui.spam_kind == kind
    ui.choose(None)
    assert not ui.settings_open and ui.btn_settings is not None


def test_switching_mode_changes_card_but_not_grid(ui):
    grid = settings(ui)
    segment = next(w for w in walk(ui.root) if isinstance(w, ctk.CTkSegmentedButton))
    assert list(segment.cget("values")) == [ui.t("ch_normal"), ui.t("ch_map")]
    assert (shown_colors(ui), grid.selected) == (["exalted_orb"], "exalted_orb")
    segment._buttons_dict[ui.t("ch_map")].invoke()
    assert ui.settings_kind == "map" and segment.get() == ui.t("ch_map")
    assert ui.icon_grid is grid and grid.winfo_exists()
    assert (shown_colors(ui), grid.selected) == (["map_t16"], "map_t16")
    assert ui.t("ch_map_desc") in texts(ui) and ui.t("ch_normal_desc") not in texts(ui)


def test_pick_for_each_mode_is_shown_and_saved_at_once(ui, pch):
    grid = settings(ui)
    ui.pick_icon("map_nightmare")  # для любого режима подходит любая иконка
    assert ui.mode_icons == {"normal": "map_nightmare", "map": "map_t16"}
    assert (shown_colors(ui), grid.selected) == (["map_nightmare"], "map_nightmare")
    assert saved(pch)["mode_icons"] == ui.mode_icons
    ui.set_settings_kind("map")
    ui.pick_icon("mjolner")
    assert ui.mode_icons == {"normal": "map_nightmare", "map": "mjolner"}
    assert saved(pch)["mode_icons"] == ui.mode_icons
    assert shown_colors(ui) == ["mjolner"]
    click(ui, ui.t("back"))
    assert shown_colors(ui) == [None, "map_nightmare", "mjolner"]  # логотип, предметы, карты


def test_unknown_icon_is_ignored(ui):
    grid = settings(ui)
    ui.pick_icon("divine_orb")
    for name in ("no_such_icon", "", "Divine Orb"):
        ui.pick_icon(name)
        assert ui.mode_icons["normal"] == grid.selected == "divine_orb"


def test_reset_returns_both_icons_and_saves(ui, pch):
    grid = settings(ui)
    ui.pick_icon("vaal_orb")
    ui.set_settings_kind("map")
    ui.pick_icon("headhunter")
    click(ui, ui.t("set_reset"))
    assert ui.mode_icons == DEFAULT_ICONS == saved(pch)["mode_icons"]
    assert (shown_colors(ui), grid.selected, ui.settings_kind) == (["map_t16"], "map_t16", "map")
    ui.pick_icon("divine_orb")  # сброс не должен отдать наружу сам словарь по умолчанию
    assert DEFAULT_ICONS == {"normal": "exalted_orb", "map": "map_t16"}


def test_preview_button_starts_nothing(ui):
    settings(ui)
    preview = [w for w in walk(ui.root) if isinstance(w, ctk.CTkButton) and w.cget("text") == ui.t("ch_normal")
               and not isinstance(w.master, ctk.CTkSegmentedButton)]
    assert len(preview) == 1
    preview[0].invoke()
    assert ui.settings_open and ui.spam_kind is None


def test_f6_and_f9_do_nothing_on_settings_screen(ui, fakes):
    ui.v_text.set("life")
    grid = settings(ui)
    for key in ("F6", "F9"):
        fakes.fire(key)
        ui.root.update()
        assert (ui.active, ui.locked, ui.settings_open) == (False, False, True)
    assert ui.icon_grid is grid and grid.winfo_exists()


def test_language_change_stays_on_settings(ui):
    settings(ui, "map")
    ui.pick_icon("divine_orb")
    ui.on_lang("de")
    pump(ui)
    assert ui.settings_open and ui.settings_kind == "map" and ui.btn_settings is None
    assert ui.icon_grid.selected == "divine_orb" and shown_colors(ui) == ["divine_orb"]
    assert {tr("de", "set_hint"), tr("de", "ch_map_desc")} <= texts(ui)
    assert {tr("de", key) for key in GROUPS} <= set(grid_texts(ui.icon_grid))


# ---------------- settings.json ----------------
def test_pick_keeps_all_other_settings(start_app, pch, folder):
    a = start_app({**OLD_SETTINGS, "lang": "UA", "hotkey": "F7", "mode_icons": {"map": "vaal_orb"}})
    assert a.mode_icons == {"normal": "exalted_orb", "map": "vaal_orb"}
    a.open_settings()
    a.pick_icon("divine_orb")
    data = saved(pch)
    assert data == a.settings_data()
    expected = {**OLD_SETTINGS, "lang": "uk", "hotkey": "F7",
                "mode_icons": {"normal": "divine_orb", "map": "vaal_orb"}}
    assert {k: data.get(k) for k in expected} == expected
    a.close()  # закрытие с экрана настроек пишет то же самое
    assert saved(pch) == data


def test_choice_is_loaded_by_next_start(start_app, pch, folder):
    a = start_app({"lang": "en"})
    a.open_settings()
    a.pick_icon("mageblood")
    a.close()
    b = start_app(saved(pch))
    assert b.mode_icons == {"normal": "mageblood", "map": "map_t16"} and not b.settings_open
    assert shown_colors(b) == [None, "mageblood", "map_t16"]


@pytest.mark.parametrize("value", [None, "x", 5, [], ["divine_orb"], {}, {"normal": ["x"], "map": None}], ids=repr)
def test_program_starts_with_broken_icon_setting(start_app, folder, value):
    a = start_app({"lang": "en", "mode_icons": value})
    assert a.mode_icons == DEFAULT_ICONS
    assert shown_colors(a) == [None, "exalted_orb", "map_t16"]


# ---------------- сетка ----------------
def test_screen_opens_before_images_are_loaded(ui):
    ui.open_settings()
    assert ui.icon_grid.pending
    pump(ui)
    assert set(ui.icon_grid.cells) == set(ICONS)
    assert {name for name, _ in ui.icon_cache} == set(ICONS)


def test_second_opening_uses_cache(ui):
    settings(ui)
    before = dict(ui.icon_cache)
    ui.choose(None)
    settings(ui)
    assert set(ui.icon_cache) == set(before)
    assert all(ui.icon_cache[k] is image for k, image in before.items())


def orphans(root):
    """Таймеры Tcl, чья функция Python уже удалена вместе с виджетом: сработав, дадут фоновую ошибку."""
    split, found = root.tk.splitlist, set()
    for timer in split(root.tk.call("after", "info")):
        command = split(split(root.tk.call("after", "info", timer))[0])[0]
        if not root.tk.call("info", "commands", command):
            found.add(timer)
    return found


@pytest.mark.parametrize("how, started", [("back", False), ("back", True), ("mode", True), ("language", True)])
def test_leaving_while_loading(ui, how, started):
    before = orphans(ui.root)
    ui.open_settings()
    if started:
        end = time.time() + 5
        total = len(ui.icon_grid.pending)
        while len(ui.icon_grid.pending) == total and time.time() < end:
            ui.root.tk.dooneevent(2)  # по одному событию, чтобы застать загрузку на середине
        assert 0 < len(ui.icon_grid.pending) < total
    {"back": lambda: ui.choose(None), "mode": lambda: ui.choose("map"), "language": lambda: ui.on_lang("fr")}[how]()
    assert orphans(ui.root) - before == set()
    end = time.time() + 0.3  # ошибки обработчиков поймает фикстура app
    while time.time() < end:
        ui.root.update()


def test_click_in_grid_picks_icon(ui, pch):
    grid = settings(ui)
    for name in ("divine_orb", "mjolner", "map_nightmare"):
        grid.see(name)
        ui.root.update()
        top = grid.canvas.yview()
        pointer(grid, name, "<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>")
        assert ui.mode_icons["normal"] == name == saved(pch)["mode_icons"]["normal"]
        assert ui.icon_grid.selected == name and shown_colors(ui) == [name]
        assert ui.icon_grid.canvas.yview() == top, "после выбора сетка уехала"


def test_hover_shows_name_and_leaving_restores_it(ui):
    grid = settings(ui)
    assert ICONS["exalted_orb"] in texts(ui)
    pointer(grid, "divine_orb", "<Motion>")
    assert ICONS["divine_orb"] in texts(ui)
    grid.canvas.event_generate("<Leave>")
    ui.root.update()
    assert ICONS["exalted_orb"] in texts(ui) and ICONS["divine_orb"] not in texts(ui)


def test_wheel_scrolls_and_stops_at_edges(ui):
    grid = settings(ui)
    grid.canvas.yview_moveto(0)
    wheel(grid, 120, 3)
    assert grid.canvas.yview()[0] == 0
    wheel(grid, -120)
    assert grid.canvas.yview()[0] > 0
    wheel(grid, -120, 200)
    assert grid.canvas.yview()[1] == 1
    assert grid.canvas.canvasy(0) + grid.canvas.winfo_height() <= float(
        grid.canvas.cget("scrollregion").split()[3]) + 1


def test_wheel_does_not_move_short_content(ui, folder):
    for path in folder.glob("*.png"):
        if path.stem not in ("exalted_orb", "map_t16"):
            path.unlink()
    grid = settings(ui)
    for delta in (120, -120):
        wheel(grid, delta, 5)
        assert grid.canvas.canvasy(0) == 0


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_layout_follows_width_without_reloading(ui, kind):
    grid = settings(ui, kind)
    layouts, images = [], dict(ui.icon_cache)
    for size in (MIN_SIZE, BIG_SIZE):
        ui.root.geometry(size)
        pump(ui)
        cells = sorted(grid.cells.values(), key=lambda c: (c[1], c[0]))
        layouts.append(cells)
        assert len(cells) == TOTAL
        assert all(0 <= x1 < x2 <= grid.canvas.winfo_width() and y1 < y2 for x1, y1, x2, y2 in cells)
        overlap = [(a, b) for n, a in enumerate(cells) for b in cells[n + 1:]
                   if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]]
        assert overlap == []
    assert layouts[0] != layouts[1]
    assert all(ui.icon_cache.get(k) is image for k, image in images.items()) and len(ui.icon_cache) == len(images)


# ---------------- порядок групп ----------------
def titles(a):
    """Ключи групп сверху вниз, как их видно на canvas."""
    c, keys = a.icon_grid.canvas, {a.t(key): key for key in GROUPS}
    found = [(c.coords(i)[1], keys[c.itemcget(i, "text")]) for i in c.find_all()
             if c.type(i) == "text" and c.itemcget(i, "text") in keys]
    return [key for _y, key in sorted(found)]


def in_order(a, kind):
    """Все id в порядке показа для режима."""
    return [name for key, icons in icon_groups(kind) for name, _title in icons if name in a.icon_grid.cells]


def by_place(grid):
    return sorted(grid.cells, key=lambda name: (grid.cells[name][1], grid.cells[name][0]))


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_grid_opens_in_order_of_the_mode(ui, kind):
    ui.settings_kind = kind
    ui.open_settings()
    ui.root.update()
    assert titles(ui) == KIND_ORDER[kind] and by_place(ui.icon_grid) == in_order(ui, kind)
    ui.on_lang("de")
    assert titles(ui) == KIND_ORDER[kind]


def test_mode_change_moves_the_same_items(ui):
    grid = settings(ui)
    items, images = grid.canvas.find_all(), dict(ui.icon_cache)
    for kind in ("map", "normal", "map", "map"):
        ui.set_settings_kind(kind)
        pump(ui)
        assert ui.icon_grid is grid and set(grid.canvas.find_all()) == set(items)
        assert titles(ui) == KIND_ORDER[kind] and by_place(grid) == in_order(ui, kind)
    assert ui.icon_cache == images


def test_maps_are_on_top_and_visible_after_mode_change(ui):
    grid = settings(ui)
    ui.set_settings_kind("map")
    assert grid.canvas.yview()[0] == 0
    ui.set_settings_kind("normal")
    wheel(grid, -120, 200)
    ui.set_settings_kind("map")  # прокрученная вниз сетка возвращается к выбранной карте вместе с заголовком
    assert grid.canvas.yview()[0] == 0
    bottom = grid.canvas.winfo_height()
    assert [n for n in MAPS["ig_map"] if grid.cells[n][3] > bottom] == []


def test_grid_goes_to_top_when_selected_is_not_in_it(ui):
    ui.mode_icons["map"] = CUSTOM_ICON
    grid = settings(ui)
    wheel(grid, -120, 200)
    assert grid.canvas.yview()[0] > 0
    ui.set_settings_kind("map")
    assert grid.canvas.yview()[0] == 0


def test_click_after_reorder_picks_icon_under_pointer(ui):
    grid = settings(ui, "map")
    for name in ("map_valdo", "cortex", "writhing_invitation", "divine_orb"):
        grid.see(name)
        ui.root.update()
        pointer(grid, name, "<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>")
        assert ui.mode_icons == {"normal": "exalted_orb", "map": name}
        assert shown_colors(ui) == [name]


def test_reorder_clears_hover(ui):
    grid = settings(ui)
    pointer(grid, "divine_orb", "<Motion>")
    ui.set_settings_kind("map")
    assert ICONS["map_t16"] in texts(ui) and ICONS["divine_orb"] not in texts(ui)


def test_reorder_with_hidden_groups(ui, folder):
    keep = {"exalted_orb", "divine_orb", "cortex"}
    for path in folder.glob("*.png"):
        if path.stem not in keep:
            path.unlink()
    grid = settings(ui)
    assert titles(ui) == ["ig_currency", "ig_map_other"]
    ui.set_settings_kind("map")  # стандартной map_t16 здесь нет
    assert titles(ui) == ["ig_map_other", "ig_currency"] and set(grid.cells) == keep


def test_reorder_while_loading(ui):
    ui.open_settings()
    grid, asked = ui.icon_grid, []
    path_for = grid.path_for
    grid.path_for = lambda name: asked.append(name) or path_for(name)
    end = time.time() + 5
    while len(grid.pending) == TOTAL and time.time() < end:
        ui.root.tk.dooneevent(2)
    left = set(grid.pending)
    assert 0 < len(left) < TOTAL
    timers = len(ui.root.tk.splitlist(ui.root.tk.call("after", "info")))
    grid.reorder(KIND_ORDER["map"])
    assert len(ui.root.tk.splitlist(ui.root.tk.call("after", "info"))) == timers, "заведён второй таймер загрузки"
    assert grid.pending == [name for name in in_order(ui, "map") if name in left]
    pump(ui)
    assert titles(ui) == KIND_ORDER["map"]
    assert sorted(asked) == sorted(ICONS), "каждая картинка читается ровно один раз"
    assert {name for name, _size in ui.icon_cache} == set(ICONS)
    c = grid.canvas
    assert len([i for i in c.find_all() if c.type(i) == "image" and c.itemcget(i, "image")]) == TOTAL


# ---------------- нет файла, битый файл, нет папки ----------------
def test_missing_file_shows_default_and_keeps_choice(ui, folder, pch):
    (folder / "divine_orb.png").unlink()
    ui.mode_icons["normal"] = "divine_orb"
    ui.choose(None)
    assert shown_colors(ui) == [None, "exalted_orb", "map_t16"]
    grid = settings(ui)
    assert set(grid.cells) == set(ICONS) - {"divine_orb"}
    assert shown_colors(ui) == ["exalted_orb"]
    ui.set_settings_kind("map")
    ui.pick_icon("vaal_orb")
    assert saved(pch)["mode_icons"] == {"normal": "divine_orb", "map": "vaal_orb"}


PNG = b"\x89PNG\r\n\x1a\n"
BROKEN = {"empty": b"", "text": b"not a picture", "signature only": PNG, "garbage chunk": PNG + b"\x00" * 64,
          "truncated": None, "short header": PNG + b"\x00\x00\x00\x04IHDR\x00\x00\x00\x01" + b"\x00" * 8}


def break_png(path, kind):
    path.write_bytes(path.read_bytes()[:-40] if BROKEN[kind] is None else BROKEN[kind])


@pytest.mark.parametrize("kind", BROKEN)
def test_broken_png_is_not_loaded(folder, logs, kind):
    path = folder / "divine_orb.png"
    break_png(path, kind)
    assert helper.load_image(str(path), 78) is None
    assert "Error" in "\n".join(logs) and str(folder) not in "\n".join(logs)


@pytest.mark.parametrize("kind", ["truncated", "garbage chunk"])  # OSError и SyntaxError в Pillow
def test_broken_png_shows_default(ui, folder, logs, kind):
    break_png(folder / "divine_orb.png", kind)
    ui.mode_icons["normal"] = "divine_orb"
    ui.choose(None)
    assert shown_colors(ui) == [None, "exalted_orb", "map_t16"]
    settings(ui)
    assert shown_colors(ui) == ["exalted_orb"]
    text = "\n".join(logs)
    assert "Error" in text
    assert str(folder) not in text and "Users" not in text and "divine_orb.png" not in text


@pytest.mark.parametrize("error", [SyntaxError, ValueError, OSError])
def test_load_image_survives_pillow_errors(monkeypatch, logs, error):
    def fail(*_a, **_kw):
        raise error(r"C:\Users\Secret Name\icon.png")

    monkeypatch.setattr(helper, "Image", SimpleNamespace(open=fail))
    assert helper.load_image("x.png", 78) is None
    assert error.__name__ in "\n".join(logs) and "Secret" not in "\n".join(logs)


def test_default_file_missing_too(ui, folder):
    (folder / "exalted_orb.png").unlink()
    ui.choose(None)
    assert ui.mode_image("normal") is None and ui.mode_image("map") is not None
    assert shown_colors(ui) == [None, "map_t16"]


@pytest.mark.parametrize("exists", [True, False], ids=["empty folder", "no folder"])
def test_program_works_without_icon_files(ui, folder, pch, exists):
    for path in folder.glob("*.png"):
        path.unlink()
    if not exists:
        folder.rmdir()
    ui.choose(None)
    assert shown_colors(ui) == [None]  # только логотип
    ui.open_settings()
    ui.root.update()
    assert ui.settings_open and ui.t("set_empty") in texts(ui) | set(
        grid_texts(ui.icon_grid) if ui.icon_grid else [])
    assert not ui.icon_grid or not ui.icon_grid.cells
    ui.set_settings_kind("map")
    ui.pick_icon("divine_orb")
    assert saved(pch)["mode_icons"]["map"] == "divine_orb"
    ui.on_lang("de")
    ui.reset_icons()
    click(ui, ui.t("back"))
    ui.choose("normal")
    assert ui.btn.winfo_exists()


def test_empty_groups_are_hidden(ui, folder):
    keep = {"exalted_orb", "divine_orb", "map_t16"}
    for path in folder.glob("*.png"):
        if path.stem not in keep:
            path.unlink()
    grid = settings(ui)
    assert set(grid.cells) == keep
    assert [t for t in grid_texts(grid) if t in {ui.t(k) for k in GROUPS}] == [ui.t("ig_currency"), ui.t("ig_map")]


# ---------------- обрезание и цвета ----------------
@pytest.mark.parametrize("code", LANGS)
def test_settings_text_is_not_clipped(session_app, root, code):
    """Без подмены папки: есть картинки - проверяется сетка, нет - надпись set_empty."""
    a = session_app
    a.stop_capture()
    if a.spam_kind is not None or a.settings_open:
        a.choose(None)
    if a.lang != code:
        a.on_lang(code)
    before, bad = dict(a.mode_icons), {}
    try:
        a.settings_kind = "normal"
        a.open_settings()
        for size in (MIN_SIZE, BIG_SIZE):
            root.geometry(size)
            for kind in ("normal", "map"):
                a.set_settings_kind(kind)
                a.pick_icon(max(ICONS, key=lambda i: len(ICONS[i])))
                bad.update({f"[{size}] {text}": why for text, why in clipped_texts(root)})
                for error in ("set_img_bad", "set_img_big", "set_img_save") if kind == "map" else ():
                    a.lb_set_hint.configure(text=a.t(error))
                    bad.update({f"[{size}] {text}": why for text, why in clipped_texts(root)})
            if a.icon_grid and a.icon_grid.cells:
                c = a.icon_grid.canvas
                for item in c.find_all():
                    x1, _, x2, _ = c.bbox(item) or (0, 0, 0, 0)
                    if c.type(item) == "text" and (x1 < 0 or x2 > c.winfo_width()):
                        bad[f"[{size}] {c.itemcget(item, 'text')}"] = f"{x1}..{x2} из {c.winfo_width()}"
    finally:
        root.geometry(MIN_SIZE)
        a.mode_icons = before
        a.choose(None)
        root.update()
    assert bad == {}


@pytest.mark.parametrize("kind", ["normal", "map"])
def test_settings_colors(ui, kind):
    grid = settings(ui, kind)
    assert color_problems(ui.root) == ([], [])
    c = grid.canvas
    weak = {c.itemcget(i, "text"): c.itemcget(i, "fill") for i in c.find_all() if c.type(i) == "text"
            and contrast(rgb(c, c.itemcget(i, "fill")), rgb(c, c.cget("bg"))) < 4.5}
    assert weak == {}


def test_contrast_with_placeholder_instead_of_grid(ui, folder):
    for path in folder.glob("*.png"):
        path.unlink()
    ui.open_settings()
    ui.root.update()
    assert color_problems(ui.root) == ([], [])


# ---------------- надёжность записи и смена масштаба ----------------
def test_failed_write_keeps_old_settings(tmp_path, monkeypatch, logs):
    path = tmp_path / "settings.json"
    path.write_text('{"lang": "de"}', encoding="utf-8")
    monkeypatch.setattr(helper, "SETTINGS", str(path))
    helper.save_settings({"lang": object()})  # запись обрывается на середине
    assert helper.load_settings() == {"lang": "de"}
    assert "TypeError" in "\n".join(logs) and str(tmp_path) not in "\n".join(logs)
    helper.save_settings({"lang": "fr"})
    assert helper.load_settings() == {"lang": "fr"}
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


@pytest.mark.parametrize("value, expected", [
    (1, 1), (100, 100), (0, 83), (101, 83), ("abc", 83), (None, 83), (True, 83), ([], 83)])
def test_initial_ilvl(value, expected):
    assert helper.initial_ilvl(value) == expected


def test_selected_icon_stays_visible_after_scale_change(ui):
    last = list(ICONS)[-1]
    ui.mode_icons["normal"] = last
    settings(ui)
    grid = ui.icon_grid
    old = grid.cells[last]
    try:
        helper.ctk.set_widget_scaling(1.25)
        pump(ui)
        _x0, y0, _x1, y1 = grid.cells[last]
        assert grid.cells[last] != old
        top = grid.canvas.canvasy(0)
        assert top <= y0 and y1 <= top + grid.canvas.winfo_height()
    finally:
        helper.ctk.set_widget_scaling(1)
        pump(ui)
