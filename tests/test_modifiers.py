"""Копирование предмета не мешает клавишам человека: Alt и Ctrl, метка своих нажатий, замок, слушатель.

Клавиатура поддельная: отдельно помним, что видит Windows и что физически держит человек. Наш up снимает
клавишу для Windows, даже если палец её держит, и именно эту ошибку версии 1.1.0 тесты ловят.
"""
import importlib.util
import random
import threading
from types import SimpleNamespace

import pytest
from conftest import ROOT, SECRET_PATH, FakeClock, FakeListener

import poe_core as core

LCTRL, RCTRL, LALT, RALT, SHIFT = 0xA2, 0xA3, 0xA4, 0xA5, 0x10
LSHIFT, RSHIFT = 0xA0, 0xA1
MODS = (LCTRL, RCTRL, LALT, RALT)
CTRL, ALT, C = 0x1D, 0x38, 0x2E  # аппаратные коды, которые шлёт программа
VK_OF = {CTRL: LCTRL, ALT: LALT, C: 0x43}
GENERIC = {0x10: (LSHIFT, RSHIFT), 0x11: (LCTRL, RCTRL), 0x12: (LALT, RALT)}
DOWN, UP = False, True
PLAIN = [(CTRL, DOWN), (ALT, DOWN), (C, DOWN), (C, UP), (ALT, UP), (CTRL, UP)]  # как в 1.1.0
GAP = 0.03
PAIR = pytest.mark.parametrize("scan, vk", [(ALT, LALT), (CTRL, LCTRL)], ids=["alt", "ctrl"])


class Keyboard:
    def __init__(self, module, monkeypatch):
        self.module, self.clock = module, FakeClock()
        self.windows, self.human = set(), set()
        self.sent = []        # что отправила программа: (код, отпускание)
        self.hook = True      # работает ли слушатель
        self.before = []      # [(код, отпускание), действие]: гонка прямо перед нашим событием
        self.after = []       # то же сразу после него
        self.full = None      # были ли Ctrl и Alt зажаты всё время, пока зажата C
        monkeypatch.setattr(module, "_key", self.program_key)
        monkeypatch.setattr(module, "_is_down", self.is_down)
        monkeypatch.setattr(module, "time", self.clock)

    def is_down(self, vk):
        return any(k in self.windows for k in GENERIC.get(vk, (vk,)))

    def event(self, vk, up, extra):
        (self.windows.discard if up else self.windows.add)(vk)
        both = self.is_down(0x11) and self.is_down(0x12)
        if vk == VK_OF[C] and not up:
            self.full = both
        elif vk != VK_OF[C] and VK_OF[C] in self.windows:
            self.full = self.full and both
        if self.hook:
            system = self.is_down(0x12) or vk in (LALT, RALT)  # с Alt Windows шлёт WM_SYSKEY*
            msg = (0x104 if system else 0x100) + up
            data = SimpleNamespace(vkCode=vk, scanCode=0, flags=0, time=0, dwExtraInfo=extra)
            assert self.module._on_key_event(msg, data) is False

    @staticmethod
    def run(actions, key):
        for item in [a for a in actions if a[0] == key][:1]:
            actions.remove(item)
            item[1]()

    def program_key(self, scan, up=False):
        up = bool(up)
        self.run(self.before, (scan, up))
        self.sent.append((scan, up))
        self.event(VK_OF[scan], up, core.OWN_KEYS)
        self.run(self.after, (scan, up))

    def press(self, vk, extra=None):  # у pynput отсутствие метки - None
        self.human.add(vk)
        self.event(vk, False, extra)

    def release(self, vk, extra=None):
        self.human.discard(vk)
        self.event(vk, True, extra)

    def mods(self, state):
        return {vk for vk in MODS if vk in state}

    def check_released(self):
        """Главное требование: Windows видит ровно те клавиши, которые держит человек."""
        assert self.mods(self.windows) == self.mods(self.human)
        assert VK_OF[C] not in self.windows


@pytest.fixture
def copy(fakes):
    return fakes.real["copy_item"]


@pytest.fixture
def kb(fakes, monkeypatch):
    keyboard = Keyboard(core, monkeypatch)
    yield keyboard
    assert {scan for scan, _ in keyboard.sent} <= {CTRL, ALT, C}, "программа шлёт только Ctrl, Alt и C"


