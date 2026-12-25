"""Оформление (тема, шрифты) и общие виджеты интерфейса."""
import tkinter as tk

import customtkinter as ctk

from poe_theme import (
    ACCENT,
    ACCENT_HOVER,
    BG,
    BORDER,
    CARD,
    CARD2,
    DIM,
    ERR,
    HDR,
    HOVER,
    ON_ACCENT,
    SEL_BG,
    SEL_HOVER,
    TXT,
    TXT_OFF,
)

# способы спама (только те, где вы кликаете и предмет перероллится)
ITEM_CRAFTS = ["Orb of Alteration (+ Augmentation)", "Chaos Orb", "Alchemy + Scouring", "Essence",
               "Fossil (Resonator)", "Eldritch Chaos Orb", "Eldritch Ember / Ichor"]
MAP_CRAFTS = ["Chaos Orb", "Alchemy + Scouring"]

# шрифты письменностей, которых нет в Segoe UI
FONTS = {"th": "Leelawadee UI", "ja": "Yu Gothic UI", "ko": "Malgun Gothic",
         "zh_CN": "Microsoft YaHei UI"}
FONT_BASE = "Segoe UI"
FONT_WIDGET = "Roboto"  # шрифт виджетов customtkinter по умолчанию

# цвета стандартных виджетов customtkinter (вместо встроенной синей темы)
THEME = {
    "CTk": {"fg_color": BG},
    "CTkToplevel": {"fg_color": BG},
    "CTkFrame": {"fg_color": CARD, "top_fg_color": CARD2, "border_color": BORDER},
    "CTkButton": {"fg_color": ACCENT, "hover_color": ACCENT_HOVER, "border_color": BORDER,
                  "text_color": ON_ACCENT, "text_color_disabled": TXT_OFF},
    "CTkLabel": {"border_color": BORDER, "text_color": TXT},
    "CTkEntry": {"fg_color": CARD2, "border_color": BORDER, "text_color": TXT,
                 "placeholder_text_color": DIM},
    "CTkCheckBox": {"fg_color": ACCENT, "border_color": DIM, "hover_color": ACCENT_HOVER,
                    "checkmark_color": ON_ACCENT, "text_color": TXT, "text_color_disabled": TXT_OFF},
    "CTkSwitch": {"fg_color": BORDER, "progress_color": SEL_BG, "button_color": TXT,
                  "button_hover_color": ACCENT_HOVER, "text_color": TXT,
                  "text_color_disabled": TXT_OFF},
    "CTkRadioButton": {"fg_color": ACCENT, "border_color": DIM, "hover_color": ACCENT_HOVER,
                       "text_color": TXT, "text_color_disabled": TXT_OFF},
    "CTkProgressBar": {"fg_color": BORDER, "progress_color": ACCENT, "border_color": BORDER},
    "CTkSlider": {"fg_color": BORDER, "progress_color": SEL_BG, "button_color": ACCENT,
                  "button_hover_color": ACCENT_HOVER},
    "CTkOptionMenu": {"fg_color": CARD2, "button_color": HDR, "button_hover_color": BORDER,
                      "text_color": TXT, "text_color_disabled": TXT_OFF},
    "CTkComboBox": {"fg_color": CARD2, "border_color": BORDER, "button_color": BORDER,
                    "button_hover_color": SEL_HOVER, "text_color": TXT,
                    "text_color_disabled": TXT_OFF},
    "CTkScrollbar": {"button_color": BORDER, "button_hover_color": DIM},
    "CTkSegmentedButton": {"fg_color": CARD2, "selected_color": SEL_BG,
                           "selected_hover_color": SEL_HOVER, "unselected_color": CARD2,
                           "unselected_hover_color": HOVER, "text_color": TXT,
                           "text_color_disabled": TXT_OFF},
    "CTkTextbox": {"fg_color": CARD2, "border_color": BORDER, "text_color": TXT,
                   "scrollbar_button_color": BORDER, "scrollbar_button_hover_color": DIM},
    "CTkScrollableFrame": {"label_fg_color": CARD},
    "DropdownMenu": {"fg_color": CARD2, "hover_color": HDR, "text_color": TXT},
}

_lang = "en"


def apply_theme() -> None:
    """Тёмный режим и палитра для всех виджетов. Вызывать до их создания; повтор безвреден."""
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    for widget, colors in THEME.items():
        ctk.ThemeManager.theme[widget].update({k: [c, c] for k, c in colors.items()})
    set_ui_lang(_lang)


def font_family(lang: str) -> str:
    return FONTS.get(lang, FONT_BASE)


def set_ui_lang(lang: str) -> None:
    """Выбирает шрифт языка для ui_font и для виджетов, которым шрифт не задан явно."""
    global _lang
    _lang = lang
    ctk.ThemeManager.theme["CTkFont"]["family"] = FONTS.get(lang, FONT_WIDGET)


