"""Проверка предметов и карт, блокировка кликов, чтение предмета после клика."""
import re
import threading

import pyperclip
import pytest
from conftest import ROOT, SECRET_PATH, FakeClock, pick_mod, require_db, swallowed

import poe_core as core
import poe_maps as maps
from poe_theme import OK, TXT, WARN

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


# ---------------- Alchemy + Scouring: клик без изменений и опоздавший ответ (1.1.1) ----------------
ALCH = "Alchemy + Scouring"
BOTH = pytest.mark.parametrize("kind", ["normal", "map"])
BAD = {"normal": ring(FIRE), "map": a_map(SPEED, REGEN)}
BAD2 = {"normal": ring(LIFE_T3.replace("Life", "Mana").replace("life", "mana")), "map": a_map(REGEN)}
GOOD = {"normal": ring(LIFE_T1), "map": a_map(SPEED)}
NORMAL = {"normal": ring(rarity="Normal"), "map": a_map(rarity="Normal")}
MAGIC = {"normal": ring(FIRE, rarity="Magic"), "map": a_map(REGEN, rarity="Magic")}


class Threads:
    """Вместо модуля threading: проверка клика идёт прямо в тесте, остальные потоки настоящие."""

    def __init__(self):
        self.inline = False   # следующий поток выполнить на месте
        self.deferred = None  # список: сюда складываем потоки, не запуская
        self.started = []

    def __getattr__(self, name):
        return getattr(threading, name)

    def Thread(self, *args, **kw):
        thread = threading.Thread(*args, **kw)
        run = thread.start

        def start():
            if self.inline:
                self.inline = False
                thread.run()
            elif self.deferred is not None:
                self.deferred.append(run)
            else:
                run()
            if thread.ident:
                self.started.append(thread)
        thread.start = start
        return thread

    def join(self, timeout=5):
        for thread in self.started:
            thread.join(timeout)


class Click:
    """Клик по предмету через on_click: поддельное время, настоящие скорости, предмет меняется по расписанию."""

    def __init__(self, app, pch, fakes, monkeypatch):
        self.app, self.pch, self.fakes = app, pch, fakes
        self.clock = FakeClock(owner=threading.current_thread())
        self.threads = Threads()
        monkeypatch.setattr(pch, "threading", self.threads)
        monkeypatch.setattr(pch, "time", self.clock)
        monkeypatch.setattr(pch, "log", app.logs.append)
        self.reads = []       # когда началось каждое чтение, секунды от клика
        self.blocked = []     # проглочена ли ЛКМ в этот момент
        self.answers = {}     # номер чтения -> (текст в буфере, результат copy_item)
        fakes.on_copy = self.on_copy

    def setup(self, kind, before, currency=ALCH, speed="fast"):
        self.app.cfg = {**self.app.cfg, "kind": kind, "text": "maximum life", "mode": "any", "logic": "any",
                        "banned": frozenset(), "custom": ("regenerate",), "mins": {}, "speed": speed,
                        "sound": True, "currency": currency, "poe_only": True}
        self.cfg = self.app.cfg
        self.app.last_text = self.fakes.item_text = self.before = before
        return self

    def note_block(self):  # при выключенном слежении ЛКМ и не должна блокироваться
        self.blocked.append(not self.app.active or (swallowed(self.app, DOWN) and swallowed(self.app, UP)))

    def on_copy(self, gap):
        self.note_block()
        if threading.current_thread() is not self.clock.owner:  # эталон, а не чтение после клика
            self.fakes.item_text = self.item
            return
        self.reads.append(self.clock.now - self.start)
        self.clock.sleep(gap * 7.6)  # столько длится настоящий copy_item
        text, self.fakes.copy_ok = self.answers.get(len(self.reads), (self.item, True))
        self.fakes.item_text = text

    def __call__(self, *changes):
        """changes: (через сколько секунд, новый предмет)."""
        self.item = self.app.last_text or self.before
        self.start, self.app.cfg = self.clock.now, self.cfg
        self.reads.clear()
        self.blocked.clear()
        for delay, text in changes:
            self.clock.at(delay, lambda text=text: setattr(self, "item", text))
        assert not swallowed(self.app, DOWN) and not swallowed(self.app, UP), "клик должен пройти"
        self.threads.inline = True
        self.app.on_click(1, 1, self.pch.mouse.Button.left, False)
        assert not self.threads.inline, "клик не запустил проверку"
        self.took = self.clock.now - self.start
        self.threads.join()
        assert not self.app.busy
        assert all(self.blocked), "ЛКМ должна глотаться до конца проверки"
        self.app.root.update()
        return self

    def status(self):
        return self.app.status.cget("text"), self.app.status_state[3]


