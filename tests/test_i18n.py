"""Локали и poe_i18n: полнота переводов, подстановки, длина строк."""
import ast
import ctypes
import importlib.util
import json
import re
import shutil
import string
import sys
import unicodedata

import pytest
from conftest import LANG_NAMES, LANGS, ROOT

import poe_custom_icon
import poe_i18n
from poe_hotkeys import ALLOWED_TEXT

LOCALES = ROOT / "locales"
OTHER = [c for c in LANGS if c != "en"]

# все ключи английского словаря на момент начала работ плюс ms и тексты смены клавиши
_KEYS = """
panel_item category item_type attr attr_all enchant base ilvl influence condition mode_any mode_only
currency sound speed fast safe speed_hint panel_mod search_ph custom_lbl custom_ph panel_tier pick_mod
tier_hint stop_at implicit_note no_mods_tab panel_targets add_target remove_target clear_targets reset_all
ch_title ch_normal ch_normal_desc ch_map ch_map_desc back map_panel map_mins map_mods map_click_hint
map_banned_panel map_empty map_custom_lbl map_custom_ph map_add map_banned_n map_uber_pool map_uber_strong
map_uber_other map_need_filter map_hint_bottom map_reset_confirm res_map_ok res_map_ok_unknown
res_map_banned res_map_low res_map_normal res_map_unid res_map_not_map reset_confirm targets_hint logic_any
logic_all targets_empty start_btn stop_btn st_off st_on st_unlocked hint_bottom open_log need_target
target_none target_any target_all target_sel target_text wait_server not_copied stop_found keep_rolling
no_db res_unreadable res_found res_only_ok res_not_found res_near res_foreign poe_only res_missing_all ms
hk_btn hk_press hk_denied hk_failed
settings set_icons set_hint set_reset set_empty
ig_currency ig_craft ig_weapon ig_armour ig_jewel ig_map
set_show set_custom set_img_bad set_img_big set_img_save ig_map_other
unchanged unchanged_rare unchanged_normal scoured
"""
KEYS = set(_KEYS.split())

LIMITS = {"back": 12, "fast": 14, "safe": 14, "map_add": 14, "open_log": 16, "remove_target": 20,
          "clear_targets": 20, "reset_all": 22, "logic_any": 24, "logic_all": 24, "map_custom_ph": 25,
          "ch_normal": 28, "ch_map": 28, "start_btn": 30, "stop_btn": 30, "mode_any": 42, "mode_only": 42,
          "sound": 42, "poe_only": 42, "add_target": 44, "search_ph": 44, "targets_hint": 52,
          "hk_btn": 16, "hk_press": 110, "hk_denied": 110, "hk_failed": 110, "ch_normal_desc": 110, "ch_map_desc": 110,
          "settings": 16, "set_icons": 44, "set_hint": 110, "set_reset": 30, "set_empty": 110,
          "ig_currency": 44, "ig_craft": 44, "ig_weapon": 44, "ig_armour": 44, "ig_jewel": 44, "ig_map": 44,
          "set_show": 44, "set_custom": 30, "set_img_bad": 110, "set_img_big": 110, "set_img_save": 110,
          "ig_map_other": 44,
          "unchanged": 110, "unchanged_rare": 110, "unchanged_normal": 110, "scoured": 110,
          # подписи левой панели
          "category": 44, "item_type": 44, "attr": 44, "enchant": 44, "base": 44, "ilvl": 44,
          "influence": 44, "condition": 44, "currency": 44, "speed": 44}
# не переводятся: если есть в английском тексте, должны быть и в переводе
KEEP = ("F9", "Esc", "ilvl", "Path of Exile", "poe_mods_db.json", "T16.5", "T17", "Alteration", "Chaos",
        "increased Attack Speed", "reflect", "✕", "←", "＋")
