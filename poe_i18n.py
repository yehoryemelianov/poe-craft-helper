"""Переводы интерфейса (locales/*.json). Названия модов и предметов остаются английскими (как в игре)."""

import ctypes
import json
import locale
import re
import sys
from contextlib import suppress
from pathlib import Path

LANG_NAMES: dict[str, str] = {
    "en": "English",
    "ru": "Русский",
    "uk": "Українська",
    "pt_BR": "Português (BR)",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "th": "ไทย",
    "ja": "日本語",
    "ko": "한국어",
    "zh_CN": "简体中文",
}
LANGS: tuple[str, ...] = tuple(LANG_NAMES)

# коды из settings.json старых версий
_OLD_CODES = {"RU": "ru", "EN": "en", "UA": "uk"}
_BY_PREFIX = {code.split("_")[0]: code for code in LANGS}


def _load(lang: str) -> dict[str, str]:
    """Битый или отсутствующий файл не роняет запуск: тексты будут английскими."""
    base = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent)
    try:
        data = json.loads((base / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)}


TR: dict[str, dict[str, str]] = {code: _load(code) for code in LANGS}


def tr(lang: str, key: str, /, **kw) -> str:
    """Не бросает исключений: вызывается и из рабочего потока. "/" нужен из-за плейсхолдера {key}."""
    english = TR["en"].get(key) or key
    table = TR.get(lang, {}) if isinstance(lang, str) else {}
    text = table.get(key) or english
    if not kw:
        return text
    for template in (text, english):
        with suppress(Exception):  # ошибка в переводе не должна останавливать проверку
            return template.format(**kw)
    return english


def normalize_lang(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    if value in LANGS:
        return value
    return _OLD_CODES.get(value)


def match_locale(tag: str | None) -> str | None:
    if not isinstance(tag, str):
        return None
    return _BY_PREFIX.get(re.split(r"[-_]", tag.strip().lower())[0])


def detect_os_lang() -> str:
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return match_locale(locale.windows_locale.get(lang_id)) or "en"
    except Exception:  # noqa: BLE001 - без языка системы просто берём English
        return "en"


def initial_lang(saved: object) -> str:
    return normalize_lang(saved) or detect_os_lang()
