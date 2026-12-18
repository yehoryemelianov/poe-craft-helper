"""Shared interface colours and widgets."""
import tkinter as tk

import customtkinter as ctk

ORBS = ["Orb of Alteration", "Orb of Augmentation", "Chaos Orb", "Orb of Alchemy",
        "Orb of Scouring", "Orb of Transmutation", "Regal Orb", "Exalted Orb", "Orb of Annulment"]

BG, CARD, CARD2, HDR = "#12141a", "#1a1d25", "#232733", "#2c3345"
TXT, DIM = "#e6e8ee", "#7c8394"
ACCENT, OK, WARN, ERR = "#3b82f6", "#22c55e", "#f59e0b", "#ef4444"
OK_BG = "#1d4d33"
FONT = "Segoe UI"


class WrapList(tk.Text):
    """List where long text wraps to the next line (instead of being cut off).
    Same interface as Listbox: insert/delete/itemconfig/selection_set/curselection/see/yview."""

    def __init__(self, parent):
        super().__init__(parent, bg=CARD2, fg=TXT, wrap="word", cursor="hand2", borderwidth=0,
                         highlightthickness=0, font=(FONT, 11), padx=4, pady=4, state="disabled",
                         insertwidth=0, spacing1=3, spacing3=3, takefocus=0)
        self.items = []   # {"bg","fg","sbg","sfg"}
        self.sel = None
        self._cb = None
        self._act_cb = None
        self.tag_configure("act", foreground="#ef4444", font=(FONT, 12, "bold"))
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
            self._act_cb(line)  # click on the cross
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
        self.items.append({"bg": CARD2, "fg": TXT, "sbg": ACCENT, "sfg": "white"})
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
    """Dark list with a scrollbar and wrapping of long text."""
    frame = ctk.CTkFrame(parent, fg_color=CARD2, corner_radius=8)
    lb = WrapList(frame)
    sb = ctk.CTkScrollbar(frame, command=lb.yview)
    lb.configure(yscrollcommand=sb.set)
    lb.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
    sb.pack(side="right", fill="y", padx=4, pady=6)
    return frame, lb


def card(parent, title):
    c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12)
    ctk.CTkLabel(c, text=title, font=(FONT, 13, "bold"), text_color=DIM).pack(
        anchor="w", padx=14, pady=(10, 4))
    return c
