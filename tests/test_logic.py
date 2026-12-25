"""Проверка предметов и карт, блокировка кликов, чтение предмета после клика."""
import re
import threading

import pytest
from conftest import ROOT, pick_mod, require_db, swallowed

import poe_core as core
import poe_maps as maps

DOWN, UP, RIGHT_DOWN = 0x201, 0x202, 0x204
LIFE = ("IncreasedLife|+# to maximum life", "prefix")
STRENGTH = ("Strength|+# to strength", "suffix")
LIFE_T1 = '{ Prefix Modifier "Virile" (Tier: 1) — Life }\n+105(100-114) to maximum Life'
LIFE_T2 = '{ Prefix Modifier "Rotund" (Tier: 2) — Life }\n+90(85-99) to maximum Life'
LIFE_T3 = '{ Prefix Modifier "Robust" (Tier: 3) — Life }\n+75(70-84) to maximum Life'
STR_T1 = '{ Suffix Modifier "of the Gods" (Tier: 1) — Attribute }\n+52(51-55) to Strength'
FIRE = '{ Suffix Modifier "of the Kiln" (Tier: 5) — Fire }\n+25(24-29)% to Fire Resistance'


def ring(*mods, rarity="Rare", ilvl=83, base="Coral Ring"):
    head = f"Item Class: Rings\nRarity: {rarity}\nDoom Loop\n{base}\n--------\nItem Level: {ilvl}\n--------\n"
    implicit = "{ Implicit Modifier — Life }\n+25(20-30) to maximum Life\n--------\n"
    return head + implicit + "\n".join(mods) + "\n"


@pytest.fixture(scope="module")
def db():
    require_db()
    data = core.load_db()
    assert data, "poe_mods_db.json не загружен"
    return data


@pytest.fixture(scope="module")
def groups(db):
    base = next(b for b in db["classes"]["Ring"] if b["name"] == "Coral Ring")
    return core.groups_for(db, "Ring", base, 83)


# ---------------- предметы ----------------
@pytest.mark.parametrize("mod, ok", [(LIFE_T1, True), (LIFE_T2, True), (LIFE_T3, False), (STR_T1, False)])
def test_chosen_tier_and_better_match(groups, mod, ok):
    rules = core.make_accepted(groups, LIFE, 1)  # T2 и лучше
    assert core.check(ring(mod), "", "any", [rules])[0] is ok


@pytest.mark.parametrize("mods, logic, ok, code", [
    ([LIFE_T1], "any", True, "found"), ([LIFE_T1], "all", False, "missing_all"),
    ([LIFE_T1, STR_T1], "all", True, "found"), ([FIRE], "all", False, "not_found")])
def test_any_and_all_logic(groups, mods, logic, ok, code):
    targets = [core.make_accepted(groups, LIFE, 0), core.make_accepted(groups, STRENGTH, 0)]
    result = core.check(ring(*mods), "", "any", targets, logic=logic)
    assert result[:2] == (ok, code)


@pytest.mark.parametrize("mods, ok, code", [([LIFE_T1], True, "only_ok"), ([LIFE_T1, FIRE], False, "foreign")])
def test_only_mode_rejects_foreign_mods(groups, mods, ok, code):
    result = core.check(ring(*mods), "", "only", [core.make_accepted(groups, LIFE, 0)])
    assert result[:2] == (ok, code)
    if code == "foreign":
        assert "Fire Resistance" in result[2]["what"]


@pytest.mark.parametrize("wanted, ok", [("FIRE resistance", True), ("cold resistance", False), ("", False),
                                        ("maximum life", False)])
def test_text_search_uses_only_prefixes_and_suffixes(wanted, ok):
    assert core.check(ring(FIRE), wanted, "any")[0] is ok


@pytest.mark.parametrize("text, expected", [
    ("", (None, "unreadable")), ("random clipboard text", (None, "unreadable")),
    ("Item Class: Rings\nRarity: Normal\nCoral Ring\n--------\nItem Level: 83\n", (False, "not_found"))])
def test_empty_and_unreadable_items(text, expected):
    assert core.check(text, "life", "any")[:2] == expected