SCRIPTS = {"ru": r"[а-яё]", "uk": r"[а-яіїєґ]", "th": r"[\u0e00-\u0e7f]", "ja": r"[\u3040-\u30ff\u4e00-\u9fff]",
           "ko": r"[\uac00-\ud7a3]", "zh_CN": r"[\u4e00-\u9fff]"}


def read(code):
    return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))


def fields(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name is not None)


def with_keys(text):
    """Текст с самой длинной подписью клавиши; остальные подстановки не трогаем."""
    return text.replace("{keys}", ALLOWED_TEXT).replace("{key}", "F12").replace("{old}", "F12")


def visual_len(text):
    """Видимая ширина строки: иероглифы/кана/хангыль за 2, надстрочные знаки за 0."""
    total = 0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat != "Mn":
            total += 2 if cat[0] == "L" and unicodedata.east_asian_width(ch) in "WF" else 1
    return total


# ---------------- файлы локалей ----------------
def test_languages_and_native_names():
    assert tuple(poe_i18n.LANGS) == LANGS
    assert poe_i18n.LANG_NAMES == LANG_NAMES
    assert set(poe_i18n.TR) == set(LANGS)


def test_exactly_eleven_locale_files():
    assert {p.name for p in LOCALES.glob("*.json")} == {f"{c}.json" for c in LANGS}


@pytest.mark.parametrize("code", LANGS)
def test_locale_file_is_flat_utf8_without_bom_or_duplicates(code):
    raw = (LOCALES / f"{code}.json").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "BOM"
    pairs = json.loads(raw.decode("utf-8"), object_pairs_hook=list)
    keys = [k for k, _ in pairs]
    assert len(keys) == len(set(keys)), "повторяющиеся ключи"
    assert all(isinstance(v, str) for _, v in pairs)


@pytest.mark.parametrize("code", LANGS)
def test_keys_complete_and_not_empty(code):
    data = read(code)
    assert set(data) == KEYS
    assert [k for k, v in data.items() if not v.strip()] == []


@pytest.mark.parametrize("code", OTHER)
def test_placeholders_match_english(code):
    data, en = read(code), read("en")
    assert {k: fields(data[k]) for k in en} == {k: fields(v) for k, v in en.items()}


@pytest.mark.parametrize("code", LANGS)
def test_text_length_limits(code):
    data = {k: with_keys(v) for k, v in read(code).items()}
    long = {k: (visual_len(data[k]), n) for k, n in LIMITS.items() if visual_len(data[k]) > n}
    assert long == {}, "ключ: (длина, максимум)"


SETTINGS_EN = {
    "settings": "Settings", "set_icons": "Main screen icons",
    "set_hint": "Click an icon to use it. Your choice is saved right away.", "set_reset": "Default icons",
    "set_empty": "Icon files not found. The program works without them.",
    "ig_currency": "Orbs and currency", "ig_craft": "Essences, fossils and tools", "ig_weapon": "Weapons",
    "ig_armour": "Armour", "ig_jewel": "Jewellery and jewels", "ig_map": "Maps",
    "set_show": "Show pictures on the main screen", "set_custom": "My picture",
    "set_img_bad": "Could not open this file as a picture. Try PNG or JPG.",
    "set_img_big": "The picture is too large. The limit is 30 MB and 50 megapixels.",
    "set_img_save": "Could not save the picture. Nothing was changed.",
    "ig_map_other": "Unique maps, fragments and invitations"}


def test_settings_screen_texts_in_english():
    data = read("en")
    assert {k: data.get(k) for k in SETTINGS_EN} == SETTINGS_EN


@pytest.mark.parametrize("code", LANGS)
def test_settings_screen_texts_have_no_placeholders_and_distinct_groups(code):
    data = read(code)
    assert {k: fields(data[k]) for k in SETTINGS_EN if fields(data[k])} == {}
    groups = [data[k] for k in SETTINGS_EN if k.startswith("ig_")]
    assert len(set(groups)) == len(groups) == 7


