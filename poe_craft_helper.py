"""
PoE 1 Craft Helper: безопасный помощник для крафта. Сам НИЧЕГО не кликает.

Вы кликаете валютой вручную. После каждого вашего клика программа копирует предмет
(Ctrl+Alt+C, локально, серверного действия нет), проверяет моды и, когда нужный мод выпал,
блокирует ЛКМ и подаёт сигнал. Один клик = одно серверное действие.

F6 (можно сменить) - вкл/выкл слежение, F9 - разблокировать клики после СТОП.
"""
import ctypes
import json
import os
import re
import sys
import threading
import time
import tkinter as tk
import winsound

from tkinter import messagebox

import customtkinter as ctk
import keyboard
import pyperclip
from PIL import Image
from PIL.Image import DecompressionBombError
from pynput import mouse

from poe_core import (IMPLICIT_TYPES, LOG_PATH, MODE_ANY, MODE_ONLY, VERSION, check, copy_item,
                      finish_copying, group_label, groups_for, load_db, log, make_accepted,
                      modifiers_held, parse_item_context, parse_mods, poe_is_foreground, rarity_of,
                      resolve_target, section_of, start_modifier_watch, tier_text)
from poe_hotkeys import (ALLOWED_TEXT, DEFAULT_HOTKEY, UNLOCK_HOTKEY, initial_hotkey,
                         normalize_hotkey)
from poe_i18n import LANG_NAMES, LANGS, initial_lang, tr
from poe_icons import CUSTOM_ICON, DEFAULT_ICONS, initial_icons
from poe_maps import check_map
from poe_maps_ui import MapMode
from poe_settings_ui import SettingsScreen
from poe_theme import (ACCENT, ACCENT_HOVER, BG, CARD, CARD2, DANGER, DANGER_HOVER, DIM, ERR, HDR, OK,
                       OK_BG, ON_ACCENT, SEL_BG, SEL_HOVER, SUCCESS, SUCCESS_HOVER, TXT,
                       TXT_OFF, WARN)
from poe_ui import (ITEM_CRAFTS, MAP_CRAFTS, apply_theme, card, make_list, set_ui_lang, ui_font)

CAT_SHORT = {"Body Armours": "Body Armour", "Boots": "Boots", "Gloves": "Gloves",
             "Helmets": "Helmets", "Jewellery": "Jewellery", "Offhands": "Offhands",
             "One-Handed Weapons": "1H Weapons", "Two-Handed Weapons": "2H Weapons",
             "Jewels": "Jewels", "Flasks": "Flasks"}
TABS = {"Prefixes": ("prefix",), "Suffixes": ("suffix",), "Implicits": IMPLICIT_TYPES}
IMPLICIT_ORDER = ["SEARING EXARCH", "EATER OF WORLDS", "CORRUPTED"]
# тип атрибутов базы: порядок кнопок и подписи
ATTRS = [("str", "STR"), ("str_int", "STR/INT"), ("str_dex", "STR/DEX"),
         ("dex", "DEX"), ("dex_int", "DEX/INT"), ("int", "INT")]
ATTR_LABEL = dict(ATTRS)
# скорость проверки: пауза до первого чтения, пауза между клавишами, шаг опроса буфера,
# интервал повтора, максимум ожидания изменения предмета (секунды)
SPEEDS = {
    "fast": {"first": 0.05, "gap": 0.012, "poll": 0.012, "retry": 0.03, "max": 2.0},
    "safe": {"first": 0.25, "gap": 0.03, "poll": 0.05, "retry": 0.1, "max": 3.0},
}
# предмет не меняется дольше LATE_AFTER: читаем реже, не чаще чем раз в LATE_RETRY (секунды)
LATE_AFTER, LATE_RETRY = 0.6, 0.25
# итог прошлого клика неизвестен: контрольное чтение не раньше этого времени после нового клика
SETTLE = 0.6
ALCH_SCOUR = "Alchemy + Scouring"  # строка из ITEM_CRAFTS и MAP_CRAFTS

MODE_ICON = 78  # иконка режима на главном экране: родной размер картинок игры

SETTINGS = os.path.join(os.environ.get("APPDATA", "."), "PoECraftHelper", "settings.json")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        tmp = SETTINGS + ".tmp"  # готовый файл подменяем целиком: сбой посреди записи не сотрёт настройки
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, SETTINGS)
    except Exception as e:
        log(f"настройки не сохранены: {type(e).__name__}")


def initial_ilvl(value):
    """Уровень предмета из настроек; всё, что не целое 1-100, даёт 83."""
    return value if type(value) is int and 1 <= value <= 100 else 83


def tier_str(best):
    return "T1" if best == 1 else f"T1-T{best}"


def is_item(text: str) -> bool:
    return text.lstrip().startswith(("Item Class:", "Rarity:"))


def item_for_log(text: str) -> str:
    """Текст для лога: в буфере мог оказаться чужой текст, его содержимое не пишем."""
    return text.strip() if is_item(text) else f"(не предмет, символов: {len(text)})"


def rarity_for_log(text: str) -> str:
    return (rarity_of(text) if is_item(text) else "") or "?"


def crafts_from_normal(cfg: dict) -> bool:
    """Предмет без модов - обычный шаг крафта: его очистили Scouring, дальше Alchemy."""
    return cfg["kind"] == "map" or cfg["currency"] == ALCH_SCOUR


def idle_status(cfg: dict, text: str) -> str:
    """Ключ статуса, когда клик не изменил предмет."""
    rarity = rarity_of(text)
    if rarity == "Normal" and crafts_from_normal(cfg):
        return "unchanged_normal"
    if rarity in ("Magic", "Rare") and cfg["currency"] == ALCH_SCOUR:
        return "unchanged_rare"
    return "unchanged"


def wait_until(moment: float) -> None:
    """sleep может проснуться чуть раньше срока, поэтому досыпаем остаток."""
    while (left := moment - time.time()) > 0:
        time.sleep(left)


def result_for_log(text: str, data: dict, trace: list[str]) -> tuple[dict, str]:
    """Данные проверки и разбор для лога: они цитируют текст, поэтому у чужого текста их не пишем."""
    return (data, "\n".join(trace)) if is_item(text) else ({}, "(скрыт)")


