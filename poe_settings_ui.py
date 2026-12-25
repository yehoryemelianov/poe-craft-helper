"""Экран настроек: иконки режимов (подмешивается в App из poe_craft_helper).

poe_craft_helper отсюда не импортируется: при запуске он исполняется как __main__ и загрузился бы второй раз."""
import os
import time
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk
from PIL import Image, ImageTk

from poe_core import log
from poe_custom_icon import import_image
from poe_icons import CUSTOM_ICON, DEFAULT_ICONS, ICONS, icon_groups
from poe_theme import ACCENT, CARD, CARD2, DIM, ERR, HDR, TXT
from poe_ui import ui_font

# размеры сетки при масштабе 100%
CELL = 72        # сторона ячейки
GAP = 4          # наименьший промежуток между ячейками
ICON = 56        # сторона квадрата, в который вписана картинка
HEAD = 34        # высота заголовка группы
WHEEL_STEP = 80  # прокрутка на один щелчок колеса
LOAD_BUDGET = 0.012  # секунд на порцию картинок: окно успевает отвечать между порциями
PICTURE_TYPES = [("PNG, JPG, WEBP, GIF, BMP", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")]


class IconGrid(ctk.CTkFrame):
    """Сетка иконок по группам на одном canvas: сотня отдельных виджетов создавалась бы заметно дольше."""

    def __init__(self, parent, groups, path_for, on_pick, on_hover, cache, selected):
        super().__init__(parent, fg_color=CARD, corner_radius=12)
        self.path_for, self.on_pick, self.on_hover = path_for, on_pick, on_hover
        self.cache = cache
        self.selected = selected
        self.hovered = None
        self.cells = {}
        self.pending = []
        self._items = {}         # id -> (рамка, картинка)
        self._job = None         # after загрузки картинок
        self._width = 0
        self._to_see = selected  # прокрутить сюда, когда станет известна высота
        self._wheel = 0.0
        self._view_height = 0

        self.canvas = tk.Canvas(self, width=1, height=1, bg=CARD, highlightthickness=0, borderwidth=0,
                                yscrollincrement=1, takefocus=0)
        self.scrollbar = ctk.CTkScrollbar(self, command=self._scrollbar_moved)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y", padx=4, pady=8)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=8)

        self._groups = {}        # ключ -> (заголовок на canvas, [id, ...]) в порядке показа
        for key, title, icons in groups:
            names = [name for name, _title in icons if os.path.isfile(path_for(name))]
            if not names:
                continue
            head = self.canvas.create_text(0, 0, text=title, anchor="w", fill=DIM)
            for name in names:
                self._items[name] = (self.canvas.create_rectangle(0, 0, 0, 0, width=0, fill=CARD),
                                     self.canvas.create_image(0, 0))
            self._groups[key] = (head, names)
        self._apply_scale()

        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Motion>", lambda e: self._hover_at(e.x, e.y))
        self.canvas.bind("<Leave>", lambda _e: self._set_hovered(None))
        self.canvas.bind("<MouseWheel>", self._on_wheel)

    # ------------------------------------------------------------ раскладка
    def _px(self, value):
        """Размер с учётом масштаба: canvas, в отличие от виджетов customtkinter, сам не масштабируется."""
        return round(self._apply_widget_scaling(value))

    def _set_scaling(self, *args, **kwargs):  # окно перенесли на экран с другим масштабом
        super()._set_scaling(*args, **kwargs)
        self._apply_scale()
        self.see(self.selected)  # все ячейки сместились

    def _apply_scale(self):
        font = self._apply_font_scaling(ui_font(13, True))
        for head, _names in self._groups.values():
            self.canvas.itemconfigure(head, font=font)
        self._layout(self._width or self._px(9 * (CELL + GAP)))
        self._start_loading()

    def _layout(self, width):
        cell, gap, head_h = self._px(CELL), self._px(GAP), self._px(HEAD)
        cols = max(1, (width - gap) // (cell + gap))
        step = max(cell + gap, (width - gap) / cols)  # остаток ширины раздаём промежуткам
        half = cell // 2
        y = 0
        for head, names in self._groups.values():
            self.canvas.coords(head, gap, y + head_h // 2)
            y += head_h
            for i, name in enumerate(names):
                x0, y0 = gap + int(i % cols * step), y + i // cols * (cell + gap)
                self.cells[name] = (x0, y0, x0 + cell, y0 + cell)
                rect, image = self._items[name]
                self.canvas.coords(rect, *self.cells[name])
                self.canvas.coords(image, x0 + half, y0 + half)
                self._paint(name)
            y += -(-len(names) // cols) * (cell + gap) + gap
        self._height = y
        self._fit_region()

    def reorder(self, keys):
        """Новый порядок групп: те же элементы canvas переезжают на другие места."""
        order = [key for key in keys if key in self._groups]
        if order == list(self._groups):
            return
        self._set_hovered(None)  # под курсором окажется другая иконка
        self._groups = {key: self._groups[key] for key in order}
        waiting = set(self.pending)  # начатая загрузка продолжится в новом порядке
        self.pending = [name for name in self._names() if name in waiting]
        self._layout(self._width or self._px(9 * (CELL + GAP)))

    def _names(self):
        return [name for _head, names in self._groups.values() for name in names]

    def _fit_region(self):
        # не меньше видимой части: иначе короткое содержимое можно было бы сдвинуть
        self.canvas.configure(scrollregion=(0, 0, max(1, self._width),
                                            max(self._height, self.canvas.winfo_height())))

    def _on_configure(self, event):
        # выбранная иконка была на виду - пусть и останется, даже если число колонок изменится
        old_height, self._view_height = self._view_height, event.height
        if self.selected in self.cells:
            top = self.canvas.canvasy(0)
            if top <= self.cells[self.selected][1] < top + old_height:
                self._to_see = self.selected
        if event.width != self._width:
            top = self.canvas.yview()[0]
            self._width = event.width
            self._layout(event.width)
            self.canvas.yview_moveto(top)
        else:
            self._fit_region()
        if self._to_see is not None and event.height > 1:
            name, self._to_see = self._to_see, None
            self.see(name)

    # ------------------------------------------------------------ загрузка картинок
    def _start_loading(self):
        """Готовые картинки ставит сразу, остальные - порциями, не задерживая показ окна."""
        size = self._px(ICON)
        self.pending = []
        for name in self._names():
            image = self.cache.get((name, size))
            if image is None:
                self.pending.append(name)
            else:
                self.canvas.itemconfigure(self._items[name][1], image=image)
        if self.pending and self._job is None:
            self._job = self.after(10, self._load_some)

    def _load_some(self):
        self._job = None
        size = self._px(ICON)
        end = time.perf_counter() + LOAD_BUDGET
        while self.pending and time.perf_counter() < end:
            name = self.pending.pop(0)
            image = self._load(name, size)
            if image is not None:  # битый файл: ячейка остаётся пустой
                self.cache[name, size] = image  # без ссылки из Python картинка исчезла бы
                self.canvas.itemconfigure(self._items[name][1], image=image)
        if self.pending:
            self._job = self.after(5, self._load_some)

    def _load(self, name, size):
        try:
            with Image.open(self.path_for(name)) as im:
                im = im.convert("RGBA")
        except (OSError, SyntaxError, ValueError) as e:
            log(f"картинка не загружена: {type(e).__name__}")
            return None
        im = im.crop(im.getchannel("A").getbbox())  # прозрачные поля сделали бы предмет мельче
        k = min(size / max(im.size), self._apply_widget_scaling(1))  # мелкие сильнее масштаба окна не растягиваем
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(im, master=self.canvas)

    def destroy(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        super().destroy()

    # ------------------------------------------------------------ выделение и мышь
    def _paint(self, name):
        if name in self._items:
            chosen = name == self.selected
            self.canvas.itemconfigure(self._items[name][0], fill=HDR if name == self.hovered else CARD,
                                      outline=ACCENT if chosen else "", width=self._px(2) if chosen else 0)

    def select(self, name):
        old, self.selected = self.selected, name
        self._paint(old)
        self._paint(name)

    def show_selected(self):
        """Прокрутить к выбранной; своей картинки и пропавших файлов в сетке нет - тогда в начало."""
        if self.selected in self.cells:
            self.see(self.selected)
        else:
            self._to_see = None
            self.canvas.yview_moveto(0)

    def see(self, name):
        if name not in self.cells:
            return
        height = self.canvas.winfo_height()
        if height <= 1:  # ещё не показана
            self._to_see = name
            return
        _x0, y0, _x1, y1 = self.cells[name]
        margin = self._px(HEAD)  # вместе с заголовком группы
        top = self.canvas.canvasy(0)
        if y0 < top:
            top = y0 - margin
        elif y1 > top + height:
            top = y1 + margin - height
        else:
            return
        self.canvas.yview_moveto(max(0, top) / max(self._height, height))

    def _cell_at(self, x, y):
        x, y = self.canvas.canvasx(x), self.canvas.canvasy(y)
        return next((name for name, (x0, y0, x1, y1) in self.cells.items()
                     if x0 <= x < x1 and y0 <= y < y1), None)

    def _hover_at(self, x, y):
        self._set_hovered(self._cell_at(x, y))

    def _set_hovered(self, name):
        if name == self.hovered:
            return
        old, self.hovered = self.hovered, name
        self._paint(old)
        self._paint(name)
        self.canvas.configure(cursor="hand2" if name else "")
        self.on_hover(name)

    def _on_click(self, event):
        name = self._cell_at(event.x, event.y)
        if name:
            self.on_pick(name)

    def _on_wheel(self, event):
        # тачпад присылает мелкие доли щелчка: копим остаток, чтобы они не терялись
        self._wheel -= event.delta / 120 * self._px(WHEEL_STEP)
        whole = int(self._wheel)
        self._wheel -= whole
        self.canvas.yview_scroll(whole, "units")
        self._hover_at(event.x, event.y)

    def _scrollbar_moved(self, action, value, *_unit):
        if action == "scroll":  # колесо над полосой: customtkinter шлёт 20 единиц на щелчок
            self.canvas.yview_scroll(round(value * self._px(WHEEL_STEP) / 20), "units")
        else:
            self.canvas.yview_moveto(value)


class SettingsScreen:
    # ------------------------------------------------------------ интерфейс
    def build_settings(self):
        box = ctk.CTkFrame(self.root, fg_color="transparent")
        box.grid(row=1, column=0, columnspan=3, sticky="nsew", padx=14, pady=(8, 14))
        box.grid_rowconfigure(0, weight=1)
        box.grid_columnconfigure(1, weight=1)

        left = ctk.CTkFrame(box, fg_color="transparent")
        left.grid(row=0, column=0, sticky="n", padx=(0, 14))
        ctk.CTkLabel(left, text=self.t("set_icons"), font=ui_font(16, True), text_color=TXT,
                     wraplength=390, justify="left").pack(anchor="w", pady=(4, 8))
        ctk.CTkCheckBox(left, text=self.t("set_show"), variable=self.v_show_icons,
                        command=self.toggle_show_icons).pack(anchor="w", pady=(0, 12))
        kinds = {self.t("ch_" + kind): kind for kind in DEFAULT_ICONS}
        self.seg_kind = ctk.CTkSegmentedButton(left, values=list(kinds), height=32, font=ui_font(12, True),
                                               command=lambda shown: self.set_settings_kind(kinds[shown]))
        self.seg_kind.pack(fill="x", pady=(0, 12))
        self.preview_box = ctk.CTkFrame(left, fg_color="transparent")
        self.preview_box.pack()
        self.preview = None
        self.lb_icon_name = ctk.CTkLabel(left, text="", font=ui_font(14, True), text_color=TXT, wraplength=390)
        self.lb_icon_name.pack(pady=(12, 4))
        self.lb_set_hint = ctk.CTkLabel(left, text="", wraplength=390, justify="center")
        self.lb_set_hint.pack(pady=(0, 14))
        for key, command in (("set_custom", self.choose_custom_icon), ("set_reset", self.reset_icons)):
            ctk.CTkButton(left, text=self.t(key), height=32, width=240, fg_color=CARD2, hover_color=HDR,
                          text_color=TXT, command=command).pack(pady=(0, 8))

        groups = [(key, self.t(key), icons) for key, icons in icon_groups(self.settings_kind)]
        grid = IconGrid(box, groups, self.mode_icon_path, self.pick_icon, self.show_icon_name,
                        self.icon_cache, self.mode_icons[self.settings_kind])
        if grid.cells:
            self.icon_grid = grid
        else:
            grid.destroy()
            grid = ctk.CTkFrame(box, fg_color=CARD, corner_radius=12)
            ctk.CTkLabel(grid, text=self.t("set_empty"), text_color=DIM, wraplength=460).place(
                relx=0.5, rely=0.5, anchor="center")
        grid.grid(row=0, column=1, sticky="nsew")
        self.refresh_settings()

    def refresh_settings(self):
        """Карточка, подпись и рамка в сетке по текущему выбору; прежняя ошибка исчезает."""
        if not self.settings_open:
            return
        kind = self.settings_kind
        self.seg_kind.set(self.t("ch_" + kind))
        old, self.preview = self.preview, self.build_mode_card(self.preview_box, kind, None)
        self.preview.grid(row=0, column=0)
        if old is not None:  # новая карточка уже на месте, поэтому пустоты не видно
            old.destroy()
        self.show_set_hint("set_hint", DIM)
        self.show_icon_name(self.icon_grid.hovered if self.icon_grid else None)
        if self.icon_grid:
            self.icon_grid.select(self.mode_icons[kind])

    def show_icon_name(self, name):
        """Название иконки под курсором, а без него - выбранной."""
        name = name or self.mode_icons[self.settings_kind]
        self.lb_icon_name.configure(text=self.t("set_custom") if name == CUSTOM_ICON else ICONS[name])

    def show_set_hint(self, key, color):
        self.lb_set_hint.configure(text=self.t(key), text_color=color)

    # ------------------------------------------------------------ действия
    def open_settings(self):
        if self.spam_kind is not None:
            return
        self.settings_open = True
        log("экран настроек")
        self.build_all()

    def set_settings_kind(self, kind):
        self.settings_kind = kind
        if self.icon_grid:
            self.icon_grid.reorder([key for key, _icons in icon_groups(kind)])
        self.refresh_settings()
        if self.icon_grid:
            self.icon_grid.show_selected()

    def toggle_show_icons(self):
        log(f"картинки на главном экране: {'да' if self.v_show_icons.get() else 'нет'}")
        self.save_now()
        self.refresh_settings()

    def apply_icons(self):
        """Сохранить и показать новый выбор. Галочка включается сама, иначе выбор был бы не виден."""
        self.v_show_icons.set(True)
        self.save_now()
        self.refresh_settings()

    def pick_icon(self, name):
        if name not in ICONS:
            return
        self.mode_icons[self.settings_kind] = name
        log(f"иконка {self.settings_kind}: {name}")
        self.apply_icons()

    def window_alive(self):
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False

    def choose_custom_icon(self):
        kind = self.settings_kind  # результат относится к режиму, для которого открыли диалог
        src = filedialog.askopenfilename(parent=self.root, title=self.t("set_custom"), filetypes=PICTURE_TYPES)
        if not src or not self.window_alive():  # отмена или программу закрыли, пока диалог был открыт
            return
        error = import_image(src, self.custom_icon_path(kind))
        log(f"своя картинка {kind}: {error or 'ok'}")  # путь и имя файла в лог не пишем
        if error:
            if self.settings_open:
                self.show_set_hint("set_img_" + error, ERR)
            return
        self.mode_icons[kind] = CUSTOM_ICON
        self.apply_icons()

    def reset_icons(self):
        self.mode_icons = dict(DEFAULT_ICONS)
        log("иконки режимов: стандартные")
        self.apply_icons()
        if self.icon_grid:
            self.icon_grid.show_selected()
