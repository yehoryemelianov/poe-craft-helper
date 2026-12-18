"""
PoE 1 Craft Helper: a safe crafting assistant. It never clicks anything by itself.

You click the currency yourself. After each of your clicks the program copies the item
(Ctrl+Alt+C, local, no server action), checks its mods and, when the wanted mod rolls,
blocks the left mouse button and plays a sound. One click = one server action.

F6 - start/stop watching, F9 - unblock clicks after a STOP.
"""
import json
import os
import threading
import time
import tkinter as tk
import winsound

from tkinter import messagebox

import customtkinter as ctk
import keyboard
import pyperclip
from pynput import mouse

from poe_core import (IMPLICIT_TYPES, LOG_PATH, MODE_ANY, MODE_ONLY, check, copy_item, group_label,
                      groups_for, load_db, log, make_accepted, parse_item_context,
                      parse_mods, poe_is_foreground, resolve_target, section_of, tier_text)
from poe_i18n import LANGS, tr
from poe_maps import check_map
from poe_maps_ui import MapMode
from poe_ui import (ACCENT, BG, CARD, CARD2, DIM, ERR, FONT, HDR, OK, OK_BG, ORBS, TXT, WARN,
                    WrapList, card, make_list)

CAT_SHORT = {"Body Armours": "Body Armour", "Boots": "Boots", "Gloves": "Gloves",
             "Helmets": "Helmets", "Jewellery": "Jewellery", "Offhands": "Offhands",
             "One-Handed Weapons": "1H Weapons", "Two-Handed Weapons": "2H Weapons",
             "Jewels": "Jewels", "Flasks": "Flasks"}
TABS = {"Prefixes": ("prefix",), "Suffixes": ("suffix",), "Implicits": IMPLICIT_TYPES}
IMPLICIT_ORDER = ["SEARING EXARCH", "EATER OF WORLDS", "CORRUPTED"]
# base attribute type: button order and labels
ATTRS = [("str", "STR"), ("str_int", "STR/INT"), ("str_dex", "STR/DEX"),
         ("dex", "DEX"), ("dex_int", "DEX/INT"), ("int", "INT")]
ATTR_LABEL = dict(ATTRS)
# check speed: delay before the first read, delay between keys, clipboard polling step,
# retry interval, maximum wait for the item to change (seconds)
SPEEDS = {
    "fast": {"first": 0.05, "gap": 0.012, "poll": 0.012, "retry": 0.03, "max": 2.0},
    "safe": {"first": 0.25, "gap": 0.03, "poll": 0.05, "retry": 0.1, "max": 3.0},
}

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
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def tier_str(best):
    return "T1" if best == 1 else f"T1-T{best}"