def fresh_core(name="poe_core_copy"):
    """Отдельная копия модуля: finish_copying забирает замок навсегда."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "poe_core.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------- таблица 3.1 ----------------
@pytest.mark.parametrize("held, sent", [
    ([LALT], [(CTRL, DOWN), (C, DOWN), (C, UP), (CTRL, UP)]),
    ([RALT], [(CTRL, DOWN), (C, DOWN), (C, UP), (CTRL, UP)]),
    ([LCTRL], [(ALT, DOWN), (C, DOWN), (C, UP), (ALT, UP)]),
    ([RCTRL], [(ALT, DOWN), (C, DOWN), (C, UP), (ALT, UP)]),
    ([LCTRL, LALT], [(C, DOWN), (C, UP)]),
    ([RCTRL, RALT], [(C, DOWN), (C, UP)]),
    ([], PLAIN)], ids=["alt", "right-alt", "ctrl", "right-ctrl", "both", "both-right", "none"])
@pytest.mark.parametrize("hook", [True, False], ids=["hook", "no-hook"])
def test_held_keys_are_not_touched(kb, copy, held, sent, hook):
    kb.hook = hook
    for vk in held:
        kb.press(vk)
    assert copy(GAP) is True
    assert kb.sent == sent and kb.full
    kb.check_released()


def test_many_copies_keep_alt_down(kb, copy):
    kb.press(LALT)
    assert all(copy(GAP) for _ in range(20))
    assert kb.is_down(LALT) and all(scan != ALT for scan, _ in kb.sent)
    kb.release(LALT)
    kb.check_released()


def test_autorepeat_of_held_alt_changes_nothing(kb, copy):
    kb.press(LALT)
    for i in range(1, 8):
        kb.clock.at(i * GAP, lambda: kb.press(LALT))
    assert copy(GAP) is True
    assert all(scan != ALT for scan, _ in kb.sent)
    kb.check_released()


@PAIR
def test_key_released_by_human_before_c(kb, copy, scan, vk):
    """C ещё не нажата: программа может дожать клавишу сама, тогда сочетание целое, иначе False."""
    kb.press(vk)
    kb.after.append([(CTRL if scan == ALT else ALT, DOWN), lambda: kb.release(vk)])
    assert copy(GAP) is kb.full
    kb.check_released()


@PAIR
def test_key_released_and_pressed_again_while_c_is_down(kb, copy, scan, vk):
    """True только если Ctrl и Alt были зажаты весь момент копирования (контракт 5.1)."""
    kb.press(vk)
    kb.after.append([(C, DOWN), lambda: (kb.release(vk), kb.clock.at(GAP, lambda: kb.press(vk)))])
    result = copy(GAP)
    kb.check_released()
    assert result is False


@PAIR
def test_key_released_right_before_c_and_pressed_right_after(kb, copy, scan, vk):
    """В сам момент нажатия C сочетания не было: игра получила обычный Ctrl+C или Alt+C."""
    kb.press(vk)
    kb.before.append([(C, DOWN), lambda: kb.release(vk)])
    kb.after.append([(C, DOWN), lambda: kb.press(vk)])
    result = copy(GAP)
    kb.check_released()
    assert result is False


@PAIR
def test_key_released_by_human_during_copy(kb, copy, scan, vk):
    kb.press(vk)
    kb.after.append([(C, DOWN), lambda: kb.release(vk)])
    assert copy(GAP) is False
    assert not kb.is_down(vk) and all(s != scan for s, _ in kb.sent), "отпущенное не восстанавливаем"
    kb.check_released()
    kb.sent.clear()
    assert copy(GAP) is True  # повтор
    assert kb.sent == PLAIN
    kb.check_released()


@pytest.mark.parametrize("moment", [DOWN, UP], ids=["own-down", "c-up"])
@PAIR
def test_key_pressed_by_human_while_ours_is_down(kb, copy, scan, vk, moment):
    kb.after.append([(scan, DOWN) if moment == DOWN else (C, UP), lambda: kb.press(vk)])
    assert copy(GAP) is True
    assert (scan, UP) not in kb.sent and kb.is_down(vk)
    kb.check_released()


@PAIR
def test_key_tapped_by_human_while_ours_is_down(kb, copy, scan, vk):
    """Up человека снял и нашу клавишу: копирование испорчено, ничего не залипло."""
    kb.after.append([(C, DOWN), lambda: (kb.press(vk), kb.release(vk))])
    assert copy(GAP) is False
    kb.check_released()


@pytest.mark.parametrize("scan, right", [(ALT, RALT), (CTRL, RCTRL)], ids=["alt", "ctrl"])
def test_right_key_pressed_while_our_left_is_down(kb, copy, scan, right):
    """Правую держит человек, левая наша: левую надо отпустить, иначе она залипнет."""
    kb.after.append([(C, DOWN), lambda: kb.press(right)])
    assert copy(GAP) is True
    assert (scan, UP) in kb.sent
    kb.check_released()


@PAIR
def test_key_pressed_exactly_at_our_release_is_returned(kb, copy, scan, vk):
    kb.before.append([(scan, UP), lambda: kb.press(vk)])  # решили отпускать, а человек уже нажал
    copy(GAP)
    assert kb.sent[-1] == (scan, DOWN) or (scan, DOWN) in kb.sent[kb.sent.index((scan, UP)):]
    assert kb.is_down(vk)
    kb.check_released()


@PAIR
def test_key_pressed_at_our_release_and_let_go_in_the_pause(kb, copy, scan, vk):
    kb.before.append([(scan, UP), lambda: (kb.press(vk), kb.clock.at(GAP / 2, lambda: kb.release(vk)))])
    copy(GAP)
    kb.check_released()


@PAIR
def test_key_let_go_exactly_when_we_return_it(kb, copy, scan, vk):
    """Человек отпустил клавишу раньше нашего возвратного down: без ещё одного up она залипнет."""
    def pressed():
        kb.press(vk)
        kb.before.append([(scan, DOWN), lambda: kb.release(vk)])
    kb.before.append([(scan, UP), pressed])
    copy(GAP)
    assert kb.sent.count((scan, UP)) == 2, "нужен ещё один up"
    kb.check_released()


# ---------------- метка и память ----------------
@pytest.mark.parametrize("extra", [None, 0, 0x1234], ids=["none", "zero", "foreign"])
def test_foreign_synthetic_press_counts_as_human(kb, copy, extra):
    """Программа переназначения клавиш тоже нажимает от имени человека."""
    kb.after.append([(C, DOWN), lambda: kb.press(LALT, extra)])
    assert copy(GAP) is True
    assert (ALT, UP) not in kb.sent
    kb.check_released()


def test_missed_release_does_not_spoil_next_copy(kb, copy):
    kb.after.append([(C, DOWN), lambda: kb.press(LALT)])
    copy(GAP)
    kb.hook = False
    kb.release(LALT)  # слушатель это событие пропустил
    kb.hook = True
    kb.sent.clear()
    assert copy(GAP) is True and kb.sent == PLAIN
    kb.check_released()


def test_filter_ignores_other_keys_and_logs_nothing(fakes, monkeypatch):
    lines = []
    monkeypatch.setattr(core, "log", lines.append)
    for vk in (0x41, 0x0D, LSHIFT, SHIFT, LALT, RCTRL):
        for msg in (0x100, 0x101, 0x104, 0x105, 0x999):
            for extra in (None, 0, core.OWN_KEYS, 2 ** 63):
                assert core._on_key_event(msg, SimpleNamespace(vkCode=vk, flags=0, dwExtraInfo=extra)) is False
    assert lines == []


@pytest.mark.parametrize("seed", range(8))
def test_random_human_actions_never_leave_stuck_keys(kb, copy, seed):
    """400 случайных копирований: ничего не залипло, True только при целом сочетании."""
    rnd = random.Random(seed)
    for step in range(50):
        for vk in MODS:
            if (rnd.random() < 0.3) != (vk in kb.human):
                (kb.release if vk in kb.human else kb.press)(vk)
        for _ in range(rnd.randrange(4)):
            vk = rnd.choice(MODS)
            kb.clock.at(rnd.uniform(0, 9 * GAP),
                        lambda vk=vk: (kb.release if vk in kb.human else kb.press)(vk))
        result = copy(GAP)
        assert result in (True, False)
        assert not result or kb.full, f"шаг {step}: True, хотя Ctrl или Alt пропадали, пока зажата C"
        kb.clock.sleep(1)  # оставшиеся действия человека
        kb.check_released()


# ---------------- ошибки и замок ----------------
@pytest.mark.parametrize("held", [[], [LALT]], ids=["none", "alt"])
@pytest.mark.parametrize("where", ["key", "sleep"])
def test_exception_in_the_middle_releases_everything(kb, copy, held, where):
    def fail():
        raise OSError("сбой")
    for vk in held:
        kb.press(vk)
    if where == "key":
        kb.before.append([(C, DOWN), fail])
    else:
        kb.after.append([(C, DOWN), lambda: kb.clock.at(GAP / 2, fail)])
    try:
        assert copy(GAP) is False
    except OSError:
        pass
    kb.check_released()
    assert copy(GAP) is True, "замок должен быть отпущен"


def test_two_copies_do_not_overlap(kb, copy):
    results, alive = [], []
    second = threading.Thread(target=lambda: results.append(copy(GAP)), daemon=True)

    def start_second():
        second.start()
        second.join(0.1)
        alive.append(second.is_alive())
    kb.after.append([(C, DOWN), start_second])
    assert copy(GAP) is True
    second.join(5)
    assert alive == [True] and results == [True]
    assert kb.sent == PLAIN * 2


def test_no_copying_after_finish(fakes, monkeypatch):
    module = fresh_core()
    kb = Keyboard(module, monkeypatch)
    assert module.copy_item(GAP) is True
    kb.sent.clear()
    module.finish_copying()
    late = threading.Thread(target=module.copy_item, args=(GAP,), daemon=True)
    late.start()
    late.join(0.2)
    assert kb.sent == []


@pytest.mark.parametrize("timeout, waits", [(5, True), (0.05, False)], ids=["waits", "gives-up"])
def test_finish_waits_for_running_copy(fakes, monkeypatch, timeout, waits):
    module = fresh_core()
    kb = Keyboard(module, monkeypatch)
    inside, go, state = threading.Event(), threading.Event(), []
    kb.after.append([(C, DOWN), lambda: (inside.set(), go.wait(5))])
    copying = threading.Thread(target=module.copy_item, args=(GAP,), daemon=True)
    copying.start()
    assert inside.wait(5)
    finish = threading.Thread(target=lambda: (module.finish_copying(timeout), state.append(set(kb.windows))),
                              daemon=True)
    finish.start()
    finish.join(0.3 if waits else 5)
    assert finish.is_alive() is waits
    go.set()
    copying.join(5)
    finish.join(5)
    assert not finish.is_alive() and not copying.is_alive()
    kb.check_released()
    if waits:
        assert state == [set()], "выход до отпускания клавиш"


# ---------------- слушатель и работа с Windows ----------------
def test_watch_starts_listener_with_our_filter(fakes, monkeypatch):
    from pynput import keyboard
    monkeypatch.setattr(keyboard, "Listener", FakeListener)
    watch = fakes.real["start_modifier_watch"]()
    assert watch.started and watch.event_filter is core._on_key_event
    watch.stop()
    assert watch.stopped


@pytest.mark.parametrize("stage", ["create", "start"])
def test_failed_watch_is_none_and_logged_by_type_only(fakes, monkeypatch, stage):
    from pynput import keyboard

    class Broken(FakeListener):
        def __init__(self, *a, **kw):
            if stage == "create":
                raise PermissionError(SECRET_PATH)
            super().__init__(*a, **kw)

        def start(self):
            raise PermissionError(SECRET_PATH)

    lines = []
    monkeypatch.setattr(core, "log", lines.append)
    monkeypatch.setattr(keyboard, "Listener", Broken)
    assert fakes.real["start_modifier_watch"]() is None
    assert len(lines) == 1 and "PermissionError" in lines[0] and "Secret" not in lines[0]


@pytest.mark.parametrize("up", [False, True])
def test_own_presses_carry_the_mark(fakes, monkeypatch, up):
    calls = []
    monkeypatch.setattr(core, "_user32", SimpleNamespace(keybd_event=lambda *a: calls.append(a)))
    fakes.real["_key"](ALT, up)
    (vk, scan, flags, extra), = calls
    assert (vk, scan, flags) == (0, ALT, 0x0008 | (0x0002 if up else 0))
    assert getattr(extra, "value", extra) == core.OWN_KEYS == 0x504F45


@pytest.mark.parametrize("raw, down", [(0, False), (1, False), (0x8000, True), (-0x8000, True), (-0x7FFF, True)])
def test_is_down_uses_only_the_high_bit(fakes, monkeypatch, raw, down):
    asked = []
    monkeypatch.setattr(core, "_user32", SimpleNamespace(GetAsyncKeyState=lambda vk: (asked.append(vk), raw)[1]))
    assert fakes.real["_is_down"](LALT) is down
    assert asked == [LALT]


@pytest.mark.parametrize("held, expected", [
    ([], (False, False)), ([LALT], (True, False)), ([RALT], (True, False)), ([LSHIFT], (False, True)),
    ([RSHIFT], (False, True)), ([LALT, RSHIFT], (True, True)), ([LCTRL], (False, False))], ids=repr)
def test_modifiers_held(kb, fakes, held, expected):
    for vk in held:
        kb.press(vk)
    assert fakes.real["modifiers_held"]() == expected
    assert kb.sent == []


# ---------------- редкость и версия ----------------
@pytest.mark.parametrize("text, rarity", [
    *[(f"Item Class: Maps\nRarity: {r}\nStrand Map\n--------\n", r) for r in ("Normal", "Magic", "Rare", "Unique")],
    ("Item Class: Maps\r\nRarity: Rare\r\nDoom Pit\r\n", "Rare"),  # буфер Windows
    ("Rarity: Currency\nChaos Orb", "Currency"),
    ("", ""), ("random clipboard text", ""), ("Item Class: Maps\n", "")], ids=ascii)
def test_rarity_of(text, rarity):
    assert core.rarity_of(text) == rarity


def test_version():
    assert core.VERSION == "1.1.1"
