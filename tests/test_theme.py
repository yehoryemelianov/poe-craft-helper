"""Палитра и тема: цвета, контраст, отсутствие старых цветов."""
import ast
import re

import customtkinter as ctk
import pytest
from conftest import LANGS, ROOT, SCREENS, pick_mod, switch, walk

import poe_theme

_NAMES = """BG CARD CARD2 HOVER HDR BORDER TXT DIM TXT_OFF ACCENT ACCENT_HOVER ON_ACCENT SEL_BG SEL_HOVER OK
OK_BG SUCCESS SUCCESS_HOVER WARN ERR BAN_BG DANGER DANGER_HOVER"""
NAMES = _NAMES.split()
PAIRS = [(fg, bg) for fg, bgs in {
    "TXT": "BG CARD CARD2 HOVER HDR SEL_BG SEL_HOVER OK_BG BAN_BG SUCCESS SUCCESS_HOVER DANGER DANGER_HOVER",
    "DIM": "BG CARD CARD2 HDR OK_BG", "ON_ACCENT": "ACCENT ACCENT_HOVER", "ACCENT": "CARD2 HDR",
    "OK": "CARD", "WARN": "CARD", "ERR": "CARD CARD2 HDR"}.items() for bg in bgs.split()]
FONTS = {"th": "Leelawadee UI", "ja": "Yu Gothic UI", "ko": "Malgun Gothic", "zh_CN": "Microsoft YaHei UI"}
HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
NAMED = {"white", "black", "red", "green", "blue", "yellow", "orange", "gray", "grey"}


def contrast(fg, bg):
    """Контраст WCAG для двух цветов (r, g, b) с каналами 0..1."""
    def lum(rgb):
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def from_hex(value):
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def rgb(widget, color):
    return tuple(c / 65535 for c in widget.winfo_rgb(color))


def is_blue(widget, color):
    r, g, b = rgb(widget, color)
    return b > r + 0.05 and b > g + 0.02


def dark(value):
    return value[1] if isinstance(value, (list, tuple)) else value


# ---------------- палитра ----------------
def test_contrast_formula():
    assert contrast((0, 0, 0), (1, 1, 1)) == pytest.approx(21)


def test_all_constants_are_hex():
    assert {n: getattr(poe_theme, n, None) for n in NAMES
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(getattr(poe_theme, n, None)))} == {}


@pytest.mark.parametrize("fg, bg", PAIRS, ids=[f"{f}-{b}" for f, b in PAIRS])
def test_contrast_of_palette_pairs(fg, bg):
    assert contrast(from_hex(getattr(poe_theme, fg)), from_hex(getattr(poe_theme, bg))) >= 4.5


def test_theme_has_no_imports():
    tree = ast.parse((ROOT / "poe_theme.py").read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]


@pytest.mark.parametrize("path", sorted(p for p in ROOT.glob("*.py") if p.name != "poe_theme.py"),
                         ids=lambda p: p.name)
def test_no_colors_outside_theme(path):
    found = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # "blue" в set_default_color_theme это имя встроенной темы, а не цвет
    theme_names = {id(arg) for call in ast.walk(tree) if isinstance(call, ast.Call)
                   and getattr(call.func, "attr", "") == "set_default_color_theme" for arg in call.args}
    for node in ast.walk(tree):
        if id(node) in theme_names:
            continue
        text = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""
        if HEX.search(text) or text.lower() in NAMED:
            found.append((node.lineno, text[:40]))
    assert found == []


# ---------------- шрифты и тема виджетов ----------------
@pytest.fixture
def ui(session_app):
    """poe_ui с восстановлением языка шрифта после теста."""
    import poe_ui
    yield poe_ui
    poe_ui.set_ui_lang(session_app.lang)


@pytest.mark.parametrize("code", LANGS)
def test_fonts_follow_language(ui, code):
    family = FONTS.get(code, "Segoe UI")
    assert ui.font_family(code) == family
    ui.set_ui_lang(code)
    assert tuple(ui.ui_font(12)) == (family, 12)
    assert tuple(ui.ui_font(12, bold=True)) == (family, 12, "bold")
    assert ctk.ThemeManager.theme["CTkFont"]["family"] == FONTS.get(code, "Roboto")


def test_widget_theme_is_dark_and_not_blue(ui, root):
    assert ctk.get_appearance_mode() == "Dark"
    blue = [(widget, option, dark(value)) for widget, options in ctk.ThemeManager.theme.items()
            for option, value in options.items()
            if option.endswith("color") and dark(value) != "transparent" and is_blue(root, dark(value))]
    assert blue == []


# ---------------- реальные виджеты ----------------
def prepare(a, screen, active):
    switch(a, "en", screen)
    if screen == "normal":
        pick_mod(a, "maximum Life", 1)
        a.add_target()
    if screen == "map":
        a.map_banned = [a.map_vocab[0]["key"]]
        a.map_custom = ["reflect"]
        a.bans_changed()
    if active and screen:
        a.toggle()
        assert a.active
    a.root.update()


@pytest.mark.parametrize("screen, active", [(s, x) for s in SCREENS for x in (False, True) if s or not x])
def test_widgets_have_no_blue_and_enough_contrast(app, screen, active):
    prepare(app, screen, active)
    assert color_problems(app.root) == ([], [])


def color_problems(window):
    """(синие цвета, пары с контрастом ниже 4.5) по всем виджетам окна."""
    blue, weak = [], []
    for w in walk(window):
        for name, value in vars(w).items():
            value = dark(value) if name.endswith("_color") else None
            if isinstance(value, str) and value != "transparent" and is_blue(w, value):
                blue.append((type(w).__name__, name, value))
        if w.winfo_class() in ("Entry", "Text") and is_blue(w, w.cget("selectbackground")):
            blue.append((type(w).__name__, "selectbackground", str(w.cget("selectbackground"))))
        if w.winfo_class() in ("Label", "Entry") and _text(w) and not _disabled(w):
            ratio = contrast(rgb(w, w.cget("fg")), rgb(w, w.cget("bg")))
            if ratio < 4.5:
                weak.append((_text(w), w.cget("fg"), w.cget("bg"), round(ratio, 2)))
        for item in getattr(w, "items", None) or []:
            for fg, bg in (("fg", "bg"), ("sfg", "sbg")):
                ratio = contrast(rgb(w, item[fg]), rgb(w, item[bg]))
                if ratio < 4.5:
                    weak.append(("строка списка", item[fg], item[bg], round(ratio, 2)))
    return blue, weak


def _text(w):
    return w.get() if w.winfo_class() == "Entry" else w.cget("text")


def _disabled(w):
    try:
        return "disabled" in (w.cget("state"), w.master.cget("state"))
    except (ValueError, AttributeError):  # у CTkLabel и рамок состояния нет
        return w.cget("state") == "disabled"