class App(SettingsScreen, MapMode):
    def __init__(self, root):
        self.root = root
        apply_theme()
        # выделенный текст в полях и комбобоксах: иначе системный синий
        for cls in ("Entry", "Text"):
            root.option_add(f"*{cls}.selectBackground", SEL_BG)
            root.option_add(f"*{cls}.selectForeground", TXT)
        root.title("PoE Craft Helper")
        root.geometry("1260x900")
        root.minsize(1120, 760)
        root.configure(fg_color=BG)
        root.attributes("-topmost", True)

        self.db = load_db()
        self.names = dict(self.db["influences"]) if self.db else {}
        st = load_settings()

        # состояние
        self.lang = initial_lang(st.get("lang"))
        set_ui_lang(self.lang)
        self.active = self.locked = self.busy = self.swallowed = False
        self.busy_lock = threading.Lock()  # busy занимает либо проверка клика, либо снятие эталона
        self.clip_error_logged = False     # ошибку буфера пишем в лог один раз за клик
        self.rolls = 0
        self.rules = None        # правила выбранного сейчас мода/тира
        self.targets = []        # цели: [{"key","label","best","rules","type"}]
        self.target_rules = []   # правила целей для проверки (читает рабочий поток)
        self.all_groups = {}
        self.rows = []           # строки списка: ("hdr", секция) или ("mod", ключ группы)
        self.cur_key = None
        self.collapsed = set()
        self.base_list = []
        self.cat_buttons = {}
        self.inf_boxes = []
        self.inf_order = [i for i in st.get("influences", []) if i in self.names][:2]
        self._after = None
        self._typing = None
        self.status_state = ("key", "st_off", {}, DIM)
        self.speed_key = st["speed"] if st.get("speed") in SPEEDS else "fast"
        self.logic_key = st["logic"] if st.get("logic") in ("any", "all") else "any"
        self.cfg = {"mode": MODE_ANY, "text": "", "sound": True, "currency": "", "speed": self.speed_key,
                    "logic": self.logic_key}
        self.spam_kind = None    # None - экран выбора, "normal" - моды предмета, "map" - карты
        self.mode_icons = initial_icons(st.get("mode_icons"))
        self.settings_open = False      # экран настроек; spam_kind при этом None
        self.settings_kind = "normal"   # для какого режима выбираем иконку
        self.btn_settings = None        # только на главном экране
        self.icon_grid = None           # только на экране настроек
        self.icon_cache = {}            # (id, размер в пикселях) -> PhotoImage
        self.last_pos = None     # где был прошлый клик: другое место = возможно другой предмет
        self.last_text = ""
        self.unresolved = False  # прошлый клик не изменил предмет: ответ сервера мог опоздать
        self.click_mods = (False, False)  # Alt и Shift в момент пропущенного нажатия ЛКМ
        self.res_cache = {}   # кэш таблиц тиров по базам (для пересчёта целей)

        # клавиша слежения и её смена
        self.hk_btn = None
        self.capturing = False
        self._cap_key = None     # разрешённая клавиша, нажатая при захвате и ещё не отпущенная
        self._cap_status = None  # статус до захвата
        self.hotkey = DEFAULT_HOTKEY
        self._hk_track = None    # хэндл клавиши; None - не назначилась, слежение включается кнопкой
        self._hk_token = None    # метка действующей регистрации
        for key in dict.fromkeys((initial_hotkey(st.get("hotkey")), DEFAULT_HOTKEY)):
            try:
                self._hk_track = self.register_hotkey(key)
            except Exception as e:  # noqa: BLE001 - набор исключений библиотека не описывает
                log(f"клавиша {key} не назначена: {type(e).__name__}")
            else:
                self.hotkey = key
                break
        self._hk_unlock = keyboard.add_hotkey(UNLOCK_HOTKEY, lambda: root.after(0, self.unlock))
        # один раз на окно; вне захвата обработчики сразу выходят
        root.bind("<KeyPress>", self.on_capture_press, add="+")
        root.bind("<KeyRelease>", self.on_capture_release, add="+")
        root.bind("<FocusOut>", self.on_capture_focus_out, add="+")
        root.bind("<Button-1>", self.on_capture_click, add="+")

        # переменные
        cats = [c[0] for c in self.db["categories"]] if self.db else []
        self.v_cat = tk.StringVar(value=st.get("cat") if st.get("cat") in cats else
                                  ("Two-Handed Weapons" if cats else ""))
        self.v_cls = tk.StringVar(value=st.get("cls", ""))
        self.v_base = tk.StringVar()
        self.v_attr = tk.StringVar(value=st.get("attr", "all"))
        self.v_ench = tk.StringVar(value=st.get("ench", ""))
        self.ench_tags = {}        # название типа энчанта -> тег (только для кластерных джевелов)
        self.class_bases = []     # все базы выбранного типа предмета
        self.attr_buttons = {}
        self.v_base_name = st.get("base")
        self.v_ilvl = tk.IntVar(value=initial_ilvl(st.get("ilvl")))
        self.v_search = tk.StringVar()
        self.v_tab = tk.StringVar(value="Prefixes")
        self.v_mode = tk.StringVar(value=st["mode"] if st.get("mode") in (MODE_ANY, MODE_ONLY) else MODE_ANY)
        self.v_cur = tk.StringVar(value=st.get("currency", ITEM_CRAFTS[0]))
        self.v_sound = tk.BooleanVar(value=st.get("sound", True))
        self.v_poe_only = tk.BooleanVar(value=st.get("poe_only", True))
        self.v_show_icons = tk.BooleanVar(value=st.get("show_icons") is not False)  # мусор = включено
        self.v_text = tk.StringVar()
        self.v_inf = {i: tk.BooleanVar(value=i in self.inf_order) for i in self.names}
        # подписки ставим один раз (при перестройке окна виджеты пересоздаются, переменные - нет)
        self.v_search.trace_add("write", lambda *a: self.refresh_mods(keep_sel=True))
        self.v_text.trace_add("write", lambda *a: self.update_target())

        self.init_maps(st)
        self.build_all()
        log(f"=== запуск, версия {VERSION}, язык {self.lang}, база: {'OK' if self.db else 'НЕТ'}; "
            f"{len(self.db['mods']) if self.db else 0} модов ===")
        self.sync_cfg()
        self.key_watch = start_modifier_watch()  # None: не запустился, причина уже в логе
        self.listener = mouse.Listener(on_click=self.on_click, win32_event_filter=self.mouse_filter)
        self.listener.start()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def t(self, key, /, **kw):
        return tr(self.lang, key, **kw)

    # ------------------------------------------------------------ интерфейс
    def build_all(self):
        """Строит окно заново (при запуске и при смене языка). Состояние хранится в переменных."""
        for w in self.root.winfo_children():
            w.destroy()
        self.cat_buttons, self.inf_boxes, self.attr_buttons = {}, [], {}
        self.hk_btn = self.btn_settings = self.icon_grid = None
        self.root.grid_columnconfigure(0, weight=0, minsize=340)
        self.root.grid_columnconfigure(1, weight=1, uniform="c")
        self.root.grid_columnconfigure(2, weight=1, uniform="c")
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.build_top()
        if self.spam_kind is None:
            if self.settings_open:
                self.build_settings()
            else:
                self.build_chooser()
            return
        if self.spam_kind == "map":
            self.build_maps()
            self.build_bottom()
            self.update_target()
            self.render_status()
            return
        self.build_left()
        self.build_mods()
        self.build_right()
        self.build_bottom()
        if not self.db:
            self.set_status_key("no_db", ERR)
        else:
            self.on_category(self.v_cat.get(), self.v_cls.get() or None,
                             (self.cur_base() or {}).get("name") or self.v_base_name)
        self.refresh_target_list()
        self.update_target()
        self.render_status()

    def build_top(self):
        bar = ctk.CTkFrame(self.root, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(10, 0))
        bar.grid_columnconfigure(0, weight=1)
        main = not self.spam_kind and not self.settings_open
        title = "PoE Craft Helper"
        if not main:
            title += "  ·  " + self.t("settings" if self.settings_open else "ch_" + self.spam_kind)
        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        if not main:
            ctk.CTkButton(left, text=self.t("back"), width=90, height=28, fg_color=CARD2,
                          hover_color=HDR, text_color=TXT,
                          command=lambda: self.choose(None)).pack(side="left", padx=(0, 12))
        if main:  # на главном экране слева от названия - наша иконка
            logo = load_logo(34)
            if logo:
                ctk.CTkLabel(left, text="", image=logo).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(left, text=title, font=ui_font(24 if main else 18, True),
                     text_color=TXT).pack(side="left")
        if self.spam_kind:
            ctk.CTkButton(bar, text=self.t("reset_all"), width=120, height=28, fg_color=DANGER,
                          hover_color=DANGER_HOVER, text_color=TXT, font=ui_font(12, True),
                          command=self.reset_all).grid(row=0, column=1, sticky="e", padx=(0, 12))
        elif main:
            self.btn_settings = ctk.CTkButton(bar, text=self.t("settings"), width=120, height=28,
                                              fg_color=CARD2, hover_color=HDR, text_color=TXT,
                                              font=ui_font(12, True), command=self.open_settings)
            self.btn_settings.grid(row=0, column=1, sticky="e", padx=(0, 12))
        codes = {LANG_NAMES[code]: code for code in LANGS}
        self.om_lang = ctk.CTkOptionMenu(bar, values=list(codes), width=170, dynamic_resizing=False,
                                         font=ui_font(12, True),
                                         command=lambda name: self.on_lang(codes[name]))
        self.om_lang.set(LANG_NAMES[self.lang])
        self.om_lang.grid(row=0, column=2, sticky="e")

    def build_chooser(self):
        box = ctk.CTkFrame(self.root, fg_color="transparent")
        box.grid(row=1, column=0, columnspan=3)
        ctk.CTkLabel(box, text=self.t("ch_title"), font=ui_font(24, True), text_color=TXT).grid(
            row=0, column=0, columnspan=2, pady=(0, 28))
        for col, kind in enumerate(("normal", "map")):
            self.build_mode_card(box, kind, lambda k=kind: self.choose(k)).grid(
                row=1, column=col, padx=14, sticky="nsew")

    def build_mode_card(self, parent, kind, command):
        """Карточка режима. Без command это образец для экрана настроек: выглядит так же, но не нажимается."""
        c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=16)
        icon = self.mode_image(kind) if self.v_show_icons.get() else None
        if icon:  # высота места постоянная: с низкой картинкой кнопки соседних карточек разъехались бы
            ctk.CTkLabel(c, text="", image=icon, height=MODE_ICON).pack(pady=(18, 0))
        ctk.CTkButton(c, text=self.t("ch_" + kind), width=360, height=90, font=ui_font(20, True),
                      fg_color=ACCENT if kind == "normal" else SUCCESS,
                      hover_color=ACCENT_HOVER if kind == "normal" else SUCCESS_HOVER,
                      text_color=ON_ACCENT if kind == "normal" else TXT,
                      hover=command is not None, command=command).pack(padx=18, pady=(18, 10))
        ctk.CTkLabel(c, text=self.t(f"ch_{kind}_desc"), text_color=DIM, wraplength=340,
                     justify="center", height=48).pack(padx=18, pady=(0, 18))
        return c

    def mode_image(self, kind):
        """Выбранная иконка или своя картинка; если её файла нет - стандартная, если нет и её - None."""
        for name in dict.fromkeys((self.mode_icons[kind], DEFAULT_ICONS[kind])):
            image = (load_image(self.custom_icon_path(kind), MODE_ICON) if name == CUSTOM_ICON
                     else load_mode_icon(name))
            if image:
                return image
        return None

    def custom_icon_path(self, kind):
        """Копия своей картинки режима. Лежит рядом с настройками, поэтому исходный файл больше не нужен."""
        return os.path.join(os.path.dirname(SETTINGS), f"custom_{kind}.png")

    @staticmethod
    def mode_icon_path(name):
        return mode_icon_path(name)

    def choose(self, kind):
        """Переключение между экраном выбора и режимами; слежение при этом останавливается."""
        self.stop_capture()
        if self.active:
            self.toggle()
        self.locked = False
        self.spam_kind = kind
        self.settings_open = False
        log(f"режим: {kind or 'экран выбора'}")
        self.status_state = ("key", "st_off", {}, DIM)
        self.build_all()

    def on_lang(self, lang):
        self.stop_capture()
        if lang == self.lang:
            return
        self.lang = lang
        set_ui_lang(lang)
        log(f"язык интерфейса: {lang}")
        key = self.cur_key if self.spam_kind == "normal" else None
        tier = self.tier_index() if key else None
        self.build_all()
        if tier is not None and key in self.all_groups:  # перестройка сбрасывает выбор мода - вернуть
            row = next((i for i, r in enumerate(self.rows) if r == ("mod", key)), None)
            if row is not None:
                self.lb_mods.selection_set(row)
            self.cur_key = key
            self.lb_tiers.selection_set(tier)
            self.fill_tiers(keep_tier=True)

    def build_left(self):
        c = ctk.CTkScrollableFrame(self.root, fg_color=CARD, corner_radius=12,
                                   label_text=self.t("panel_item"), label_font=ui_font(13, True),
                                   label_text_color=DIM, label_fg_color=CARD)
        c.grid(row=1, column=0, sticky="nsew", padx=(14, 7), pady=(8, 7))
        pad = {"padx": 6, "pady": (2, 8)}

        ctk.CTkLabel(c, text=self.t("category"), text_color=TXT).pack(anchor="w", padx=6)
        grid = ctk.CTkFrame(c, fg_color="transparent")
        grid.pack(fill="x", padx=2, pady=(2, 8))
        for n, cat in enumerate([x[0] for x in self.db["categories"]] if self.db else []):
            b = ctk.CTkButton(grid, text=CAT_SHORT.get(cat, cat), height=28, width=92,
                              font=ui_font(11), fg_color=CARD2, hover_color=HDR, text_color=TXT,
                              command=lambda cc=cat: self.on_category(cc))
            b.grid(row=n // 3, column=n % 3, padx=3, pady=3, sticky="ew")
            self.cat_buttons[cat] = b
        for col in range(3):
            grid.grid_columnconfigure(col, weight=1)

        ctk.CTkLabel(c, text=self.t("item_type"), text_color=TXT).pack(anchor="w", padx=6)
        self.cb_cls = ctk.CTkComboBox(c, values=[""], variable=self.v_cls, state="readonly",
                                      command=lambda v: self.on_class(v))
        self.cb_cls.pack(fill="x", **pad)

        ctk.CTkLabel(c, text=self.t("attr"), text_color=TXT).pack(anchor="w", padx=6)
        ag = ctk.CTkFrame(c, fg_color="transparent")
        ag.pack(fill="x", padx=2, pady=(2, 8))
        for n, (key, label) in enumerate([("all", self.t("attr_all"))] + ATTRS):
            b = ctk.CTkButton(ag, text=label, height=26, width=70, font=ui_font(11),
                              fg_color=CARD2, hover_color=HDR, text_color=TXT,
                              command=lambda k=key: self.on_attr(k))
            b.grid(row=n // 4, column=n % 4, padx=2, pady=2, sticky="ew")
            self.attr_buttons[key] = b
        for col in range(4):
            ag.grid_columnconfigure(col, weight=1)

        ctk.CTkLabel(c, text=self.t("base"), text_color=TXT).pack(anchor="w", padx=6)
        self.cb_base = ctk.CTkComboBox(c, values=[""], variable=self.v_base, state="readonly",
                                       command=self.on_base)
        self.cb_base.pack(fill="x", **pad)

        # тип энчанта: показывается только для кластерных джевелов (см. update_enchants)
        self.ench_box = ctk.CTkFrame(c, fg_color="transparent")
        ctk.CTkLabel(self.ench_box, text=self.t("enchant"), text_color=TXT).pack(anchor="w", padx=6)
        self.cb_ench = ctk.CTkComboBox(self.ench_box, values=[""], variable=self.v_ench,
                                       state="readonly",
                                       command=lambda _v: self.refresh_mods(keep_sel=False))
        self.cb_ench.pack(fill="x", padx=6, pady=(2, 8))

        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=(2, 0))
        self.row_ilvl = row
        ctk.CTkLabel(row, text=self.t("ilvl"), text_color=TXT).pack(side="left")
        # значение можно вписать с клавиатуры (Enter или пауза), ползунок тоже работает
        self.e_ilvl = ctk.CTkEntry(row, width=60, justify="center", text_color=ACCENT,
                                   font=ui_font(14, True), validate="key",
                                   validatecommand=(self.root.register(self.valid_ilvl), "%P"))
        self.e_ilvl.insert(0, str(self.v_ilvl.get()))
        self.e_ilvl.pack(side="right")
        self.e_ilvl.bind("<KeyRelease>", self.on_ilvl_key)
        self.e_ilvl.bind("<Return>", self.on_ilvl_return)
        self.e_ilvl.bind("<FocusOut>", self.commit_ilvl)
        # клик выделяет всё число, чтобы новое набиралось поверх старого
        self.e_ilvl.bind("<FocusIn>", self.select_ilvl)
        self.e_ilvl.bind("<ButtonRelease-1>", self.select_ilvl)
        self.sl = ctk.CTkSlider(c, from_=1, to=100, number_of_steps=99, command=self.on_ilvl)
        self.sl.set(self.v_ilvl.get())
        self.sl.pack(fill="x", **pad)

        self.lb_inf = ctk.CTkLabel(c, text=self.t("influence"), text_color=TXT)
        self.lb_inf.pack(anchor="w", padx=6)
        grid = ctk.CTkFrame(c, fg_color="transparent")
        grid.pack(fill="x", padx=6, pady=(2, 8))
        for n, (iid, name) in enumerate(self.db["influences"] if self.db else []):
            cb = ctk.CTkCheckBox(grid, text=name, variable=self.v_inf[iid], width=100,
                                 command=lambda i=iid: self.on_inf(i))
            cb.grid(row=n // 2, column=n % 2, sticky="w", pady=3)
            self.inf_boxes.append(cb)

        ctk.CTkFrame(c, height=1, fg_color=CARD2).pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(c, text=self.t("condition"), text_color=TXT).pack(anchor="w", padx=6)
        for m, key in ((MODE_ANY, "mode_any"), (MODE_ONLY, "mode_only")):
            ctk.CTkRadioButton(c, text=self.t(key), variable=self.v_mode, value=m).pack(
                anchor="w", padx=6, pady=3)
        self.build_common_options(c)

    def build_common_options(self, c):
        pad = {"padx": 6, "pady": (2, 8)}
        ctk.CTkLabel(c, text=self.t("currency"), text_color=TXT).pack(anchor="w", padx=6, pady=(8, 0))
        orbs = MAP_CRAFTS if self.spam_kind == "map" else ITEM_CRAFTS
        if self.v_cur.get() not in orbs:
            self.v_cur.set(orbs[0])
        ctk.CTkComboBox(c, values=orbs, variable=self.v_cur, state="readonly").pack(fill="x", **pad)
        ctk.CTkSwitch(c, text=self.t("sound"), variable=self.v_sound).pack(
            anchor="w", padx=6, pady=(2, 8))
        ctk.CTkSwitch(c, text=self.t("poe_only"), variable=self.v_poe_only).pack(
            anchor="w", padx=6, pady=(0, 8))
        ctk.CTkLabel(c, text=self.t("speed"), text_color=TXT).pack(anchor="w", padx=6)
        self.seg_speed = ctk.CTkSegmentedButton(
            c, values=[self.t("fast"), self.t("safe")], command=self.on_speed)
        self.seg_speed.set(self.t(self.speed_key))
        self.seg_speed.pack(fill="x", padx=6, pady=(2, 4))
        ctk.CTkLabel(c, text=self.t("speed_hint"), text_color=DIM, wraplength=275,
                     justify="left").pack(anchor="w", padx=6, pady=(0, 10))

    def on_speed(self, shown):
        self.speed_key = "fast" if shown == self.t("fast") else "safe"

    def build_mods(self):
        c = card(self.root, self.t("panel_mod"))
        c.grid(row=1, column=1, sticky="nsew", padx=7, pady=(8, 7))
        self.seg = ctk.CTkSegmentedButton(c, values=list(TABS), variable=self.v_tab,
                                          command=lambda _v: self.refresh_mods(keep_sel=False),
                                          font=ui_font(12, True))
        self.seg.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkEntry(c, textvariable=self.v_search, placeholder_text=self.t("search_ph")).pack(
            fill="x", padx=14, pady=(0, 8))
        fr, self.lb_mods = make_list(c)
        fr.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.lb_mods.bind("<<ListboxSelect>>", self.on_mod)
        ctk.CTkLabel(c, text=self.t("custom_lbl"), text_color=DIM, wraplength=330,
                     justify="left").pack(anchor="w", padx=14)
        ctk.CTkEntry(c, textvariable=self.v_text, placeholder_text=self.t("custom_ph")).pack(
            fill="x", padx=14, pady=(2, 12))

    def build_right(self):
        box = ctk.CTkFrame(self.root, fg_color="transparent")
        box.grid(row=1, column=2, sticky="nsew", padx=(7, 14), pady=(8, 7))
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=3)
        box.grid_rowconfigure(1, weight=2)

        c = card(box, self.t("panel_tier"))
        c.grid(row=0, column=0, sticky="nsew", pady=(0, 7))
        self.lb_hint = ctk.CTkLabel(c, text=self.t("pick_mod"), text_color=DIM,
                                    wraplength=340, justify="left")
        self.lb_hint.pack(anchor="w", padx=14, pady=(0, 6))
        # кнопка и подпись прижаты к низу карточки (пакуются первыми), список занимает остальное
        ctk.CTkButton(c, text=self.t("add_target"), height=32, fg_color=SUCCESS,
                      hover_color=SUCCESS_HOVER, text_color=TXT, font=ui_font(12, True),
                      command=self.add_target).pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        self.lb_sum = ctk.CTkLabel(c, text="", text_color=OK, wraplength=340, justify="left",
                                   font=ui_font(12, True))
        self.lb_sum.pack(side="bottom", anchor="w", padx=14, pady=(0, 6))
        fr, self.lb_tiers = make_list(c)
        fr.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 6))
        self.lb_tiers.bind("<<ListboxSelect>>", self.on_tier)

        c2 = card(box, self.t("panel_targets"))
        c2.grid(row=1, column=0, sticky="nsew")
        self.seg_logic = ctk.CTkSegmentedButton(
            c2, values=[self.t("logic_any"), self.t("logic_all")], command=self.on_logic)
        self.seg_logic.set(self.t("logic_" + self.logic_key))
        self.seg_logic.pack(fill="x", padx=14, pady=(0, 6))
        row = ctk.CTkFrame(c2, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        row.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(row, text=self.t("remove_target"), height=28, fg_color=CARD2, hover_color=HDR,
                      text_color=TXT, command=self.remove_target).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(row, text=self.t("clear_targets"), height=28, fg_color=CARD2, hover_color=HDR,
                      text_color=TXT, command=self.clear_targets).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ctk.CTkLabel(c2, text=self.t("targets_hint"), text_color=DIM, anchor="w").pack(
            side="bottom", fill="x", padx=16, pady=(0, 4))
        fr2, self.lb_targets = make_list(c2)
        fr2.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 6))
        self.lb_targets.bind_action(self.remove_target_at)

    def on_logic(self, shown):
        self.logic_key = "any" if shown == self.t("logic_any") else "all"
        self.update_target()

    def build_bottom(self):
        b = ctk.CTkFrame(self.root, fg_color=CARD, corner_radius=12)
        b.grid(row=2, column=0, columnspan=3, sticky="ew", padx=14, pady=(7, 14))
        b.grid_columnconfigure(2, weight=1)
        self.btn = ctk.CTkButton(b, text="", height=48, width=230,
                                 font=ui_font(14, True), command=self.toggle)
        self.btn.grid(row=0, column=0, rowspan=3, padx=(14, 6), pady=14)
        self.hk_btn = ctk.CTkButton(b, text="", height=48, width=90, fg_color=CARD2, hover_color=HDR,
                                    text_color=TXT, command=self.start_capture)
        self.hk_btn.grid(row=0, column=1, rowspan=3, padx=(0, 8), pady=14)
        self.status = ctk.CTkLabel(b, text="", font=ui_font(16, True), text_color=DIM,
                                   anchor="w", justify="left", wraplength=770)
        self.status.grid(row=0, column=2, sticky="ew", padx=6, pady=(12, 0))
        self.lb_target = ctk.CTkLabel(b, text="", anchor="w", justify="left", wraplength=770,
                                      font=ui_font(12, True))
        self.lb_target.grid(row=1, column=2, sticky="ew", padx=6)
        hint = "map_hint_bottom" if self.spam_kind == "map" else "hint_bottom"
        self.lb_bottom_hint = ctk.CTkLabel(b, text=self.t(hint, key=self.hotkey), text_color=DIM,
                                           anchor="w", wraplength=770, justify="left")
        self.lb_bottom_hint.grid(row=2, column=2, sticky="ew", padx=6, pady=(0, 12))
        self.status.bind("<Configure>", self.fit_bottom_text)
        ctk.CTkButton(b, text=self.t("open_log"), width=110, height=28, fg_color=CARD2,
                      hover_color=HDR, text_color=TXT,
                      command=lambda: os.startfile(LOG_PATH) if os.path.exists(LOG_PATH) else None
                      ).grid(row=0, column=3, padx=14, pady=(12, 0), sticky="ne")
        self.style_start_button()

    def fit_bottom_text(self, _event=None):
        """Перенос строк внизу по фактической ширине колонки: она зависит от окна и кнопок."""
        width = int(self.status.winfo_width() / ctk.ScalingTracker.get_widget_scaling(self.status)) - 4
        width = min(770, width)
        if width < 100 or width == self.status.cget("wraplength"):  # окно ещё не разложено или без изменений
            return
        for label in (self.status, self.lb_target, self.lb_bottom_hint):
            label.configure(wraplength=width)

    # ------------------------------------------------------------ выбор из базы
    @staticmethod
    def base_label(b):
        a = ATTR_LABEL.get(b.get("attr"))
        return f'{b["name"]} ({a}, ilvl {b["ilvl"]})' if a else f'{b["name"]} (ilvl {b["ilvl"]})'

    def cur_base(self):
        v = self.v_base.get()
        vals = [self.base_label(b) for b in self.base_list]
        return self.base_list[vals.index(v)] if v in vals else (self.base_list[0] if self.base_list else None)

    def on_category(self, cat, cls=None, base_name=None):
        self.v_cat.set(cat)
        for name, b in self.cat_buttons.items():
            b.configure(fg_color=ACCENT if name == cat else CARD2,
                        hover_color=ACCENT_HOVER if name == cat else HDR,
                        text_color=ON_ACCENT if name == cat else TXT)
        classes = next(c for n, c in self.db["categories"] if n == cat)
        self.cb_cls.configure(values=classes)
        self.on_class(cls if cls in classes else classes[0], base_name)

    def on_class(self, cls, base_name=None):
        self.v_cls.set(cls)
        self.class_bases = self.db["classes"].get(cls, [])
        self.apply_attr(base_name)

    def on_base(self, _v=None):
        self.update_enchants()
        self.refresh_mods(keep_sel=False)

    def update_enchants(self):
        """У кластерных джевелов набор модов зависит от типа энчанта (Attack Damage, Life, ...)."""
        base = self.cur_base()
        lst = (self.db.get("cluster", {}).get(base["name"], []) if base and
               self.v_cls.get() == "Cluster Jewel" else [])
        if not lst:
            self.ench_tags = {}
            self.ench_box.pack_forget()
            return
        self.ench_tags = {e["name"]: e["tag"] for e in lst}
        names = list(self.ench_tags)
        self.cb_ench.configure(values=names)
        if self.v_ench.get() not in self.ench_tags:
            self.v_ench.set(names[0])
        self.ench_box.pack(fill="x", before=self.row_ilvl)

    def on_attr(self, key):
        self.v_attr.set(key)
        self.apply_attr(None)

    def apply_attr(self, base_name):
        """Оставляет в списке баз только выбранный тип атрибутов (STR, STR/DEX, ...)."""
        cls = self.v_cls.get()
        avail = {b.get("attr") for b in self.class_bases} - {None}
        if self.v_attr.get() != "all" and self.v_attr.get() not in avail:
            self.v_attr.set("all")
        cur = self.v_attr.get()
        for key, btn in self.attr_buttons.items():
            usable = key == "all" or key in avail
            btn.configure(state="normal" if usable else "disabled",
                          fg_color=ACCENT if key == cur else CARD2,
                          hover_color=ACCENT_HOVER if key == cur else HDR,
                          text_color=(ON_ACCENT if key == cur else TXT) if usable else TXT_OFF)
        self.base_list = [b for b in self.class_bases if cur == "all" or b.get("attr") == cur]
        labels = [self.base_label(b) for b in self.base_list]
        self.cb_base.configure(values=labels or [""])
        self.v_base.set(next((self.base_label(b) for b in self.base_list if b["name"] == base_name),
                             labels[0] if labels else ""))
        self.update_enchants()
        has_inf = cls in self.db["inf_prefix"]  # у джевелов и флаконов влияний нет
        for cb in self.inf_boxes:
            cb.configure(state="normal" if has_inf else "disabled")
        self.lb_inf.configure(text_color=TXT if has_inf else DIM)
        self.refresh_mods(keep_sel=False)

    def set_ilvl_entry(self, value):
        self.e_ilvl.delete(0, "end")
        self.e_ilvl.insert(0, str(value))

    def apply_ilvl(self, n):
        self.v_ilvl.set(n)
        if self._after:
            self.root.after_cancel(self._after)
        self._after = self.root.after(150, self.refresh_mods)

    def on_ilvl(self, value):  # ползунок
        n = int(round(value))
        self.set_ilvl_entry(n)
        self.apply_ilvl(n)

    def cancel_typing(self):
        if self._typing:
            self.root.after_cancel(self._typing)
            self._typing = None

    @staticmethod
    def valid_ilvl(new_text):
        # в поле помещается только пусто или 1..100: буквы, знаки и 101+ не вводятся вовсе
        return re.fullmatch(r"|[1-9][0-9]?|100", new_text) is not None

    def select_ilvl(self, _event=None):
        self.e_ilvl.select_range(0, "end")
        self.e_ilvl.icursor("end")

    def on_ilvl_return(self, _event=None):
        self.commit_ilvl()
        self.select_ilvl()

    def on_ilvl_key(self, event):
        if event.keysym in ("Return", "Tab"):
            return
        self.cancel_typing()
        if self.e_ilvl.get():  # пустое поле не трогаем: пользователь ещё набирает
            self._typing = self.root.after(700, self.commit_ilvl)

    def commit_ilvl(self, _event=None):
        self.cancel_typing()
        if self.spam_kind != "normal" or not self.e_ilvl.winfo_exists():
            return
        raw = self.e_ilvl.get()
        n = min(100, max(1, int(raw))) if raw.isdigit() else self.v_ilvl.get()
        self.set_ilvl_entry(n)
        self.sl.set(n)
        if n != self.v_ilvl.get():
            self.apply_ilvl(n)

    def on_inf(self, iid):
        if self.v_inf[iid].get():
            self.inf_order.append(iid)
            while len(self.inf_order) > 2:
                self.v_inf[self.inf_order.pop(0)].set(False)
        elif iid in self.inf_order:
            self.inf_order.remove(iid)
        self.refresh_mods()

    def section_order(self, sections):
        order = ["STANDARD"] + [self.names[i].upper() for i in self.inf_order] + IMPLICIT_ORDER
        return sorted(sections, key=lambda s: order.index(s) if s in order else 99)

    def refresh_mods(self, keep_sel=True):
        base = self.cur_base()
        if not base or not self.db or self.spam_kind != "normal":
            return
        prev = self.cur_key if keep_sel else None
        cls = self.v_cls.get()
        infl = self.inf_order if cls in self.db["inf_prefix"] else []
        extra = [self.ench_tags[self.v_ench.get()]] if self.v_ench.get() in self.ench_tags else []
        self.all_groups = groups_for(self.db, cls, base, self.v_ilvl.get(), infl, extra)
        self.fill_rows(prev)

    def fill_rows(self, select_key=None):
        tab = self.v_tab.get()
        q = self.v_search.get().lower().strip()
        sections = {}
        for key, g in self.all_groups.items():
            if key[1] not in TABS[tab]:
                continue
            label = group_label(g)
            if q and q not in label.lower():
                continue
            sections.setdefault(section_of(key, g, self.names), []).append((label, key))
        top = self.lb_mods.yview()[0]
        self.rows = []
        self.lb_mods.delete(0, "end")
        for sec in self.section_order(sections):
            items = sorted(sections[sec])
            shut = (tab, sec) in self.collapsed
            self.rows.append(("hdr", sec))
            self.lb_mods.insert("end", f'{"▶" if shut else "▼"}  {sec}  ({len(items)})')
            self.lb_mods.itemconfig("end", bg=HDR, fg=ACCENT, selectbackground=HDR,
                                    selectforeground=ACCENT, indent=(8, 8))
            if shut:
                continue
            for label, key in items:
                self.rows.append(("mod", key))
                self.lb_mods.insert("end", label)
                self.lb_mods.itemconfig("end", indent=(24, 38))
        if not self.rows:
            self.lb_mods.insert("end", self.t("no_mods_tab"))
        self.lb_mods.yview_moveto(top)
        sel = next((i for i, r in enumerate(self.rows) if r == ("mod", select_key)), None)
        if sel is not None:
            self.lb_mods.selection_set(sel)
            self.fill_tiers(keep_tier=True)
        elif select_key is None or select_key not in self.all_groups:
            self.clear_tiers()

    def clear_tiers(self):
        self.cur_key = None
        self.rules = None
        self.update_target()
        self.lb_tiers.delete(0, "end")
        self.lb_hint.configure(text=self.t("pick_mod"))
        self.lb_sum.configure(text="")

    def on_mod(self, _e=None):
        sel = self.lb_mods.curselection()
        if not sel or sel[0] >= len(self.rows):
            return
        kind, val = self.rows[sel[0]]
        if kind == "hdr":  # клик по заголовку секции сворачивает/разворачивает её
            self.collapsed.symmetric_difference_update({(self.v_tab.get(), val)})
            self.fill_rows(self.cur_key)
            return
        self.cur_key = val
        self.fill_tiers(keep_tier=False)

    def fill_tiers(self, keep_tier):
        mods = self.all_groups[self.cur_key]["mods"]
        ilvl = self.v_ilvl.get()
        old = self.tier_index() if keep_tier else None
        self.lb_tiers.delete(0, "end")
        for n, m in enumerate(mods):
            nm = f'{m["name"]}:  ' if m["name"] else ""
            self.lb_tiers.insert("end", f'T{n + 1}   ilvl {m["lvl"]}   {nm}{tier_text(m)}')
            self.lb_tiers.itemconfig("end", indent=(10, 24))
        first = next((n for n, m in enumerate(mods) if m["lvl"] <= ilvl), 0)
        pick = old if old is not None and old < len(mods) and mods[old]["lvl"] <= ilvl else first
        self.lb_tiers.selection_set(pick)
        self.lb_tiers.see(pick)
        self.on_tier()

    def tier_index(self):
        sel = self.lb_tiers.curselection()
        return sel[0] if sel else None

    def on_tier(self, _e=None):
        n = self.tier_index()
        if n is None or self.cur_key is None:
            return
        mods = self.all_groups[self.cur_key]["mods"]
        ilvl = self.v_ilvl.get()
        if mods[n]["lvl"] > ilvl:  # такой тир на этом ilvl не выпадет - выбираем лучший доступный
            n = next((i for i, m in enumerate(mods) if m["lvl"] <= ilvl), 0)
            self.lb_tiers.selection_clear(0, "end")
            self.lb_tiers.selection_set(n)
        self.rules = make_accepted(self.all_groups, self.cur_key, n)
        for i, m in enumerate(mods):
            self.lb_tiers.itemconfig(i, bg=OK_BG if i <= n else CARD2,
                                     fg=DIM if m["lvl"] > ilvl else TXT)
        self.lb_hint.configure(text=f"{group_label(self.all_groups[self.cur_key])}\n"
                                    f"{self.t('tier_hint')}")
        self.update_target()
        log(f"ВЫБОР: {self.v_cls.get()} / {(self.cur_base() or {}).get('name')} ilvl {ilvl} "
            f"влияния {self.inf_order} | мод: {group_label(self.all_groups[self.cur_key])} | "
            f"до T{n + 1}")
        extra = self.t("implicit_note") if self.cur_key[1] in IMPLICIT_TYPES else ""
        self.lb_sum.configure(text=self.t("stop_at", t=tier_str(n + 1)) + extra)

    # ------------------------------------------------------------ цели
    def add_target(self):
        """Добавляет выбранный мод и тир в список целей (тот же мод - обновляет тир)."""
        if not self.rules or self.cur_key not in self.all_groups:
            return
        g = self.all_groups[self.cur_key]
        item = {"key": self.cur_key, "best": max(r["tier"] for r in self.rules), "rules": self.rules,
                "type": self.cur_key[1],
                "extra": [self.ench_tags[self.v_ench.get()]] if self.v_ench.get() in self.ench_tags else [],
                "label": (f"({self.v_ench.get()}) " if self.ench_tags else "")
                         + f"[{section_of(self.cur_key, g, self.names)}] {group_label(g)}"}
        for i, t in enumerate(self.targets):
            if t["key"] == item["key"]:
                self.targets[i] = item
                break
        else:
            self.targets.append(item)
        log(f"ЦЕЛЬ добавлена: {item['label']} | {tier_str(item['best'])} | всего целей: {len(self.targets)}")
        self.targets_changed()

    def remove_target(self):
        sel = self.lb_targets.curselection()
        if sel:
            self.remove_target_at(sel[0])

    def remove_target_at(self, i):
        if 0 <= i < len(self.targets):
            removed = self.targets.pop(i)
            log(f"ЦЕЛЬ удалена: {removed['label']}")
            self.targets_changed()

    def reset_all(self):
        """Сбрасывает цели, выбранный мод, поиск и свой текст; останавливает слежение."""
        self.stop_capture()
        confirm = "map_reset_confirm" if self.spam_kind == "map" else "reset_confirm"
        if not messagebox.askyesno("PoE Craft Helper", self.t(confirm)):
            return
        log("СБРОС ВСЕГО")
        if self.active:
            self.toggle()
        if self.spam_kind == "map":
            self.v_map_search.set("")
            self.v_map_custom.set("")
            for v in self.v_mins.values():
                v.set("")
            self.clear_bans()
            self.set_status_key("st_off", DIM)
            return
        self.targets, self.target_rules = [], []
        self.v_text.set("")
        self.v_search.set("")
        self.collapsed.clear()
        self.locked = False
        self.last_text = ""
        self.rolls = 0
        self.refresh_mods(keep_sel=False)
        self.refresh_target_list()
        self.update_target()
        self.set_status_key("st_off", DIM)

    def clear_targets(self):
        self.targets = []
        log("ЦЕЛИ очищены")
        self.targets_changed()

    def targets_changed(self):
        self.target_rules = [t["rules"] for t in self.targets]
        self.refresh_target_list()
        self.update_target()

    def refresh_target_list(self):
        self.lb_targets.delete(0, "end")
        if not self.targets:
            self.lb_targets.insert("end", self.t("targets_empty"))
            self.lb_targets.itemconfig("end", fg=DIM, selectbackground=CARD2, selectforeground=DIM)
            return
        for n, t in enumerate(self.targets, 1):
            self.lb_targets.insert("end", f'{n}.  {t["label"]}  |  {tier_str(t["best"])}', action="✕")
            self.lb_targets.itemconfig("end", indent=(10, 26))

    def update_target(self):
        """Строка внизу: что именно сейчас отслеживается (чтобы не промахнуться с выбором)."""
        if self.spam_kind is None:
            return
        if self.spam_kind == "map":
            self.update_map_target()
            return
        if self.targets:
            txt = "  +  ".join(f'{t["label"]} | {tier_str(t["best"])}' for t in self.targets)
            key = "target_all" if self.logic_key == "all" else "target_any"
            self.lb_target.configure(text=self.t(key, n=len(self.targets), t=txt), text_color=OK)
        elif self.rules and self.cur_key in self.all_groups:
            g = self.all_groups[self.cur_key]
            best = max(r["tier"] for r in self.rules)
            txt = f"[{section_of(self.cur_key, g, self.names)}] {group_label(g)} | {tier_str(best)}"
            self.lb_target.configure(text=self.t("target_sel", t=txt), text_color=OK)
        elif self.v_text.get().strip():
            self.lb_target.configure(text=self.t("target_text", t=self.v_text.get().strip()),
                                     text_color=OK)
        else:
            self.lb_target.configure(text=self.t("target_none"), text_color=ERR)

    # ------------------------------------------------------------ работа
    def sync_cfg(self):
        self.cfg = {"mode": self.v_mode.get(), "text": self.v_text.get(),
                    "kind": self.spam_kind, "sound": self.v_sound.get(), "currency": self.v_cur.get(),
                    "banned": frozenset(self.map_banned), "custom": tuple(self.map_custom),
                    "mins": self.map_mins(),
                    "speed": self.speed_key, "logic": self.logic_key,
                    "poe_only": self.v_poe_only.get()}
        self.root.after(200, self.sync_cfg)

    # статус хранится как «ключ перевода», чтобы пересобираться на другом языке
    def set_status_key(self, key, color, /, **fmt):
        self.status_state = ("key", key, fmt, color)
        self.render_status()

    def set_status_raw(self, text, color):
        self.status_state = ("raw", text, {}, color)
        self.render_status()

    def render_status(self):
        kind, val, fmt, color = self.status_state
        text = self.t(val, **fmt) if kind == "key" else val
        try:
            self.status.configure(text=text, text_color=color)
        except Exception:
            pass

    def style_start_button(self):
        self.btn.configure(text=self.t("stop_btn" if self.active else "start_btn", key=self.hotkey),
                           fg_color=DANGER if self.active else ACCENT,
                           hover_color=DANGER_HOVER if self.active else ACCENT_HOVER,
                           text_color=TXT if self.active else ON_ACCENT)
        self.style_hotkey_button()

    # ------------------------------------------------------------ клавиша слежения
    def register_hotkey(self, key):
        token = object()
        handle = keyboard.add_hotkey(key, lambda: self.root.after(0, self.on_registered_hotkey, key, token))
        self._hk_token = token
        return handle

    def on_registered_hotkey(self, key, token):
        """Старая регистрация, которую не удалось снять, не сработает, даже если вернуться к её клавише."""
        if token is self._hk_token:
            self.on_hotkey(key)

    def on_hotkey(self, key: str) -> None:
        if not self.capturing and key == self.hotkey:
            self.toggle()

    def set_hotkey(self, key: str) -> bool:
        """Меняет клавишу слежения. False - новая не назначена, старая продолжает работать."""
        if key == self.hotkey and self._hk_track is not None:
            return True
        if normalize_hotkey(key) != key:
            return False
        try:
            handle = self.register_hotkey(key)
        except Exception as e:  # noqa: BLE001 - набор исключений библиотека не описывает
            log(f"клавиша {key} не назначена: {type(e).__name__}")
            return False
        old, self._hk_track = self._hk_track, handle
        log(f"клавиша слежения: {self.hotkey} -> {key}")
        self.hotkey = key
        if old is not None:
            try:
                keyboard.remove_hotkey(old)
            except Exception as e:  # noqa: BLE001 - старую регистрацию отсеет on_registered_hotkey
                log(f"старая клавиша не снята: {type(e).__name__}")
        if self.hk_btn is not None:
            self.style_start_button()
            hint = "map_hint_bottom" if self.spam_kind == "map" else "hint_bottom"
            self.lb_bottom_hint.configure(text=self.t(hint, key=key))
        return True

    def style_hotkey_button(self):
        self.hk_btn.configure(text=self.t("hk_btn", key=self.hotkey),
                              state="disabled" if self.active else "normal",
                              fg_color=SEL_BG if self.capturing else CARD2,
                              hover_color=SEL_HOVER if self.capturing else HDR)

    def start_capture(self) -> None:
        """Ждёт новую клавишу слежения; повторный вызов отменяет ожидание."""
        if self.capturing:
            self.stop_capture()
            return
        if self.active or self.hk_btn is None:
            return
        self.capturing, self._cap_key, self._cap_status = True, None, self.status_state
        self.root.focus_set()
        self.style_hotkey_button()
        self.set_status_key("hk_press", WARN, keys=ALLOWED_TEXT)

    def stop_capture(self) -> None:
        if not self.capturing:
            return
        self.capturing, self._cap_key = False, None
        if self.status_state[1] in ("hk_press", "hk_denied"):  # более новый статус не затираем
            self.status_state = self._cap_status
            self.render_status()
        self.style_hotkey_button()

    def on_capture_press(self, event):
        if not self.capturing:
            return None
        if event.keysym == "Escape":
            self.stop_capture()
            return "break"
        self._cap_key = normalize_hotkey(event.keysym)
        if self._cap_key is None:
            self.set_status_key("hk_denied", ERR, keys=ALLOWED_TEXT)
        return "break"

    def on_capture_release(self, event):
        """Назначаем на отпускании: автоповтор удержанной клавиши иначе сразу включил бы слежение."""
        if not self.capturing:
            return None
        key = normalize_hotkey(event.keysym)
        if key is not None and key == self._cap_key:
            self.stop_capture()
            if not self.set_hotkey(key):
                self.set_status_key("hk_failed", ERR, key=key, old=self.hotkey)
        return "break"

    def window_has_focus(self):
        return bool(self.root.tk.call("focus"))  # пусто, если активно окно другой программы

    def on_capture_focus_out(self, event):
        # уход фокуса из поля ввода не считается; при быстром клике событие нажатия приходит уже после
        # начала захвата, поэтому смотрим, где фокус на самом деле
        if self.capturing and event.widget is self.root and not self.window_has_focus():
            self.stop_capture()

    def on_capture_click(self, event):
        if not self.capturing:
            return None
        path, own = str(event.widget), str(self.hk_btn)
        if path == own or path.startswith(own + "."):
            # отменит start_capture на отпускании; "break" не даёт CTk забрать фокус у окна: иначе захват
            # отменился бы уже на нажатии, а отпускание начало бы его заново
            return "break"
        self.stop_capture()
        return None

    def toggle(self):
        self.stop_capture()
        if self.spam_kind is None:
            return
        if not self.active and self.spam_kind == "map":
            if not self.map_has_filter():
                self.set_status_key("map_need_filter", ERR)
                log("СТАРТ отклонён: фильтр карт пуст")
                return
        elif not self.active:
            if not self.targets and self.rules:  # цель не добавляли - берём выбранный мод
                self.add_target()
            if not self.targets and not self.v_text.get().strip():
                self.set_status_key("need_target", ERR)
                log("СТАРТ отклонён: мод не выбран")
                return
        self.active = not self.active
        log(f"{'СТАРТ слежения' if self.active else 'СТОП слежения'} | логика: {self.logic_key} | "
            f"цель: {self.lb_target.cget('text')}")
        self.locked = False
        self.rolls = 0
        self.last_text = ""
        self.unresolved = False
        self.style_start_button()
        self.set_status_key("st_on" if self.active else "st_off", TXT if self.active else DIM)
        if self.busy:
            return  # прошлый клик ещё проверяется: эталон запишет эта проверка, место клика прежнее
        self.last_pos = None
        if self.active:  # эталон снимаем ПОСЛЕ сброса состояния
            threading.Thread(target=self.take_baseline, daemon=True).start()

    def unlock(self):
        self.locked = False
        if self.active:
            self.set_status_key("st_unlocked", TXT)

    def mouse_filter(self, msg, data):
        """Блокирует ЛКМ, пока идёт проверка или мод уже выпал. Ничего не нажимает за вас."""
        if msg == 0x201:  # WM_LBUTTONDOWN
            # клики вне окна игры (в том числе по самой программе) не трогаем
            ours = self.active and self.cfg.get("poe_only", True) and not poe_is_foreground()
            self.swallowed = self.active and not ours and (self.locked or self.busy)
            if self.swallowed:
                log(f"клик заблокирован ({'мод выпал, ждём F9' if self.locked else 'идёт проверка'})")
                self.listener.suppress_event()
            if self.active and not ours:
                self.click_mods = modifiers_held()
        elif msg == 0x202 and self.swallowed:  # парный WM_LBUTTONUP
            self.swallowed = False
            self.listener.suppress_event()

    def take_busy(self) -> bool:
        """Занимает busy. False - уже занят: снимать его будет тот, кто занял."""
        with self.busy_lock:
            if self.busy:
                return False
            self.busy = True
            return True

    def on_click(self, x, y, button, pressed):
        if (self.active and not pressed and button == mouse.Button.left and not self.busy
                and (not self.cfg.get("poe_only", True) or poe_is_foreground()) and self.take_busy()):
            # курсор ушёл на другое место (возможно, другой предмет): эталон прошлого ролла
            # больше не годится, ждём ответ сервера дольше
            moved = self.last_pos is None or abs(x - self.last_pos[0]) + abs(y - self.last_pos[1]) > 25
            if moved and self.last_pos is not None:
                self.last_text = ""
            self.last_pos = (x, y)
            threading.Thread(target=self.read_and_check, daemon=True).start()

    @staticmethod
    def grab(gap, poll, on_error=lambda _e: None):
        """Копирует предмет и ждёт текст в буфере. Пустая строка, если не вышло.
        on_error получает ошибку занятого буфера: проверку она не прерывает."""
        try:
            pyperclip.copy("")
        except pyperclip.PyperclipException as e:
            on_error(e)
            return ""
        held = copy_item(gap)
        limit = time.time() + 0.25
        for _ in range(int(0.25 / poll)):
            time.sleep(poll)
            try:
                t = pyperclip.paste()
            except pyperclip.PyperclipException as e:
                on_error(e)
                if time.time() >= limit:  # pyperclip сам ждёт занятый буфер до 0,5 с: не копим ожидания
                    return ""
                continue
            if t:
                # Ctrl или Alt пропали посреди копирования: текст мог прийти без заголовков модов.
                # Дождаться его всё равно надо, иначе он попадёт в следующее чтение
                return t if held else ""
        return ""

    def log_clip_error(self, error):
        if not self.clip_error_logged:
            self.clip_error_logged = True
            log(f"буфер обмена недоступен: {type(error).__name__}")

    def take_baseline(self):
        """Эталон: текст предмета до первого клика (чтобы отличить ответ сервера от старого состояния)."""
        if not self.take_busy():
            return  # клик успел раньше: эталон запишет его проверка
        try:
            self.clip_error_logged = False
            p = SPEEDS[self.cfg["speed"]]
            t = self.grab(p["gap"], p["poll"], self.log_clip_error)
            if t:
                self.last_text = t
            log(f"эталон предмета: {'получен' if t else 'НЕ получен (курсор не на предмете?)'}")
        finally:
            self.busy = False

    def read_and_check(self):
        t0 = time.time()
        try:
            self.clip_error_logged = False
            cfg = self.cfg
            p = SPEEDS[cfg["speed"]]
            before = self.last_text
            alt, shift = self.click_mods
            log(f"клик: Alt {'зажат' if alt else 'не зажат'}, Shift {'зажат' if shift else 'не зажат'}, "
                f"предмет до клика: {rarity_for_log(before)}")
            # Главное правило: результат клика - это ИЗМЕНИВШИЙСЯ предмет. Пока он такой же, как
            # после прошлого ролла, сервер ещё не ответил, и читать рано (иначе проверка отстаёт
            # на один ролл и нужный мод успевают перекликать).
            first_roll = not before  # эталона нет: первый раз ждём подольше
            may_be_late = self.unresolved and not first_roll
            self.unresolved = True  # остаётся и при исключении: итог этого клика ещё не известен
            time.sleep(max(p["first"], 0.7) if first_roll else p["first"])
            text, changed, tries = self.wait_for_change(before, t0, p)
            log(f"чтение: попыток {tries}, предмет изменился: {changed}"
                + ("" if changed else " (клик не дошёл или ролл дал тот же результат)")
                + f", сейчас: {rarity_for_log(text)}")
            if not text:
                log(f"ОШИБКА: предмет не скопирован за {int((time.time() - t0) * 1000)} мс")
                self.root.after(0, self.set_status_key, "not_copied", WARN)
                return
            if changed:
                if may_be_late:  # это мог быть опоздавший ответ на прошлый клик: ждём ответ на этот
                    wait_until(t0 + SETTLE)
                    fresh = self.grab(p["gap"], p["poll"], self.log_clip_error)
                    log(f"контрольное чтение: предмет изменился ещё раз: {bool(fresh) and fresh != text}")
                    text = fresh or text
                self.rolls += 1
            self.last_text = text
            self.unresolved = not changed  # F6 во время проверки мог сбросить его раньше времени
            ms = int((time.time() - t0) * 1000)
            check_roll = self.check_map_roll if cfg["kind"] == "map" else self.check_item_roll
            ok, msg = check_roll(cfg, text, ms, changed)
            self.show_result(cfg, ok, msg, text, changed)
        finally:
            self.busy = False

    def wait_for_change(self, before: str, t0: float, p: dict) -> tuple[str, bool, int]:
        """Читает предмет, пока он не станет другим или не выйдет срок.
        Возвращает последний непустой текст, изменился ли предмет и число попыток. Прежний предмет
        в ранних чтениях ничего не доказывает (ответа ещё не было), поэтому помним только поздние."""
        deadline, tries, notified, seen = t0 + p["max"], 0, False, ""
        while True:
            started = time.time()
            text = self.grab(p["gap"], p["poll"], self.log_clip_error)
            tries += 1
            if started >= min(t0 + LATE_AFTER, deadline):
                seen = text or seen
            if text and text != before:
                return text, True, tries
            if started >= deadline:
                return seen, False, tries
            now = time.time()
            late = now - t0 > LATE_AFTER
            if late and not notified:
                notified = True
                self.root.after(0, self.set_status_key, "wait_server", WARN)
            next_read = now + (max(p["retry"], LATE_RETRY) if late else p["retry"])
            # последнее чтение всегда в deadline: ещё одно прямо перед ним ничего не даст
            wait_until(next_read if deadline - next_read > LATE_RETRY / 2 else deadline)

    def check_item_roll(self, cfg, text, ms, changed):
        trace = []
        ctx = parse_item_context(self.db, text) if self.db else None
        rules_list = [resolve_target(self.db, t, ctx, self.res_cache) for t in list(self.targets)]
        trace.append("  предмет: " + (f"{ctx['cls']} / {ctx['base']['name']} ilvl {ctx['ilvl']} "
                                      f"влияния {ctx['infl']}" if ctx else "база не определена, "
                                      "используются сохранённые правила"))
        ok, code, data = check(text, cfg["text"], cfg["mode"], rules_list, trace, cfg["logic"])
        msg = self.t("res_" + code, **data) + f" [{self.t('ms', n=ms)}]"
        shown, parsed = result_for_log(text, data, trace)
        log(f"РОЛЛ #{self.rolls}{'' if changed else ', без изменений'} ({ms} мс) режим «{cfg['mode']}» "
            f"логика «{cfg['logic']}» -> {ok}: {code} {shown}\n--- текст предмета ---\n"
            f"{item_for_log(text)}\n--- разбор ---\n{parsed}")
        return ok, msg

    def check_map_roll(self, cfg, text, ms, changed):
        trace = []
        ok, code, data = check_map(text, cfg["banned"], cfg["custom"], cfg["mins"], self.map_known, trace)
        props = data.get("props", "")
        msg = self.t("res_" + code, **data) + (f"  [{props}]" if props else "") + f" [{self.t('ms', n=ms)}]"
        shown, parsed = result_for_log(text, data, trace)
        log(f"КАРТА #{self.rolls}{'' if changed else ', без изменений'} ({ms} мс) -> {ok}: {code} {shown} | "
            f"мины {cfg['mins']} | запрещено {len(cfg['banned'])} + {list(cfg['custom'])}\n"
            f"--- текст предмета ---\n{item_for_log(text)}\n--- разбор ---\n{parsed}")
        return ok, msg

    def show_stop(self, text):
        """В потоке окна: слежение могли выключить, тогда клики не блокируются и «СТОП» был бы неправдой."""
        if self.active:
            self.set_status_raw(text, OK)
        else:
            self.set_status_key("st_off", DIM)

    def show_result(self, cfg, ok, msg, text, changed):
        """Блокировка и сигнал, если цель выпала (в том числе на предмете, который клик не изменил)."""
        if ok:
            if self.active:  # могли выключить во время проверки
                self.locked = True
                if cfg["sound"]:
                    winsound.MessageBeep(winsound.MB_OK)
            self.root.after(0, self.show_stop, self.t("stop_found", msg=msg, n=self.rolls))
        elif ok is None:
            self.root.after(0, self.set_status_raw, msg, WARN)
        elif not changed:
            self.root.after(0, self.set_status_key, idle_status(cfg, text), WARN)
        elif rarity_of(text) == "Normal" and crafts_from_normal(cfg):
            self.root.after(0, self.set_status_key, "scoured", TXT)
        else:
            self.root.after(0, self.set_status_raw,
                            self.t("keep_rolling", n=self.rolls, msg=msg, cur=cfg["currency"]), TXT)

    def settings_data(self):
        return {"cat": self.v_cat.get(), "cls": self.v_cls.get(),
                "base": (self.cur_base() or {}).get("name") or self.v_base_name,
                "map": self.map_settings(),
                "ilvl": self.v_ilvl.get(), "influences": self.inf_order,
                "mode": self.v_mode.get(), "currency": self.v_cur.get(),
                "sound": self.v_sound.get(), "speed": self.speed_key,
                "logic": self.logic_key, "lang": self.lang, "hotkey": self.hotkey,
                "attr": self.v_attr.get(),
                "poe_only": self.v_poe_only.get(),
                "ench": self.v_ench.get(),
                "mode_icons": dict(self.mode_icons),
                "show_icons": self.v_show_icons.get()}

    def save_now(self):
        """Файл пишется целиком: запись одного ключа стёрла бы остальные настройки."""
        save_settings(self.settings_data())

    def close(self):
        self.stop_capture()
        self.save_now()
        try:
            self.listener.stop()
            keyboard.unhook_all()
        except Exception:
            pass
        # сначала дожидаемся конца копирования: до него слежение за Ctrl и Alt ещё нужно
        try:
            finish_copying()
            if self.key_watch:
                self.key_watch.stop()
        except Exception as e:  # noqa: BLE001 - окно должно закрыться в любом случае
            log(f"слежение за клавишами не остановлено: {type(e).__name__}")
        self.root.destroy()


