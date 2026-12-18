"""Map crafting screen (mixed into App from poe_craft_helper)."""
import tkinter as tk

import customtkinter as ctk

from poe_core import log
from poe_maps import PROPS, vocabulary
from poe_ui import (ACCENT, CARD, CARD2, DIM, ERR, FONT, HDR, OK, TXT, ORBS, card, make_list)

MAP_GROUPS = {"T1-16": "normal", "T16.5 / T17": "uber"}
BAN_BG = "#4c1d1d"


class MapMode:
    def init_maps(self, settings):
        self.map_vocab = vocabulary(self.db) if self.db else []
        self.map_labels = {e["key"]: e["label"] for e in self.map_vocab}
        self.map_known = set(self.map_labels)
        saved = settings.get("map", {})
        self.map_banned = [k for k in saved.get("banned", []) if k in self.map_known]
        self.map_custom = list(saved.get("custom", []))
        self.map_rows = []
        self.map_ban_rows = []
        group = saved.get("group")
        self.v_map_group = tk.StringVar(value=group if group in MAP_GROUPS else "T1-16")
        self.v_map_search = tk.StringVar()
        self.v_map_custom = tk.StringVar()
        self.v_mins = {k: tk.StringVar(value=str(saved.get("mins", {}).get(k, ""))) for k, _ in PROPS}
        self.v_map_search.trace_add("write", lambda *a: self.fill_map_list())
        for v in self.v_mins.values():
            v.trace_add("write", lambda *a: self.update_target())

    def map_mins(self):
        out = {}
        for k, v in self.v_mins.items():
            s = v.get().strip().rstrip("%")
            if s.isdigit() and int(s) > 0:
                out[k] = int(s)
        return out

    def map_has_filter(self):
        return bool(self.map_banned or self.map_custom or self.map_mins())

    def map_settings(self):
        return {"banned": self.map_banned, "custom": self.map_custom, "mins": self.map_mins(),
                "group": self.v_map_group.get()}

    # ------------------------------------------------------------ interface
    def build_maps(self):
        left = ctk.CTkScrollableFrame(self.root, fg_color=CARD, corner_radius=12,
                                      label_text=self.t("map_panel"), label_font=(FONT, 13, "bold"),
                                      label_text_color=DIM, label_fg_color=CARD)
        left.grid(row=1, column=0, sticky="nsew", padx=(14, 7), pady=(8, 7))
        ctk.CTkLabel(left, text=self.t("map_mins"), text_color=TXT, wraplength=290,
                     justify="left").pack(anchor="w", padx=6)
        grid = ctk.CTkFrame(left, fg_color="transparent")
        grid.pack(fill="x", padx=6, pady=(4, 10))
        grid.grid_columnconfigure(0, weight=1)
        for n, (key, name) in enumerate(PROPS):
            ctk.CTkLabel(grid, text=name, text_color=TXT).grid(row=n, column=0, sticky="w", pady=3)
            ctk.CTkEntry(grid, textvariable=self.v_mins[key], width=70, justify="center").grid(
                row=n, column=1, pady=3)
            ctk.CTkLabel(grid, text="%", text_color=DIM).grid(row=n, column=2, padx=(4, 0))
        ctk.CTkFrame(left, height=1, fg_color=CARD2).pack(fill="x", padx=6, pady=6)
        self.build_common_options(left)

        mid = card(self.root, self.t("map_mods"))
        mid.grid(row=1, column=1, sticky="nsew", padx=7, pady=(8, 7))
        ctk.CTkSegmentedButton(mid, values=list(MAP_GROUPS), variable=self.v_map_group,
                               command=lambda _v: self.fill_map_list(), selected_color=ACCENT,
                               unselected_color=CARD2, font=(FONT, 12, "bold")).pack(
            fill="x", padx=14, pady=(0, 8))
        ctk.CTkEntry(mid, textvariable=self.v_map_search, placeholder_text=self.t("search_ph")).pack(
            fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(mid, text=self.t("map_click_hint"), text_color=DIM, wraplength=340,
                     justify="left").pack(side="bottom", anchor="w", padx=14, pady=(0, 12))
        fr, self.lb_map = make_list(mid)
        fr.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 6))
        self.lb_map.bind("<<ListboxSelect>>", self.on_map_pick)

        right = card(self.root, self.t("map_banned_panel"))
        right.grid(row=1, column=2, sticky="nsew", padx=(7, 14), pady=(8, 7))
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        row.grid_columnconfigure(0, weight=1)
        entry = ctk.CTkEntry(row, textvariable=self.v_map_custom,
                             placeholder_text=self.t("map_custom_ph"))
        entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        entry.bind("<Return>", lambda e: self.add_custom_ban())
        ctk.CTkButton(row, text=self.t("map_add"), width=90, command=self.add_custom_ban).grid(
            row=0, column=1)
        ctk.CTkButton(row, text=self.t("clear_targets"), height=28, fg_color=CARD2, hover_color=HDR,
                      command=self.clear_bans).grid(row=1, column=0, columnspan=2, sticky="ew",
                                                    pady=(8, 0))
        ctk.CTkLabel(right, text=self.t("map_custom_lbl"), text_color=DIM, wraplength=340,
                     justify="left").pack(side="bottom", anchor="w", padx=14, pady=(0, 4))
        fr2, self.lb_bans = make_list(right)
        fr2.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 6))
        self.lb_bans.bind_action(self.remove_ban_at)
        self.fill_map_list()
        self.fill_ban_list()

    def fill_map_list(self):
        if self.spam_kind != "map":
            return
        group = MAP_GROUPS.get(self.v_map_group.get(), "normal")
        q = self.v_map_search.get().lower().strip()
        top = self.lb_map.yview()[0]
        self.lb_map.delete(0, "end")
        self.map_rows = []
        shown = [e for e in self.map_vocab if not e["bonus"] and (not q or q in e["label"].lower())]
        if group == "uber":  # uber mod pool, boosted normal effects and other uber mods from the data
            sections = [(self.t("map_uber_pool"), [e for e in shown if e["t17"]]),
                        (self.t("map_uber_strong"), [e for e in shown if e["t165"] and not e["t17"]]),
                        (self.t("map_uber_other"),
                         [e for e in shown if e["uberx"] and not e["t17"] and not e["t165"]])]
        else:
            sections = [(None, [e for e in shown if e[group]])]
        entries = []
        for title, lst in sections:
            if title and lst:
                entries.append(title)
            entries += lst
        for e in entries:
            if isinstance(e, str):  # section header, not clickable
                self.map_rows.append(None)
                self.lb_map.insert("end", e)
                self.lb_map.itemconfig("end", bg=HDR, fg=ACCENT, selectbackground=HDR,
                                       selectforeground=ACCENT, indent=(8, 8))
                continue
            banned = e["key"] in self.map_banned
            self.map_rows.append(e["key"])
            self.lb_map.insert("end", ("✕  " if banned else "     ") + e["label"])
            bg = BAN_BG if banned else CARD2
            self.lb_map.itemconfig("end", bg=bg, selectbackground=bg, selectforeground=TXT,
                                   indent=(6, 24))
        self.lb_map.yview_moveto(top)

    def on_map_pick(self, _e=None):
        """Click on a mod: add it to the banned list or remove it."""
        sel = self.lb_map.curselection()
        if not sel or sel[0] >= len(self.map_rows) or self.map_rows[sel[0]] is None:
            return
        key = self.map_rows[sel[0]]
        if key in self.map_banned:
            self.map_banned = [k for k in self.map_banned if k != key]
        else:
            self.map_banned = self.map_banned + [key]
        log(f"MAPS: {'banned' if key in self.map_banned else 'allowed'} {self.map_labels[key]}")
        self.bans_changed()

    def fill_ban_list(self):
        self.lb_bans.delete(0, "end")
        self.map_ban_rows = [("mod", k) for k in self.map_banned] + [("text", s) for s in self.map_custom]
        if not self.map_ban_rows:
            self.lb_bans.insert("end", self.t("map_empty"))
            self.lb_bans.itemconfig("end", fg=DIM, selectbackground=CARD2, selectforeground=DIM)
            return
        for kind, val in self.map_ban_rows:
            text = self.map_labels[val] if kind == "mod" else f"«{val}»"
            self.lb_bans.insert("end", text, action="✕")
            self.lb_bans.itemconfig("end", indent=(10, 24))

    def remove_ban_at(self, i):
        if 0 <= i < len(self.map_ban_rows):
            kind, val = self.map_ban_rows[i]
            if kind == "mod":
                self.map_banned = [k for k in self.map_banned if k != val]
            else:
                self.map_custom = [s for s in self.map_custom if s != val]
            self.bans_changed()

    def add_custom_ban(self):
        text = self.v_map_custom.get().strip()
        if text and text not in self.map_custom:
            self.map_custom = self.map_custom + [text]
            self.v_map_custom.set("")
            self.bans_changed()

    def clear_bans(self):
        self.map_banned, self.map_custom = [], []
        self.bans_changed()

    def bans_changed(self):
        self.fill_map_list()
        self.fill_ban_list()
        self.update_target()

    def update_map_target(self):
        if not self.map_has_filter():
            self.lb_target.configure(text=self.t("map_need_filter"), text_color=ERR)
            return
        parts = [self.t("map_banned_n", n=len(self.map_banned) + len(self.map_custom))]
        mins = self.map_mins()
        parts += [f"{name} ≥ {mins[k]}%" for k, name in PROPS if k in mins]
        self.lb_target.configure(text="  ·  ".join(parts), text_color=OK)


__all__ = ["MapMode", "ORBS"]