def test_item_context_and_target_on_other_base(db):
    ctx = core.parse_item_context(db, ring(LIFE_T1, ilvl=50) + "--------\nShaper Item\n")
    assert (ctx["cls"], ctx["base"]["name"], ctx["ilvl"], ctx["infl"]) == ("Ring", "Coral Ring", 50, ["shaper"])
    assert core.parse_item_context(db, "Rarity: Rare\nUnknown Thing\n--------\n") is None
    target = {"key": ("NoSuchGroup|x", "prefix"), "best": 1, "rules": ["saved"]}
    assert core.resolve_target(db, target, ctx, {}) == []
    assert core.resolve_target(db, target, None, {}) == ["saved"]


# ---------------- карты ----------------
SPEED = '{ Prefix Modifier "Fleet" (Tier: 1) }\n25(20-30)% increased Monster Attack Speed'
REGEN = '{ Suffix Modifier "of Smothering" (Tier: 1) }\nPlayers cannot Regenerate Life, Mana or Energy Shield'


def a_map(*mods, rarity="Rare", quantity=90):
    return (f"Item Class: Maps\nRarity: {rarity}\nDoom Pit\nStrand Map\n--------\nMap Tier: 16\n"
            f"Item Quantity: +{quantity}% (augmented)\nMonster Pack Size: +30% (augmented)\n--------\n"
            "Item Level: 83\n--------\n" + "\n".join(mods) + "\n")


@pytest.fixture(scope="module")
def known(db):
    return {e["key"] for e in maps.vocabulary(db)}


@pytest.mark.parametrize("mods, custom, mins, expected", [
    ([SPEED], [], {}, (True, "map_ok")),
    ([SPEED, REGEN], [], {}, (False, "map_banned")),
    ([SPEED], ["ATTACK speed"], {}, (False, "map_banned")),
    ([SPEED], ["   "], {}, (True, "map_ok")),
    ([SPEED], [], {"quantity": 90}, (True, "map_ok")),
    ([SPEED], [], {"quantity": 91}, (False, "map_low")),
    ([SPEED], [], {"scarabs": 1}, (True, "map_ok")),  # минимум из старых настроек
    (['{ Prefix Modifier "New" }\nSomething nobody has seen before'], [], {}, (True, "map_ok_unknown")),
    ([], [], {}, (None, "unreadable"))])
def test_check_map(known, mods, custom, mins, expected):
    banned = {maps.line_key("Players cannot Regenerate Life, Mana or Energy Shield")}
    assert banned <= known
    assert maps.check_map(a_map(*mods), banned, custom, mins, known)[:2] == expected


@pytest.mark.parametrize("text, expected", [
    ("", (None, "map_not_map")), (ring(LIFE_T1), (None, "map_not_map")),
    (a_map(rarity="Normal"), (False, "map_normal")),
    (a_map() + "--------\nUnidentified\n", (False, "map_unid"))])
def test_check_map_special_items(known, text, expected):
    assert maps.check_map(text, set(), [], {}, known)[:2] == expected


# ---------------- блокировка кликов ----------------
@pytest.fixture
def tracking(app, pch, monkeypatch):
    """Слежение включено, на переднем плане окно игры (подмена)."""
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: True)
    app.v_text.set("maximum life")
    app.toggle()
    app.cfg = {**app.cfg, "kind": "normal", "text": "maximum life", "mode": "any", "logic": "any",
               "poe_only": True, "sound": True, "speed": "fast", "currency": "Chaos Orb"}
    assert app.active
    return app


@pytest.mark.parametrize("state", ["locked", "busy"])
def test_click_is_swallowed_as_a_pair(tracking, state):
    setattr(tracking, state, True)
    assert swallowed(tracking, DOWN)
    setattr(tracking, state, False)  # даже если разблокировали между нажатием и отпусканием
    assert swallowed(tracking, UP)
    assert not swallowed(tracking, UP)
    assert not swallowed(tracking, DOWN)


def test_click_passes_when_not_blocked(tracking):
    assert not swallowed(tracking, DOWN) and not swallowed(tracking, UP)
    tracking.locked = True
    assert not swallowed(tracking, RIGHT_DOWN)


def test_click_passes_when_tracking_is_off(tracking):
    tracking.toggle()
    tracking.locked = tracking.busy = True
    assert not swallowed(tracking, DOWN) and not swallowed(tracking, UP)