@pytest.mark.parametrize("code", LANGS)
def test_picture_limits_in_text_match_the_code(code):
    megabytes, *pixels = re.findall(r"(\d+)(\s*万)?", read(code)["set_img_big"])
    assert (int(megabytes[0]) * 1024 ** 2, megabytes[1]) == (poe_custom_icon.MAX_BYTES, "")
    # по-китайски 50 мегапикселей пишут и как 5000万: 5000 раз по 10 000
    assert {int(n) * (10 ** 4 if wan else 10 ** 6) for n, wan in pixels} == {poe_custom_icon.MAX_PIXELS}


CLICK_TEXTS = {  # согласованные тексты 1.1.1
    "en": {"unchanged": "Item did not change: the currency had no effect. You can click again.",
           "unchanged_rare": "Item did not change: it already has mods. Use Scouring first (Alt + click), "
                             "then Alchemy.",
           "unchanged_normal": "Item did not change: it has no mods. Use Alchemy (release Alt).",
           "scoured": "Item has no mods. Now use Alchemy (release Alt)."},
    "ru": {"unchanged": "Предмет не изменился: валюта не сработала. Можно кликать дальше.",
           "unchanged_rare": "Предмет не изменился: на нём уже есть моды. Сначала Scouring (Alt + клик), "
                             "потом Alchemy.",
           "unchanged_normal": "Предмет не изменился: на нём нет модов. Нужна Alchemy (отпустите Alt).",
           "scoured": "Предмет без модов. Теперь Alchemy (отпустите Alt)."},
    "uk": {"unchanged": "Предмет не змінився: валюта не спрацювала. Можна клікати далі.",
           "unchanged_rare": "Предмет не змінився: на ньому вже є моди. Спершу Scouring (Alt + клік), "
                             "потім Alchemy.",
           "unchanged_normal": "Предмет не змінився: на ньому немає модів. Потрібна Alchemy (відпустіть Alt).",
           "scoured": "Предмет без модів. Тепер Alchemy (відпустіть Alt)."}}


@pytest.mark.parametrize("code", CLICK_TEXTS)
def test_click_result_texts_match_the_plan(code):
    data = read(code)
    assert {k: data.get(k) for k in CLICK_TEXTS[code]} == CLICK_TEXTS[code]


@pytest.mark.parametrize("code", LANGS)
def test_click_result_texts_keep_orb_names_and_have_no_placeholders(code):
    data = read(code)
    for key, english in CLICK_TEXTS["en"].items():
        assert fields(data[key]) == [], key
        for term in ("Alchemy", "Scouring", "Alt"):
            assert (term in data[key]) == (term in english), (key, term)
    assert len({data[k] for k in CLICK_TEXTS["en"]}) == 4


KEY_FIELDS = {"start_btn": ["key"], "stop_btn": ["key"], "hint_bottom": ["key"], "map_hint_bottom": ["key"],
              "hk_btn": ["key"], "hk_press": ["keys"], "hk_denied": ["keys"], "hk_failed": ["key", "old"]}


@pytest.mark.parametrize("code", LANGS)
def test_tracking_key_is_substituted_not_written(code):
    data = read(code)
    assert {k: fields(data[k]) for k in KEY_FIELDS} == KEY_FIELDS
    assert [k for k, v in data.items() if "F6" in v] == []
    for key in ("hint_bottom", "map_hint_bottom", "stop_found"):
        assert "F9" in data[key], key
    for key in ("hk_press", "hk_denied"):
        assert "Esc" in data[key], key


@pytest.mark.parametrize("code", LANGS)
def test_buttons_are_distinguishable(code):
    data = read(code)
    assert data["fast"] != data["safe"]
    assert data["logic_any"] != data["logic_all"]


@pytest.mark.parametrize("code", OTHER)
def test_untranslatable_terms_kept(code):
    data, en = read(code), read("en")
    lost = [(k, term) for k, text in en.items() for term in KEEP if term in text and term not in data[k].replace("Path-of-Exile", "Path of Exile")]
    assert lost == []