@pytest.fixture
def roll(tracking, pch, fakes, monkeypatch):
    tracking.logs = []
    return Click(tracking, pch, fakes, monkeypatch)


def double_f6(roll):
    """Стоп и старт; потоку эталона даём время сделать всё, что он может, посреди проверки."""
    app = roll.app
    app.toggle()
    app.toggle()
    assert app.active
    roll.threads.join(0.2)
    roll.note_block()


def lines(app, start):
    return [line for line in app.logs if line.startswith(start)]


def test_alch_scour_is_offered_in_both_modes(pch):
    assert pch.ALCH_SCOUR == ALCH
    assert pch.ALCH_SCOUR in pch.ITEM_CRAFTS and pch.ALCH_SCOUR in pch.MAP_CRAFTS
    assert (pch.LATE_AFTER, pch.LATE_RETRY, pch.SETTLE) == (0.6, 0.25, 0.6)


@pytest.mark.parametrize("kind, currency, item, key", [
    ("normal", ALCH, NORMAL, "unchanged_normal"), ("map", ALCH, NORMAL, "unchanged_normal"),
    ("map", "Chaos Orb", NORMAL, "unchanged_normal"), ("normal", "Chaos Orb", NORMAL, "unchanged"),
    ("normal", ALCH, BAD, "unchanged_rare"), ("map", ALCH, BAD, "unchanged_rare"),
    ("normal", ALCH, MAGIC, "unchanged_rare"), ("map", ALCH, MAGIC, "unchanged_rare"),
    ("normal", "Chaos Orb", BAD, "unchanged"), ("map", "Chaos Orb", BAD, "unchanged")])
def test_unchanged_item_explains_what_to_do(roll, pch, fakes, kind, currency, item, key):
    app = roll.setup(kind, item[kind], currency).app
    assert pch.idle_status(app.cfg, item[kind]) == key
    roll()
    assert roll.status() == (app.t(key), WARN)
    assert app.rolls == 0 and not app.locked and fakes.beeps == 0
    assert app.unresolved and app.last_text == item[kind]


@BOTH
def test_idle_status_of_other_rarities(pch, kind):
    for text in ("", "random text", ring(rarity="Unique")):
        assert pch.idle_status({"kind": kind, "currency": ALCH}, text) == "unchanged"


@BOTH
@pytest.mark.parametrize("speed", ["fast", "safe"])
def test_unchanged_item_reads_rarely_but_blocks_as_long(roll, pch, kind, speed):
    p = pch.SPEEDS[speed]
    roll.setup(kind, BAD[kind], speed=speed)()
    assert len(roll.reads) <= 9
    assert roll.took >= p["max"], "блокировка не короче прежней"
    assert roll.reads[-1] >= p["max"] - 1e-6, "последнее чтение не раньше срока"
    assert roll.took <= p["max"] + 3 * (p["gap"] * 7.6 + p["poll"])


@BOTH
@pytest.mark.parametrize("speed, limit", [("fast", 0.17), ("safe", 0.56)])
def test_ordinary_roll_is_one_read_without_extra_delay(roll, kind, speed, limit):
    app = roll.setup(kind, BAD[kind], "Chaos Orb", speed).app
    roll((0.03, BAD2[kind]))
    assert len(roll.reads) == 1 and roll.took <= limit
    assert app.rolls == 1 and not app.unresolved and not app.locked
    assert roll.status()[0].startswith("#1:") and roll.status()[1] == TXT


@BOTH
def test_answer_in_the_last_moment_is_seen(roll, pch, kind):
    app = roll.setup(kind, BAD[kind]).app
    roll((pch.SPEEDS["fast"]["max"] - 0.01, GOOD[kind]))
    assert app.locked and app.rolls == 1