@pytest.mark.parametrize("poe_only, expected", [(True, False), (False, True)])
def test_click_outside_the_game(tracking, pch, monkeypatch, poe_only, expected):
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: False)
    tracking.cfg["poe_only"] = poe_only
    tracking.locked = True
    assert swallowed(tracking, DOWN) is expected


def test_f9_unlocks(tracking):
    tracking.locked = True
    tracking.unlock()
    assert not swallowed(tracking, DOWN)
    assert tracking.status.cget("text") == tracking.t("st_unlocked")


def test_only_left_release_in_game_starts_reading(tracking, pch, monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(tracking, "read_and_check", started.set)
    left, right = pch.mouse.Button.left, pch.mouse.Button.right
    tracking.on_click(1, 1, left, True)
    tracking.on_click(1, 1, right, False)
    tracking.busy = True
    tracking.on_click(1, 1, left, False)
    tracking.busy = False
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: False)
    tracking.on_click(1, 1, left, False)
    assert not started.wait(0.05) and not tracking.busy
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: True)
    tracking.on_click(1, 1, left, False)
    assert started.wait(2) and tracking.busy


# ---------------- чтение предмета после клика ----------------
@pytest.fixture
def reading(tracking, pch, monkeypatch):
    monkeypatch.setitem(pch.SPEEDS, "fast", {"first": 0, "gap": 0, "poll": 0.01, "retry": 0, "max": 0.1})
    tracking.last_text = "old"
    tracking.logs = []
    monkeypatch.setattr(pch, "log", tracking.logs.append)
    return tracking


def test_found_mod_blocks_and_beeps_once(reading, fakes, root):
    fakes.item_text = ring('{ Prefix Modifier "Virile" (Tier: 1) }\n+105(100-114) to maximum Life')
    reading.read_and_check()
    root.update()
    assert reading.locked and not reading.busy and reading.rolls == 1
    assert fakes.beeps == 1 and fakes.copies == 1
    assert "STOP!" in reading.status.cget("text")
    assert any(re.search(r"\d+ мс", line) for line in reading.logs)  # в логе язык прежний


def test_missed_mod_keeps_rolling(reading, fakes, root):
    fakes.item_text = ring(FIRE)
    reading.read_and_check()
    root.update()
    assert not reading.locked and not reading.busy and fakes.beeps == 0
    assert reading.status.cget("text").startswith("#1:") and "Chaos Orb" in reading.status.cget("text")


def test_sound_can_be_turned_off(reading, fakes):
    reading.cfg["sound"] = False
    fakes.item_text = ring(LIFE_T1)
    reading.read_and_check()
    assert reading.locked and fakes.beeps == 0


def test_empty_clipboard_is_reported(reading, fakes, root):
    reading.read_and_check()
    root.update()
    assert not reading.locked and not reading.busy and reading.rolls == 0
    assert reading.status.cget("text") == reading.t("not_copied")


def test_target_from_list_is_checked(reading, fakes):
    pick_mod(reading, "maximum Life", 1)
    reading.add_target()
    fakes.item_text = ring(LIFE_T3)
    reading.read_and_check()
    assert not reading.locked
    fakes.item_text = ring(LIFE_T2)
    reading.read_and_check()
    assert reading.locked


def test_map_roll(reading, fakes, root):
    cfg = {**reading.cfg, "kind": "map", "banned": frozenset(), "custom": ("regenerate",),
           "mins": {"quantity": 80}}
    reading.cfg = cfg
    fakes.item_text = a_map(SPEED, REGEN)
    reading.read_and_check()
    root.update()
    assert not reading.locked and "Regenerate" in reading.status.cget("text")
    reading.cfg = cfg  # root.update() мог обновить настройки по таймеру
    fakes.item_text = a_map(SPEED)
    reading.read_and_check()
    root.update()
    assert reading.locked and "STOP!" in reading.status.cget("text")
    assert re.search(r"\[\d+ ms\]", reading.status.cget("text"))


def test_baseline_is_taken_from_item(reading, fakes):
    fakes.item_text = "baseline"
    reading.real_take_baseline()
    assert reading.last_text == "baseline" and not reading.busy


def test_program_never_clicks():
    """Программа не должна уметь нажимать мышь сама."""
    for path in ROOT.glob("poe_*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\bmouse_event\b|SendInput|mouse\.Controller|mouse\.click|pyautogui", source), path.name