@pytest.mark.parametrize("code", OTHER)
def test_locale_is_really_translated(code):
    data, en = read(code), read("en")
    same = [k for k in en if data[k] == en[k]]
    assert len(same) <= 8, f"совпадают с английским: {same}"
    if code in SCRIPTS:
        foreign = [k for k, v in data.items() if not re.search(SCRIPTS[code], v, re.IGNORECASE) and k != "ms"]
        assert len(foreign) <= 3, f"нет букв нужной письменности: {foreign}"  # «MOD» и т. п. допустимы
    if code not in ("ru", "uk"):
        assert [k for k, v in data.items() if re.search("[а-яёіїєґ]", v, re.IGNORECASE)] == [], "остался русский текст"


# ---------------- tr ----------------
def test_tr_formats_in_every_language():
    assert poe_i18n.tr("ru", "ms", n=5) == "5 мс"
    assert poe_i18n.tr("en", "ms", n=5) == "5 ms"
    for code in LANGS:
        assert poe_i18n.tr(code, "back") == read(code)["back"]
        assert "777" in poe_i18n.tr(code, "keep_rolling", n=777, msg="m", cur="c")


@pytest.mark.parametrize("lang", ["xx", "", None, "RU"])
def test_tr_unknown_language_is_english(lang):
    assert poe_i18n.tr(lang, "category") == "Category"


@pytest.mark.parametrize("code", LANGS)
def test_tr_unknown_key_returns_key(code):
    assert poe_i18n.tr(code, "no_such_key") == "no_such_key"
    assert poe_i18n.tr(code, "no_such_key", n=1) == "no_such_key"


def test_tr_missing_or_empty_string_is_english(monkeypatch):
    monkeypatch.setitem(poe_i18n.TR, "de", {"category": ""})
    assert poe_i18n.tr("de", "category") == "Category"
    assert poe_i18n.tr("de", "back") == "← Mode"


@pytest.mark.parametrize("broken", ["{n", "{wrong}", "{0}", "{n.nope}", "{n:zz}", "}"])
def test_tr_broken_translation_formats_english(monkeypatch, broken):
    monkeypatch.setitem(poe_i18n.TR, "de", {**poe_i18n.TR["de"], "map_banned_n": broken})
    assert poe_i18n.tr("de", "map_banned_n", n=3) == "Banned: 3"


@pytest.mark.parametrize("code", ["en", "de"])
def test_tr_never_raises_even_when_english_fails(code):
    assert isinstance(poe_i18n.tr(code, "map_banned_n", wrong=1), str)


def test_tr_does_not_interpret_braces_in_values():
    assert poe_i18n.tr("en", "res_map_banned", what="{x} {") == "Bad mod: {x} {"


# ---------------- выбор языка ----------------
@pytest.mark.parametrize("value, expected", [("RU", "ru"), ("EN", "en"), ("UA", "uk")]
                         + [(c, c) for c in LANGS])
def test_normalize_known(value, expected):
    assert poe_i18n.normalize_lang(value) == expected


@pytest.mark.parametrize("value", [None, "", " ", "ua", "Ru", "RU ", "ru-RU", "pt", "zh", "xx", 0, 5, 1.5,
                                   True, [], ["ru"], {}, {"ru": 1}], ids=repr)
def test_normalize_garbage_is_none(value):
    assert poe_i18n.normalize_lang(value) is None


@pytest.mark.parametrize("tag, expected", [
    ("ru-RU", "ru"), ("ru_RU", "ru"), ("RU-ru", "ru"), ("ru", "ru"), ("uk_UA", "uk"), ("en-US", "en"),
    ("EN_gb", "en"), ("de-AT", "de"), ("fr_CA", "fr"), ("es-MX", "es"), ("th-TH", "th"), ("ja_JP", "ja"),
    ("ko-KR", "ko"), ("pt", "pt_BR"), ("pt-PT", "pt_BR"), ("PT_br", "pt_BR"), ("zh", "zh_CN"),
    ("zh-TW", "zh_CN"), ("zh_Hans_CN", "zh_CN"), ("pl-PL", None), ("rus", None), ("-RU", None),
    ("_", None), ("", None), (None, None)])