def asset_path(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", *parts)


def icon_path():
    return asset_path("icon.ico")


def load_image(path, size):
    """Картинка, вписанная в квадрат size; без файла экран просто остаётся без картинки."""
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            k = size / max(im.size)
            return ctk.CTkImage(im, size=(max(1, round(im.width * k)), max(1, round(im.height * k))))
    except (OSError, SyntaxError, ValueError, DecompressionBombError) as e:  # Pillow на битом или огромном файле
        log(f"картинка не загружена: {type(e).__name__}")
        return None


def load_logo(size):
    return load_image(icon_path(), size)


def mode_icon_path(name):
    return asset_path("modes", f"{name}.png")


def load_mode_icon(name):
    """Иконка режима на главном экране."""
    return load_image(mode_icon_path(name), MODE_ICON)


def set_taskbar_icon(root, path):
    """Панель задач рисует иконку 24 px (при 100%), а Tk отдаёт ей 32 px, и сжатие выходит мутным.
    Отдаём вдвое больше нужного: так уменьшение ровно в 2 раза и чёткое."""
    user32 = ctypes.WinDLL("user32")
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_uint]
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
    size = round(48 * user32.GetDpiForSystem() / 96)
    icon = user32.LoadImageW(None, path, 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
    if icon:
        user32.SendMessageW(int(root.wm_frame(), 16), 0x80, 1, icon)  # WM_SETICON, ICON_BIG


def set_app_icon(root):
    """Своя иконка в рамке окна, в диалогах и на панели задач."""
    path = icon_path()
    try:
        if not getattr(sys, "frozen", False):  # при запуске из исходников панель задач берёт иконку Python
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PoECraftHelper")
        root.iconbitmap(default=path)
        root.iconbitmap(path)
        set_taskbar_icon(root, path)
    except (tk.TclError, OSError) as e:
        log(f"иконка не загружена: {type(e).__name__}")


if __name__ == "__main__":
    apply_theme()  # до создания окна, чтобы оно сразу было тёмным
    r = ctk.CTk()
    set_app_icon(r)
    App(r)
    r.mainloop()