@BOTH
@pytest.mark.parametrize("currency", [ALCH, "Chaos Orb"])
def test_scoured_item(roll, fakes, kind, currency):
    app = roll.setup(kind, BAD[kind], currency).app
    roll((0.03, NORMAL[kind]))
    text, color = roll.status()
    if kind == "map" or currency == ALCH:
        assert text == app.t("scoured")
    else:
        assert text.startswith("#1:")
    assert color == TXT and app.rolls == 1 and len(roll.reads) == 1
    assert not app.locked and fakes.beeps == 0 and not app.unresolved


@BOTH
def test_scour_alchemy_cycle_ends_with_stop(roll, fakes, kind):
    app = roll.setup(kind, BAD[kind]).app
    for item in (NORMAL, BAD2, NORMAL):
        roll((0.03, item[kind]))
        assert len(roll.reads) == 1 and not app.locked
    roll((0.03, GOOD[kind]))
    assert app.locked and app.rolls == 4 and fakes.beeps == 1
    assert "STOP!" in roll.status()[0] and roll.status()[1] == OK


@BOTH
def test_last_empty_read_does_not_hide_earlier_ones(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    roll()
    last = len(roll.reads)
    app.unresolved, app.logs[:] = False, []
    roll.answers = {n: ("", True) for n in range(last - 1, last + 5)}
    roll()
    assert roll.status() == (app.t("unchanged_rare"), WARN)
    assert app.unresolved and app.rolls == 0 and app.last_text == BAD[kind]
    assert not lines(app, "ОШИБКА")


@BOTH
def test_never_read_item_is_not_copied(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    roll.answers = {n: ("", True) for n in range(1, 50)}
    roll()
    assert roll.status() == (app.t("not_copied"), WARN)
    assert app.unresolved and app.rolls == 0 and app.last_text == BAD[kind]
    assert len(lines(app, "ОШИБКА: предмет не скопирован")) == 1


@BOTH
def test_item_that_already_matches_still_stops(roll, fakes, kind):
    app = roll.setup(kind, GOOD[kind]).app
    roll()
    assert app.locked and fakes.beeps == 1 and app.rolls == 0
    assert "STOP!" in roll.status()[0] and roll.status()[1] == OK


@pytest.mark.parametrize("kind, text, key", [("normal", "random text", "res_unreadable"),
                                             ("map", ring(LIFE_T1), "res_map_not_map")])
def test_unchanged_unreadable_text_shows_read_error(roll, kind, text, key):
    app = roll.setup(kind, text).app
    roll()
    assert roll.status()[0].startswith(app.t(key)) and roll.status()[1] == WARN
    assert not app.locked and app.rolls == 0


@BOTH
def test_item_seen_only_in_early_reads_is_not_copied(roll, pch, kind):
    """После 0,6 с предмет ни разу не прочитан: сказать, что он не изменился, нельзя."""
    app = roll.setup(kind, BAD[kind]).app
    roll.answers = {n: ("", True) for n in range(2, 50)}
    roll()
    assert roll.reads[0] < pch.LATE_AFTER
    assert roll.status() == (app.t("not_copied"), WARN)
    assert app.unresolved and app.rolls == 0 and app.last_text == BAD[kind]


# ---------------- F6 во время проверки ----------------
@pytest.mark.parametrize("f6, good", [(0.02, 0.3), (0.3, 0.5), (1.0, 1.3), (0.3, 1.99)])
def test_restart_during_check_keeps_block_and_stop(roll, fakes, monkeypatch, f6, good):
    app = roll.setup("normal", BAD["normal"]).app
    monkeypatch.setattr(app, "take_baseline", app.real_take_baseline)
    roll.clock.at(f6, lambda: double_f6(roll))
    roll((good, GOOD["normal"]))
    assert app.active and app.locked and fakes.beeps == 1
    assert "STOP!" in roll.status()[0] and roll.status()[1] == OK


@pytest.mark.parametrize("late", [False, True], ids=["thread-first", "click-first"])
def test_click_right_after_start(roll, monkeypatch, late):
    """Клик до того, как поток эталона начал работать: либо проглочен, либо проверен, но не потерян."""
    app = roll.setup("normal", BAD["normal"]).app
    monkeypatch.setattr(app, "take_baseline", app.real_take_baseline)
    app.toggle()
    roll.item, roll.start = BAD["normal"], roll.clock.now
    roll.threads.deferred = []
    app.toggle()
    waiting, roll.threads.deferred = roll.threads.deferred, None

    def baseline():
        threads = set(threading.enumerate())
        for start in waiting:
            start()
        for thread in set(threading.enumerate()) - threads:
            roll.threads.started.append(thread)
            thread.join(0.2)

    if swallowed(app, DOWN):
        assert swallowed(app, UP)
        baseline()
        roll.threads.join()
        app.root.update()
        assert app.last_text == BAD["normal"]
    elif late:
        roll.clock.at(0.3, baseline)
    else:
        baseline()
    roll((0.5, GOOD["normal"]))
    assert app.locked and "STOP!" in roll.status()[0]


def test_click_is_swallowed_while_baseline_is_read(roll, pch, fakes, monkeypatch):
    app = roll.setup("normal", BAD["normal"]).app
    monkeypatch.setattr(app, "take_baseline", app.real_take_baseline)
    inside, go = threading.Event(), threading.Event()
    fakes.on_copy = lambda _gap: (inside.set(), go.wait(5))
    app.toggle()
    app.toggle()
    try:
        assert inside.wait(5)
        started = len(roll.threads.started)
        assert swallowed(app, DOWN) and swallowed(app, UP)
        app.on_click(1, 1, pch.mouse.Button.left, False)
        assert len(roll.threads.started) == started, "проверка поверх чтения эталона"
    finally:
        go.set()
        roll.threads.join()
    assert app.last_text == BAD["normal"]
    assert not swallowed(app, DOWN) and not swallowed(app, UP)


@BOTH
@pytest.mark.parametrize("item", [GOOD, BAD2], ids=["good", "bad"])
def test_stop_during_check_cancels_the_result(roll, fakes, kind, item):
    app = roll.setup(kind, BAD[kind]).app
    roll.clock.at(0.3, app.toggle)
    roll((0.5, item[kind]))
    assert not app.active and not app.locked and fakes.beeps == 0
    assert "STOP" not in roll.status()[0]
    if item is GOOD:
        assert roll.status()[0] == app.t("st_off")


# ---------------- буфер обмена недоступен ----------------
@pytest.fixture
def broken_clipboard(roll, fakes, monkeypatch):
    """break_until(чем, сколько секунд): copy и paste бросают исключение pyperclip."""
    def break_until(names, seconds, hang=0):
        def broken(real):
            def call(*args):
                if roll.clock.now - roll.start < seconds:
                    roll.note_block()
                    roll.clock.sleep(hang)
                    raise pyperclip.PyperclipException(SECRET_PATH)
                return real(*args)
            return call
        roll.start = roll.clock.now
        for name in names:
            monkeypatch.setattr(pyperclip, name, broken(getattr(pyperclip, name)))
    return break_until


CLIPBOARD = pytest.mark.parametrize("names", [("copy",), ("paste",), ("copy", "paste")], ids="+".join)


def check_error_log(app):
    text = "\n".join(app.logs)
    assert text.count("PyperclipException") == 1, "тип ошибки ровно один раз за клик"
    assert "Secret" not in text and "Users" not in text


@BOTH
@CLIPBOARD
def test_unavailable_clipboard_blocks_until_deadline(roll, pch, fakes, broken_clipboard, kind, names):
    app = roll.setup(kind, BAD[kind]).app
    fakes.clipboard = GOOD[kind]  # осталось в буфере с прошлого раза: это не ролл
    broken_clipboard(names, 60)
    roll()
    assert roll.blocked and roll.took >= pch.SPEEDS["fast"]["max"]
    assert roll.status() == (app.t("not_copied"), WARN)
    assert app.rolls == 0 and not app.locked and app.last_text == BAD[kind]
    check_error_log(app)


@CLIPBOARD
def test_slow_clipboard_errors_do_not_add_up(roll, pch, broken_clipboard, names):
    """pyperclip сам ждёт занятый буфер до 0,5 с: ЛКМ не должна из-за этого висеть много секунд."""
    app = roll.setup("normal", BAD["normal"]).app
    broken_clipboard(names, 60, hang=0.5)
    roll()
    limit = pch.SPEEDS["fast"]["max"]
    assert limit <= roll.took <= limit + 1.5
    assert roll.status() == (app.t("not_copied"), WARN)


@BOTH
@CLIPBOARD
def test_clipboard_that_recovers_in_time(roll, broken_clipboard, kind, names):
    app = roll.setup(kind, BAD[kind]).app
    broken_clipboard(names, 1.0)
    roll((0.03, GOOD[kind]))
    assert app.locked and app.rolls == 1 and "STOP!" in roll.status()[0]
    check_error_log(app)


@CLIPBOARD
def test_baseline_survives_unavailable_clipboard(roll, broken_clipboard, names):
    app = roll.setup("normal", BAD["normal"]).app
    app.last_text, roll.item = "", BAD["normal"]
    broken_clipboard(names, 60)
    app.real_take_baseline()
    assert app.last_text == "" and not app.busy
    check_error_log(app)


# ---------------- испорченное копирование ----------------
@BOTH
def test_text_of_broken_copy_is_thrown_away(roll, kind):
    """Без Alt игра отдаёт текст без заголовков модов: это не новый ролл."""
    app = roll.setup(kind, BAD[kind]).app
    plain = re.sub(r"\{.*\}\n", "", GOOD[kind])
    roll.answers = {1: (plain, False)}
    roll((0.03, GOOD[kind]))
    assert len(roll.reads) == 2 and app.rolls == 1
    assert app.last_text == GOOD[kind] and app.locked


@BOTH
def test_only_broken_copies_are_not_copied(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    roll.answers = {n: (GOOD[kind], False) for n in range(1, 50)}
    roll()
    assert roll.status() == (app.t("not_copied"), WARN)
    assert app.rolls == 0 and not app.locked and app.last_text == BAD[kind]


def test_grab_waits_for_late_text_of_broken_copy(main_app, pch, fakes, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(pch, "time", clock)
    fakes.copy_ok = False
    clock.at(0.05, lambda: fakes.set_clipboard("late"))
    start = clock.now
    assert main_app.grab(0, 0.01) == ""
    assert fakes.clipboard == "late" and clock.now - start >= 0.05 - 1e-6
    fakes.copy_ok = True


# ---------------- опоздавший ответ ----------------
@BOTH
@pytest.mark.parametrize("first, second, stop", [(BAD2, GOOD, True), (GOOD, BAD2, False)],
                         ids=["second-good", "second-bad"])
def test_late_answer_is_followed_by_control_read(roll, pch, fakes, kind, first, second, stop):
    app = roll.setup(kind, BAD[kind]).app
    roll()
    assert app.unresolved
    app.logs.clear()
    roll((0.02, first[kind]), (0.4, second[kind]))  # ответ на прошлый клик, затем на текущий
    assert len(roll.reads) == 2 and roll.reads[1] >= pch.SETTLE - 1e-6
    assert app.last_text == second[kind] and app.locked is stop and fakes.beeps == stop
    assert not app.unresolved
    assert lines(app, "контрольное чтение") == ["контрольное чтение: предмет изменился ещё раз: True"]


@BOTH
@pytest.mark.parametrize("answer", [("", True), (BAD2["normal"], False)], ids=["empty", "broken"])
def test_failed_control_read_keeps_the_first_text(roll, kind, answer):
    app = roll.setup(kind, BAD[kind]).app
    app.unresolved = True
    roll.answers = {2: answer}
    roll((0.02, GOOD[kind]))
    assert len(roll.reads) == 2
    assert app.locked and app.last_text == GOOD[kind] and not app.unresolved


@BOTH
def test_control_read_without_second_change(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    app.unresolved = True
    roll((0.02, BAD2[kind]))
    assert len(roll.reads) == 2 and app.rolls == 1 and not app.unresolved
    assert lines(app, "контрольное чтение") == ["контрольное чтение: предмет изменился ещё раз: False"]
    app.logs.clear()
    roll((0.02, BAD[kind]))
    assert len(roll.reads) == 1 and not lines(app, "контрольное чтение")  # дальше обычная скорость


@BOTH
def test_first_roll_needs_no_control_read(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    app.unresolved, app.last_text = True, ""
    roll()
    assert len(roll.reads) == 1 and roll.reads[0] >= 0.7
    assert app.rolls == 1 and not app.unresolved


def test_new_start_forgets_the_last_click(tracking):
    tracking.unresolved = True
    tracking.toggle()
    assert not tracking.unresolved
    tracking.unresolved = True
    tracking.toggle()
    assert tracking.active and not tracking.unresolved


# ---------------- лог и состояние клавиш при клике ----------------
@BOTH
def test_click_and_read_are_logged(roll, kind):
    app = roll.setup(kind, BAD[kind]).app
    roll.fakes.mods = (True, True)
    roll()
    assert lines(app, "клик:") == ["клик: Alt зажат, Shift зажат, предмет до клика: Rare"]
    line, = lines(app, "чтение:")
    match = re.fullmatch(r"чтение: попыток (\d+), предмет изменился: False \(.+\), сейчас: Rare", line)
    assert match and int(match[1]) == len(roll.reads)
    app.logs.clear()
    app.unresolved = False
    roll((0.02, NORMAL[kind]))
    line, = lines(app, "чтение:")
    assert line.startswith("чтение: попыток 1, предмет изменился: True") and line.endswith("сейчас: Normal")


def test_click_log_tells_modifiers_apart(roll):
    app = roll.setup("normal", BAD["normal"]).app
    for mods in ((False, False), (True, False), (False, True), (True, True)):
        roll.fakes.mods = mods
        app.last_text, app.unresolved = BAD["normal"], False
        roll((0.02, BAD2["normal"]))
    found = lines(app, "клик:")
    assert len(set(found)) == 4 and all(line.endswith("предмет до клика: Rare") for line in found)


@pytest.mark.parametrize("before", ["", "password: hunter2"], ids=["empty", "foreign"])
def test_unknown_item_before_click_is_a_question_mark(roll, before):
    app = roll.setup("normal", before).app
    app.last_text = before
    roll((0.02, BAD["normal"]))
    line, = lines(app, "клик:")
    assert line.endswith("предмет до клика: ?")
    assert "hunter2" not in "\n".join(app.logs)


def test_modifiers_are_remembered_only_for_passed_clicks(tracking, pch, fakes, monkeypatch):
    fakes.mods = (True, False)
    assert not swallowed(tracking, DOWN) and tracking.click_mods == (True, False)
    fakes.mods = (False, True)
    assert not swallowed(tracking, UP) and tracking.click_mods == (True, False)
    tracking.busy = True
    assert swallowed(tracking, DOWN) and swallowed(tracking, UP)
    assert tracking.click_mods == (True, False)
    tracking.busy = False
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: False)
    assert not swallowed(tracking, DOWN) and tracking.click_mods == (True, False)
    monkeypatch.setattr(pch, "poe_is_foreground", lambda: True)
    tracking.toggle()
    assert not swallowed(tracking, DOWN) and tracking.click_mods == (True, False)
    assert fakes.copies == 0


# ---------------- выход ----------------
def test_close_stops_watch_and_waits_for_copying(start_app, fakes):
    a = start_app({"lang": "en"})
    watch, alive = a.key_watch, []
    assert watch.started and not watch.stopped
    fakes.on_finish = lambda: alive.append(bool(a.root.winfo_exists()))
    a.close()
    assert watch.stopped and alive == [True] and not a.root.winfo_exists()


def test_close_without_watch(start_app, pch, fakes, monkeypatch):
    monkeypatch.setattr(pch, "start_modifier_watch", lambda: None)
    a = start_app({"lang": "en"})
    assert a.key_watch is None
    a.close()
    assert fakes.finishes == 1 and not a.root.winfo_exists()


def test_program_never_clicks():
    """Программа не должна уметь нажимать мышь сама."""
    for path in ROOT.glob("poe_*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\bmouse_event\b|SendInput|mouse\.Controller|mouse\.click|pyautogui", source), path.name