def test_match_locale(tag, expected):
    assert poe_i18n.match_locale(tag) == expected


@pytest.mark.parametrize("langid, expected", [
    (0x0419, "ru"), (0x0422, "uk"), (0x0409, "en"), (0x0416, "pt_BR"), (0x0816, "pt_BR"), (0x0407, "de"),
    (0x040C, "fr"), (0x0411, "ja"), (0x0412, "ko"), (0x041E, "th"), (0x0804, "zh_CN"), (0x0404, "zh_CN"),
    (0x0415, "en"), (0, "en"), (0xFFFF, "en")])
def test_detect_os_lang(monkeypatch, langid, expected):
    monkeypatch.setattr(ctypes.windll.kernel32, "GetUserDefaultUILanguage", lambda: langid)
    assert poe_i18n.detect_os_lang() == expected


def test_detect_os_lang_error_is_english(monkeypatch):
    def fail():
        raise OSError("нет доступа")
    monkeypatch.setattr(ctypes.windll.kernel32, "GetUserDefaultUILanguage", fail)
    assert poe_i18n.detect_os_lang() == "en"


def test_initial_lang_prefers_saved(monkeypatch):
    monkeypatch.setattr(poe_i18n, "detect_os_lang", lambda: "ja")
    assert poe_i18n.initial_lang("UA") == "uk"
    assert poe_i18n.initial_lang("fr") == "fr"


@pytest.mark.parametrize("saved", [None, "", "xx", 7, [], {}], ids=repr)
def test_initial_lang_falls_back_to_os(monkeypatch, saved):
    monkeypatch.setattr(poe_i18n, "detect_os_lang", lambda: "ja")
    assert poe_i18n.initial_lang(saved) == "ja"


# ---------------- загрузка ----------------
def load_from(monkeypatch, folder):
    """Свежая копия модуля, как в собранном exe: локали берутся из sys._MEIPASS."""
    monkeypatch.setattr(sys, "_MEIPASS", str(folder), raising=False)
    spec = importlib.util.spec_from_file_location("poe_i18n_copy", ROOT / "poe_i18n.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bundle(tmp_path):
    shutil.copytree(LOCALES, tmp_path / "locales")
    return tmp_path


def test_locales_read_from_meipass(monkeypatch, bundle):
    path = bundle / "locales" / "de.json"
    path.write_text(json.dumps({**read("de"), "category": "AUS-MEIPASS"}), encoding="utf-8")
    assert load_from(monkeypatch, bundle).tr("de", "category") == "AUS-MEIPASS"


@pytest.mark.parametrize("content", [b"", b"{", b'"text"', b"[1, 2]", b"null", b"\xff\xfe\x00\x80"], ids=repr)
def test_broken_json_falls_back_to_english(monkeypatch, bundle, content):
    (bundle / "locales" / "de.json").write_bytes(content)
    module = load_from(monkeypatch, bundle)
    assert module.TR["de"] == {}
    assert module.tr("de", "category") == "Category"
    assert module.tr("fr", "category") == read("fr")["category"]


def test_missing_files_do_not_break_start(monkeypatch, tmp_path):
    module = load_from(monkeypatch, tmp_path)
    assert all(module.TR[c] == {} for c in LANGS)
    assert module.tr("ru", "category") == "category"
    assert module.tr("en", "map_banned_n", n=1) == "map_banned_n"


def test_module_does_not_import_tkinter_or_core():
    tree = ast.parse((ROOT / "poe_i18n.py").read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {n for n in names if n and n.split(".")[0] in ("tkinter", "customtkinter", "poe_core")}