def ui_font(size: int, bold: bool = False) -> tuple:
    """Шрифт текущего языка интерфейса."""
    family = font_family(_lang)
    return (family, size, "bold") if bold else (family, size)


class WrapList(tk.Text):
    """Список, где длинный текст переносится на следующую строку (вместо обрезания).
    Интерфейс как у Listbox: insert/delete/itemconfig/selection_set/curselection/see/yview."""

    def __init__(self, parent):
        # height=1: иначе Text просит 24 строки и вытесняет соседние виджеты; место даёт раскладка
        super().__init__(parent, height=1, bg=CARD2, fg=TXT, wrap="word", cursor="hand2", borderwidth=0,
                         highlightthickness=0, font=ui_font(11), padx=4, pady=4, state="disabled",
                         insertwidth=0, spacing1=3, spacing3=3, takefocus=0)
        self.items = []   # {"bg","fg","sbg","sfg"}
        self.sel = None
        self._cb = None
        self._act_cb = None
        self.tag_configure("act", foreground=ERR, font=ui_font(12, True))
        # тег окна первым: _click возвращает "break", и иначе клик до обработчиков окна не дошёл бы
        top = str(self.winfo_toplevel())
        self.bindtags((top, *(tag for tag in self.bindtags() if tag != top)))
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", lambda e: "break")
        self.bind("<Double-Button-1>", lambda e: "break")

    def _tag(self, i):
        return f"i{i}"

    def _paint(self, i):
        st = self.items[i]
        sel = i == self.sel
        self.tag_configure(self._tag(i), background=st["sbg"] if sel else st["bg"],
                           foreground=st["sfg"] if sel else st["fg"],
                           lmargin1=st.get("m1", 8), lmargin2=st.get("m2", 22))

    def bind(self, seq, func=None, add=None):
        if seq == "<<ListboxSelect>>":
            self._cb = func
            return None
        return super().bind(seq, func, add)

    def bind_action(self, cb):
        self._act_cb = cb

    def _click(self, e):
        pos = f"@{e.x},{e.y}"
        line = int(self.index(pos).split(".")[0]) - 1
        if self._act_cb and "act" in self.tag_names(pos) and 0 <= line < len(self.items):
            self._act_cb(line)  # клик по крестику
            return "break"
        if 0 <= line < len(self.items):
            self.selection_set(line)
            if self._cb:
                self._cb(None)
        return "break"

    def delete(self, a=0, b="end"):
        self.configure(state="normal")
        super().delete("1.0", "end")
        self.configure(state="disabled")
        self.items.clear()
        self.sel = None

    def insert(self, _where, text, action=None):
        i = len(self.items)
        # красный крестик на золоте не читается, поэтому такие строки выделяются темнее
        self.items.append({"bg": CARD2, "fg": TXT, "sbg": HDR if action else ACCENT,
                           "sfg": TXT if action else ON_ACCENT})
        self.configure(state="normal")
        super().insert("end", text, (self._tag(i),))
        if action:
            super().insert("end", "   " + action, (self._tag(i), "act"))
        super().insert("end", "\n", (self._tag(i),))
        self.configure(state="disabled")
        self._paint(i)
        if action:
            self.tag_raise("act")

    def itemconfig(self, i, bg=None, fg=None, selectbackground=None, selectforeground=None,
                   indent=None):
        i = len(self.items) - 1 if i == "end" else i
        st = self.items[i]
        for k, v in (("bg", bg), ("fg", fg), ("sbg", selectbackground), ("sfg", selectforeground)):
            if v is not None:
                st[k] = v
        if indent is not None:
            st["m1"], st["m2"] = indent
        self._paint(i)

    def selection_set(self, i):
        old, self.sel = self.sel, i
        for j in (old, i):
            if j is not None and j < len(self.items):
                self._paint(j)

    def selection_clear(self, a=0, b="end"):
        old, self.sel = self.sel, None
        if old is not None and old < len(self.items):
            self._paint(old)

    def curselection(self):
        return (self.sel,) if self.sel is not None else ()

    def see(self, i):
        super().see(f"{i + 1}.0")

    def size(self):
        return len(self.items)


def make_list(parent):
    """Тёмный список с полосой прокрутки и переносом длинного текста."""
    frame = ctk.CTkFrame(parent, fg_color=CARD2, corner_radius=8)
    lb = WrapList(frame)
    sb = ctk.CTkScrollbar(frame, command=lb.yview)
    lb.configure(yscrollcommand=sb.set)
    lb.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
    sb.pack(side="right", fill="y", padx=4, pady=6)
    return frame, lb


def card(parent, title):
    c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12)
    ctk.CTkLabel(c, text=title, font=ui_font(13, True), text_color=DIM).pack(
        anchor="w", padx=14, pady=(10, 4))
    return c