class App(MapMode):
    def __init__(self, root):
        self.root = root
        root.title("PoE Craft Helper")
        root.geometry("1260x900")
        root.minsize(1120, 760)
        root.configure(fg_color=BG)
        root.attributes("-topmost", True)

        self.db = load_db()
        self.names = dict(self.db["influences"]) if self.db else {}
        st = load_settings()

        # state
        self.lang = st.get("lang") if st.get("lang") in LANGS else "EN"
        self.active = self.locked = self.busy = self.swallowed = False
        self.rolls = 0
        self.rules = None        # rules of the currently selected mod/tier
        self.targets = []        # targets: [{"key","label","best","rules","type"}]
        self.target_rules = []   # target rules used for checking (read by the worker thread)
        self.all_groups = {}
        self.rows = []           # list rows: ("hdr", section) or ("mod", group key)
        self.cur_key = None
        self.collapsed = set()
        self.base_list = []
        self.cat_buttons = {}
        self.inf_boxes = []
        self.inf_order = [i for i in st.get("influences", []) if i in self.names][:2]
        self._after = None
        self.status_state = ("key", "st_off", {}, DIM)
        self.speed_key = st["speed"] if st.get("speed") in SPEEDS else "fast"
        self.logic_key = st["logic"] if st.get("logic") in ("any", "all") else "any"
        self.cfg = {"mode": MODE_ANY, "text": "", "sound": True, "currency": "", "speed": self.speed_key,
                    "logic": self.logic_key}
        self.spam_kind = None    # None - selection screen, "normal" - item mods, "map" - maps
        self.last_pos = None     # where the last click was: a different spot = possibly a different item
        self.last_text = ""
        self.res_cache = {}   # cache of tier tables per base (for re-resolving targets)

        # variables
        cats = [c[0] for c in self.db["categories"]] if self.db else []
        self.v_cat = tk.StringVar(value=st.get("cat") if st.get("cat") in cats else
                                  ("Two-Handed Weapons" if cats else ""))
        self.v_cls = tk.StringVar(value=st.get("cls", ""))
        self.v_base = tk.StringVar()
        self.v_attr = tk.StringVar(value=st.get("attr", "all"))
        self.v_ench = tk.StringVar(value=st.get("ench", ""))
        self.ench_tags = {}        # enchant type name -> tag (cluster jewels only)
        self.class_bases = []     # all bases of the selected item type
        self.attr_buttons = {}
        self.v_base_name = st.get("base")
        self.v_ilvl = tk.IntVar(value=st.get("ilvl", 83))
        self.v_search = tk.StringVar()
        self.v_tab = tk.StringVar(value="Prefixes")
        self.v_mode = tk.StringVar(value=st["mode"] if st.get("mode") in (MODE_ANY, MODE_ONLY) else MODE_ANY)
        self.v_cur = tk.StringVar(value=st.get("currency", ORBS[0]))
        self.v_sound = tk.BooleanVar(value=st.get("sound", True))
        self.v_poe_only = tk.BooleanVar(value=st.get("poe_only", True))
        self.v_text = tk.StringVar()
        self.v_inf = {i: tk.BooleanVar(value=i in self.inf_order) for i in self.names}
        # subscriptions are set once (widgets are recreated when the window is rebuilt, variables are not)
        self.v_search.trace_add("write", lambda *a: self.refresh_mods(keep_sel=True))
        self.v_text.trace_add("write", lambda *a: self.update_target())

        self.init_maps(st)
        self.build_all()
        log(f"=== start, language {self.lang}, database: {'OK' if self.db else 'MISSING'}; "
            f"{len(self.db['mods']) if self.db else 0} mods ===")
        self.sync_cfg()
        self.hk = [keyboard.add_hotkey("F6", lambda: root.after(0, self.toggle)),
                   keyboard.add_hotkey("F9", lambda: root.after(0, self.unlock))]
        self.listener = mouse.Listener(on_click=self.on_click, win32_event_filter=self.mouse_filter)
        self.listener.start()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def t(self, key, **kw):
        return tr(self.lang, key, **kw)

    # ------------------------------------------------------------ interface
    def build_all(self):
        """Builds the window from scratch (at start and on language change). State is kept in variables."""
        for w in self.root.winfo_children():
            w.destroy()
        self.cat_buttons, self.inf_boxes, self.attr_buttons = {}, [], {}
        self.root.grid_columnconfigure(0, weight=0, minsize=340)
        self.root.grid_columnconfigure(1, weight=1, uniform="c")
        self.root.grid_columnconfigure(2, weight=1, uniform="c")
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.build_top()
        if self.spam_kind is None:
            self.build_chooser()
            return
        if self.spam_kind == "map":
            self.build_maps()
            self.build_bottom()
            self.update_target()
            self.render_status()
            if self.active:
                self.style_start_button()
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
        if self.active:
            self.style_start_button()

    def build_top(self):
        bar = ctk.CTkFrame(self.root, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(10, 0))
        bar.grid_columnconfigure(0, weight=1)
        title = "PoE Craft Helper"
        if self.spam_kind:
            title += "  ·  " + self.t("ch_" + self.spam_kind)
        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        if self.spam_kind:
            ctk.CTkButton(left, text=self.t("back"), width=90, height=28, fg_color=CARD2,
                          hover_color=HDR, command=lambda: self.choose(None)).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(left, text=title, font=(FONT, 18, "bold"), text_color=TXT).pack(side="left")
        if self.spam_kind:
            ctk.CTkButton(bar, text=self.t("reset_all"), width=120, height=28, fg_color="#7f1d1d",
                          hover_color="#991b1b", font=(FONT, 12, "bold"),
                          command=self.reset_all).grid(row=0, column=1, sticky="e", padx=(0, 12))
        self.seg_lang = ctk.CTkSegmentedButton(bar, values=LANGS, command=self.on_lang, width=170,
                                               selected_color=ACCENT, unselected_color=CARD2,
                                               font=(FONT, 12, "bold"))
        self.seg_lang.set(self.lang)
        self.seg_lang.grid(row=0, column=2, sticky="e")

    def build_chooser(self):
        box = ctk.CTkFrame(self.root, fg_color="transparent")
        box.grid(row=1, column=0, columnspan=3)
        ctk.CTkLabel(box, text=self.t("ch_title"), font=(FONT, 24, "bold"), text_color=TXT).grid(
            row=0, column=0, columnspan=2, pady=(0, 28))
        for col, kind in enumerate(("normal", "map")):
            c = ctk.CTkFrame(box, fg_color=CARD, corner_radius=16)
            c.grid(row=1, column=col, padx=14, sticky="nsew")
            ctk.CTkButton(c, text=self.t("ch_" + kind), width=360, height=90, font=(FONT, 20, "bold"),
                          fg_color=ACCENT if kind == "normal" else "#15803d",
                          hover_color="#2563eb" if kind == "normal" else "#166534",
                          command=lambda k=kind: self.choose(k)).pack(padx=18, pady=(18, 10))
            ctk.CTkLabel(c, text=self.t(f"ch_{kind}_desc"), text_color=DIM, wraplength=340,
                         justify="center", height=48).pack(padx=18, pady=(0, 18))

    def choose(self, kind):
        """Switches between the selection screen and the modes; watching stops."""
        if self.active:
            self.toggle()
        self.locked = False
        self.spam_kind = kind
        log(f"mode: {kind or 'selection screen'}")
        self.status_state = ("key", "st_off", {}, DIM)
        self.build_all()

    def on_lang(self, lang):
        if lang == self.lang:
            return
        self.lang = lang
        log(f"interface language: {lang}")
        self.build_all()

    def build_left(self):
        c = ctk.CTkScrollableFrame(self.root, fg_color=CARD, corner_radius=12,
                                   label_text=self.t("panel_item"), label_font=(FONT, 13, "bold"),
                                   label_text_color=DIM, label_fg_color=CARD)
        c.grid(row=1, column=0, sticky="nsew", padx=(14, 7), pady=(8, 7))
        pad = {"padx": 6, "pady": (2, 8)}

        ctk.CTkLabel(c, text=self.t("category"), text_color=TXT).pack(anchor="w", padx=6)
        grid = ctk.CTkFrame(c, fg_color="transparent")
        grid.pack(fill="x", padx=2, pady=(2, 8))
        for n, cat in enumerate([x[0] for x in self.db["categories"]] if self.db else []):
            b = ctk.CTkButton(grid, text=CAT_SHORT.get(cat, cat), height=28, width=92,
                              font=(FONT, 11), fg_color=CARD2, hover_color=HDR,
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
            b = ctk.CTkButton(ag, text=label, height=26, width=70, font=(FONT, 11),
                              fg_color=CARD2, hover_color=HDR, command=lambda k=key: self.on_attr(k))
            b.grid(row=n // 4, column=n % 4, padx=2, pady=2, sticky="ew")
            self.attr_buttons[key] = b
        for col in range(4):
            ag.grid_columnconfigure(col, weight=1)

        ctk.CTkLabel(c, text=self.t("base"), text_color=TXT).pack(anchor="w", padx=6)
        self.cb_base = ctk.CTkComboBox(c, values=[""], variable=self.v_base, state="readonly",
                                       command=self.on_base)
        self.cb_base.pack(fill="x", **pad)

        # enchant type: shown only for cluster jewels (see update_enchants)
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
        self.lb_ilvl = ctk.CTkLabel(row, text=str(self.v_ilvl.get()), text_color=ACCENT,
                                    font=(FONT, 14, "bold"))
        self.lb_ilvl.pack(side="right")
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
        orbs = ORBS + [self.t("cur_other")]
        if self.v_cur.get() not in orbs:
            self.v_cur.set(orbs[0])
        ctk.CTkComboBox(c, values=orbs, variable=self.v_cur, state="readonly").pack(fill="x", **pad)
        ctk.CTkSwitch(c, text=self.t("sound"), variable=self.v_sound).pack(
            anchor="w", padx=6, pady=(2, 8))
        ctk.CTkSwitch(c, text=self.t("poe_only"), variable=self.v_poe_only).pack(
            anchor="w", padx=6, pady=(0, 8))
        ctk.CTkLabel(c, text=self.t("speed"), text_color=TXT).pack(anchor="w", padx=6)
        self.seg_speed = ctk.CTkSegmentedButton(
            c, values=[self.t("fast"), self.t("safe")], command=self.on_speed,
            selected_color=ACCENT, unselected_color=CARD2)
        self.seg_speed.set(self.t(self.speed_key))
        self.seg_speed.pack(fill="x", padx=6, pady=(2, 4))
        ctk.CTkLabel(c, text=self.t("speed_hint"), text_color=DIM, wraplength=290,
                     justify="left").pack(anchor="w", padx=6, pady=(0, 10))

    def on_speed(self, shown):
        self.speed_key = "fast" if shown == self.t("fast") else "safe"

    def build_mods(self):
        c = card(self.root, self.t("panel_mod"))
        c.grid(row=1, column=1, sticky="nsew", padx=7, pady=(8, 7))
        self.seg = ctk.CTkSegmentedButton(c, values=list(TABS), variable=self.v_tab,
                                          command=lambda _v: self.refresh_mods(keep_sel=False),
                                          selected_color=ACCENT, unselected_color=CARD2,
                                          font=(FONT, 12, "bold"))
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
        # the button and label are pinned to the bottom of the card (packed first); the list takes the rest
        ctk.CTkButton(c, text=self.t("add_target"), height=32, fg_color="#15803d",
                      hover_color="#166534", font=(FONT, 12, "bold"),
                      command=self.add_target).pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        self.lb_sum = ctk.CTkLabel(c, text="", text_color=OK, wraplength=340, justify="left",
                                   font=(FONT, 12, "bold"))
        self.lb_sum.pack(side="bottom", anchor="w", padx=14, pady=(0, 6))
        fr, self.lb_tiers = make_list(c)
        fr.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 6))
        self.lb_tiers.bind("<<ListboxSelect>>", self.on_tier)

        c2 = card(box, self.t("panel_targets"))
        c2.grid(row=1, column=0, sticky="nsew")
        self.seg_logic = ctk.CTkSegmentedButton(
            c2, values=[self.t("logic_any"), self.t("logic_all")], command=self.on_logic,
            selected_color=ACCENT, unselected_color=CARD2)
        self.seg_logic.set(self.t("logic_" + self.logic_key))
        self.seg_logic.pack(fill="x", padx=14, pady=(0, 6))
        row = ctk.CTkFrame(c2, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        row.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(row, text=self.t("remove_target"), height=28, fg_color=CARD2, hover_color=HDR,
                      command=self.remove_target).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(row, text=self.t("clear_targets"), height=28, fg_color=CARD2, hover_color=HDR,
                      command=self.clear_targets).grid(row=0, column=1, sticky="ew", padx=(4, 0))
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
        b.grid_columnconfigure(1, weight=1)
        self.btn = ctk.CTkButton(b, text=self.t("start_btn"), height=48, width=230,
                                 font=(FONT, 14, "bold"), command=self.toggle)
        self.btn.grid(row=0, column=0, rowspan=3, padx=14, pady=14)
        self.status = ctk.CTkLabel(b, text="", font=(FONT, 16, "bold"), text_color=DIM,
                                   anchor="w", justify="left", wraplength=770)
        self.status.grid(row=0, column=1, sticky="ew", padx=6, pady=(12, 0))
        self.lb_target = ctk.CTkLabel(b, text="", anchor="w", justify="left", wraplength=770,
                                      font=(FONT, 12, "bold"))
        self.lb_target.grid(row=1, column=1, sticky="ew", padx=6)
        hint = "map_hint_bottom" if self.spam_kind == "map" else "hint_bottom"
        ctk.CTkLabel(b, text=self.t(hint), text_color=DIM, anchor="w", wraplength=770,
                     justify="left").grid(
            row=2, column=1, sticky="ew", padx=6, pady=(0, 12))
        ctk.CTkButton(b, text=self.t("open_log"), width=110, height=28, fg_color=CARD2,
                      hover_color=HDR,
                      command=lambda: os.startfile(LOG_PATH) if os.path.exists(LOG_PATH) else None
                      ).grid(row=0, column=2, padx=14, pady=(12, 0), sticky="ne")

    # ------------------------------------------------------------ choosing from the database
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
            b.configure(fg_color=ACCENT if name == cat else CARD2)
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
        """For cluster jewels the mod pool depends on the enchant type (Attack Damage, Life, ...)."""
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
        """Keeps only the bases of the selected attribute type (STR, STR/DEX, ...) in the list."""
        cls = self.v_cls.get()
        avail = {b.get("attr") for b in self.class_bases} - {None}
        if self.v_attr.get() != "all" and self.v_attr.get() not in avail:
            self.v_attr.set("all")
        cur = self.v_attr.get()
        for key, btn in self.attr_buttons.items():
            usable = key == "all" or key in avail
            btn.configure(state="normal" if usable else "disabled",
                          fg_color=ACCENT if key == cur else CARD2,
                          text_color=TXT if usable else "#4a5163")
        self.base_list = [b for b in self.class_bases if cur == "all" or b.get("attr") == cur]
        labels = [self.base_label(b) for b in self.base_list]
        self.cb_base.configure(values=labels or [""])
        self.v_base.set(next((self.base_label(b) for b in self.base_list if b["name"] == base_name),
                             labels[0] if labels else ""))
        self.update_enchants()
        has_inf = cls in self.db["inf_prefix"]  # jewels and flasks have no influences
        for cb in self.inf_boxes:
            cb.configure(state="normal" if has_inf else "disabled")
        self.lb_inf.configure(text_color=TXT if has_inf else DIM)
        self.refresh_mods(keep_sel=False)

    def on_ilvl(self, value):
        self.v_ilvl.set(int(value))
        self.lb_ilvl.configure(text=str(int(value)))
        if self._after:
            self.root.after_cancel(self._after)
        self._after = self.root.after(150, self.refresh_mods)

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
        if kind == "hdr":  # clicking a section header collapses/expands it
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
        if mods[n]["lvl"] > ilvl:  # this tier cannot roll at this ilvl - pick the best available one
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
        log(f"SELECTED: {self.v_cls.get()} / {(self.cur_base() or {}).get('name')} ilvl {ilvl} "
            f"influences {self.inf_order} | mod: {group_label(self.all_groups[self.cur_key])} | "
            f"up to T{n + 1}")
        extra = self.t("implicit_note") if self.cur_key[1] in IMPLICIT_TYPES else ""
        self.lb_sum.configure(text=self.t("stop_at", t=tier_str(n + 1)) + extra)

    # ------------------------------------------------------------ targets
    def add_target(self):
        """Adds the selected mod and tier to the target list (the same mod updates its tier)."""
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
        log(f"TARGET added: {item['label']} | {tier_str(item['best'])} | total targets: {len(self.targets)}")
        self.targets_changed()

    def remove_target(self):
        sel = self.lb_targets.curselection()
        if sel:
            self.remove_target_at(sel[0])

    def remove_target_at(self, i):
        if 0 <= i < len(self.targets):
            removed = self.targets.pop(i)
            log(f"TARGET removed: {removed['label']}")
            self.targets_changed()

    def reset_all(self):
        """Resets targets, the selected mod, the search and custom text; stops watching."""
        confirm = "map_reset_confirm" if self.spam_kind == "map" else "reset_confirm"
        if not messagebox.askyesno("PoE Craft Helper", self.t(confirm)):
            return
        log("RESET ALL")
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
        log("TARGETS cleared")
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
        """Bottom line: what exactly is being watched right now (to avoid a wrong selection)."""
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

    # ------------------------------------------------------------ work
    def sync_cfg(self):
        self.cfg = {"mode": self.v_mode.get(), "text": self.v_text.get(),
                    "kind": self.spam_kind, "sound": self.v_sound.get(), "currency": self.v_cur.get(),
                    "banned": frozenset(self.map_banned), "custom": tuple(self.map_custom),
                    "mins": self.map_mins(),
                    "speed": self.speed_key, "logic": self.logic_key,
                    "poe_only": self.v_poe_only.get()}
        self.root.after(200, self.sync_cfg)

    # the status is stored as a translation key so it can be rebuilt in another language
    def set_status_key(self, key, color, **fmt):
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
        self.btn.configure(text=self.t("stop_btn" if self.active else "start_btn"),
                           fg_color="#b91c1c" if self.active else ACCENT,
                           hover_color="#991b1b" if self.active else "#2563eb")

    def toggle(self):
        if self.spam_kind is None:
            return
        if not self.active and self.spam_kind == "map":
            if not self.map_has_filter():
                self.set_status_key("map_need_filter", ERR)
                log("START refused: map filter is empty")
                return
        elif not self.active:
            if not self.targets and self.rules:  # no target added - use the selected mod
                self.add_target()
            if not self.targets and not self.v_text.get().strip():
                self.set_status_key("need_target", ERR)
                log("START refused: no mod selected")
                return
        self.active = not self.active
        log(f"{'Watching STARTED' if self.active else 'Watching STOPPED'} | logic: {self.logic_key} | "
            f"target: {self.lb_target.cget('text')}")
        self.locked = False
        self.rolls = 0
        self.last_text = ""
        self.style_start_button()
        self.set_status_key("st_on" if self.active else "st_off", TXT if self.active else DIM)
        self.last_pos = None
        if self.active:  # the reference is taken AFTER the state is reset
            threading.Thread(target=self.take_baseline, daemon=True).start()

    def unlock(self):
        self.locked = False
        if self.active:
            self.set_status_key("st_unlocked", TXT)

    def mouse_filter(self, msg, data):
        """Blocks the left mouse button while a check runs or after the mod has rolled. Never clicks for you."""
        if msg == 0x201:  # WM_LBUTTONDOWN
            # clicks outside the game window (including on this program) are left alone
            ours = self.active and self.cfg.get("poe_only", True) and not poe_is_foreground()
            self.swallowed = self.active and not ours and (self.locked or self.busy)
            if self.swallowed:
                log(f"click blocked ({'mod rolled, waiting for F9' if self.locked else 'check in progress'})")
                self.listener.suppress_event()
        elif msg == 0x202 and self.swallowed:  # the matching WM_LBUTTONUP
            self.swallowed = False
            self.listener.suppress_event()

    def on_click(self, x, y, button, pressed):
        if (self.active and not pressed and button == mouse.Button.left and not self.busy
                and (not self.cfg.get("poe_only", True) or poe_is_foreground())):
            self.busy = True
            # the cursor moved to another spot (possibly another item): the reference from the last roll
            # is no longer valid, so wait longer for the server's reply
            moved = self.last_pos is None or abs(x - self.last_pos[0]) + abs(y - self.last_pos[1]) > 25
            if moved and self.last_pos is not None:
                self.last_text = ""
            self.last_pos = (x, y)
            threading.Thread(target=self.read_and_check, daemon=True).start()

    @staticmethod
    def grab(gap, poll):
        """Copies the item and waits for its text in the clipboard. Empty string on failure."""
        pyperclip.copy("")
        copy_item(gap)
        for _ in range(int(0.25 / poll)):
            time.sleep(poll)
            t = pyperclip.paste()
            if t:
                return t
        return ""

    def take_baseline(self):
        """Reference: the item text before the first click (to tell the server's reply from the old state)."""
        self.busy = True
        try:
            p = SPEEDS[self.cfg["speed"]]
            t = self.grab(p["gap"], p["poll"])
            if t:
                self.last_text = t
            log(f"item reference: {'captured' if t else 'NOT captured (cursor not over an item?)'}")
        finally:
            self.busy = False

    def read_and_check(self):
        t0 = time.time()
        try:
            cfg = self.cfg
            p = SPEEDS[cfg["speed"]]
            # Main rule: the result of a click is a CHANGED item. While it is the same as
            # after the previous roll, the server has not replied yet and it is too early to read (otherwise
            # the check lags one roll behind and the wanted mod gets rolled over).
            first_roll = not self.last_text  # no reference yet: wait longer the first time
            time.sleep(max(p["first"], 0.7) if first_roll else p["first"])
            deadline, tries, notified = t0 + p["max"], 0, False
            while True:
                text = self.grab(p["gap"], p["poll"])
                tries += 1
                if (text and text != self.last_text) or time.time() > deadline:
                    break
                if not notified and time.time() - t0 > 0.6:
                    notified = True
                    self.root.after(0, self.set_status_key, "wait_server", WARN)
                time.sleep(p["retry"])
            changed = bool(text) and text != self.last_text
            log(f"read: attempts {tries}, item changed: {changed}"
                + ("" if changed else " (the click did not register or the roll gave the same result)"))
            if not text:
                log(f"ERROR: item not copied within {int((time.time() - t0) * 1000)} ms")
                self.root.after(0, self.set_status_key, "not_copied", WARN)
                return
            self.last_text = text
            self.rolls += 1
            ms = int((time.time() - t0) * 1000)
            trace = []
            if cfg["kind"] == "map":
                self.finish_map_roll(cfg, text, ms, trace)
                return
            ctx = parse_item_context(self.db, text) if self.db else None
            rules_list = [resolve_target(self.db, t, ctx, self.res_cache) for t in list(self.targets)]
            trace.append("  item: " + (f"{ctx['cls']} / {ctx['base']['name']} ilvl {ctx['ilvl']} "
                                          f"influences {ctx['infl']}" if ctx else "base not detected, "
                                          "using the saved rules"))
            ok, code, data = check(text, cfg["text"], cfg["mode"], rules_list, trace, cfg["logic"])
            msg = self.t("res_" + code, **data) + f" [{ms} ms]"
            log(f"ROLL #{self.rolls} ({ms} ms) mode «{cfg['mode']}» logic «{cfg['logic']}» -> "
                f"{ok}: {code} {data}\n--- item text ---\n{text.strip()}\n--- parsing ---\n"
                + "\n".join(trace))
            if ok:
                self.locked = True
                if cfg["sound"]:
                    winsound.MessageBeep(winsound.MB_OK)
                self.root.after(0, self.set_status_raw,
                                self.t("stop_found", msg=msg, n=self.rolls), OK)
            elif ok is None:
                self.root.after(0, self.set_status_raw, msg, WARN)
            else:
                self.root.after(0, self.set_status_raw,
                                self.t("keep_rolling", n=self.rolls, msg=msg, cur=cfg["currency"]), TXT)
        finally:
            self.busy = False

    def finish_map_roll(self, cfg, text, ms, trace):
        ok, code, data = check_map(text, cfg["banned"], cfg["custom"], cfg["mins"], self.map_known, trace)
        props = data.get("props", "")
        msg = self.t("res_" + code, **data) + (f"  [{props}]" if props else "") + f" [{ms} ms]"
        log(f"MAP #{self.rolls} ({ms} ms) -> {ok}: {code} {data} | minimums {cfg['mins']} | "
            f"banned {len(cfg['banned'])} + {list(cfg['custom'])}\n--- item text ---\n"
            f"{text.strip()}\n--- parsing ---\n" + "\n".join(trace))
        if ok:
            self.locked = True
            if cfg["sound"]:
                winsound.MessageBeep(winsound.MB_OK)
            self.root.after(0, self.set_status_raw, self.t("stop_found", msg=msg, n=self.rolls), OK)
        else:
            text_out = msg if ok is None else self.t("keep_rolling", n=self.rolls, msg=msg,
                                                     cur=cfg["currency"])
            self.root.after(0, self.set_status_raw, text_out, WARN if ok is None else TXT)

    def close(self):
        save_settings({"cat": self.v_cat.get(), "cls": self.v_cls.get(),
                       "base": (self.cur_base() or {}).get("name") or self.v_base_name,
                       "map": self.map_settings(),
                       "ilvl": self.v_ilvl.get(), "influences": self.inf_order,
                       "mode": self.v_mode.get(), "currency": self.v_cur.get(),
                       "sound": self.v_sound.get(), "speed": self.speed_key,
                       "logic": self.logic_key, "lang": self.lang, "attr": self.v_attr.get(),
                       "poe_only": self.v_poe_only.get(),
                       "ench": self.v_ench.get()})
        try:
            self.listener.stop()
            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    r = ctk.CTk()
    App(r)
    r.mainloop()
