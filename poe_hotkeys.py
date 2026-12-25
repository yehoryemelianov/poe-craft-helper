"""Клавиша включения слежения: какие разрешены и как читать сохранённое значение."""

DEFAULT_HOTKEY = "F6"
UNLOCK_HOTKEY = "F9"
# F8, F10 и F13-F24 не разрешены намеренно: скриншот PoE, меню окна Windows, клавиши без скан-кода
ALLOWED_HOTKEYS: tuple[str, ...] = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F11", "F12")
ALLOWED_TEXT = "F1-F7, F11, F12"


def normalize_hotkey(value: object) -> str | None:
    """Каноническое имя ("F7") или None. Принимает и event.keysym; не бросает исключений."""
    if not isinstance(value, str):
        return None
    name = value.strip().upper()
    return name if name in ALLOWED_HOTKEYS else None


def initial_hotkey(saved: object) -> str:
    return normalize_hotkey(saved) or DEFAULT_HOTKEY
