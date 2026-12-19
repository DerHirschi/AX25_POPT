"""
Security window: drawing widgets (watch strip, stacked bar graph, detail text, form helpers).

Colours: theme background/foreground from gui/routing/common.py, semantic colours from
model.SEC_COLORS (light/dark pair). Colour is never the only signal: every bar group also has
a stipple pattern and a legend entry with symbol and text; the hour tooltip names the numbers.
"""
import tkinter as tk
from tkinter import ttk

from gui.routing.common import is_dark, theme_background, theme_foreground, palette as rt_palette
from gui.security.model import SEC_COLORS, GROUP_IDS, GROUP_SYMBOL, GROUP_STIPPLE, strip_tooltip, \
    bucket_label, tr


def sec_palette(widget) -> dict:
    index = 1 if is_dark(widget) else 0
    ret = {name: colors[index] for name, colors in SEC_COLORS.items()}
    ret.update({k: v for k, v in rt_palette(widget).items() if k not in ret})
    return ret


def apply_tags(tree_or_text, widget=None):
    """ Tag colours (group names, ok/off …) on a Treeview or Text. """
    pal = sec_palette(widget or tree_or_text)
    for tag, color in pal.items():
        tree_or_text.tag_configure(tag, foreground=color)


class StackedBars(tk.Canvas):
    """ Stacked bars per bucket: buckets [{'t', 'groups': {group: n}, 'bans': n, 'current': bool}].
        Bans are drawn as ◆ above the bar. Tooltip per bar. Used for the 24 h watch strip and the
        statistics graph. """
    PAD_L, PAD_R, PAD_T, PAD_B = 40, 10, 18, 22

    def __init__(self, master, height=150, bucket=3600, label_every=3, tooltip=None, **kw):
        super().__init__(master, height=height, highlightthickness=0, borderwidth=0, **kw)
        self._buckets = []
        self._bucket = bucket
        self._label_every = label_every
        self._tooltip = tooltip or strip_tooltip
        self._tip = None
        self._hover = -1
        self.bind('<Configure>', lambda _e: self.redraw())
        self.bind('<Motion>', self._on_motion)
        self.bind('<Leave>', lambda _e: self._hide_tip())

    def set_data(self, buckets: list, bucket: int = None, label_every: int = None):
        if bucket:
            self._bucket = bucket
        if label_every:
            self._label_every = label_every
        if buckets == self._buckets:
            return
        self._buckets = buckets
        self.redraw()

    def _geometry(self):
        width = max(self.winfo_width(), 200)
        height = max(self.winfo_height(), 80)
        count = max(len(self._buckets), 1)
        slot = (width - self.PAD_L - self.PAD_R) / count
        return width, height, slot

    def redraw(self):
        self.delete('all')
        bg = theme_background(self)
        if bg:
            self.configure(background=bg)
        fg = theme_foreground(self)
        pal = sec_palette(self)
        width, height, slot = self._geometry()
        base = height - self.PAD_B
        top = self.PAD_T
        peak = max([b['total'] if 'total' in b else sum(b['groups'].values()) for b in self._buckets] or [0])
        scale_max = _nice_max(peak)
        # axis + 2 grid lines (dashes, theme foreground)
        for frac in (0.5, 1.0):
            y = base - (base - top) * frac
            self.create_line(self.PAD_L, y, width - self.PAD_R, y, fill=pal['knock'], dash=(1, 3))
            self.create_text(self.PAD_L - 4, y, text=str(int(scale_max * frac)), anchor='e', fill=fg,
                             font='TkSmallCaptionFont')
        self.create_line(self.PAD_L, base, width - self.PAD_R, base, fill=fg)
        gap = 1 if slot < 8 else 2
        for idx, bucket in enumerate(self._buckets):
            x0 = self.PAD_L + idx * slot + gap
            x1 = self.PAD_L + (idx + 1) * slot - gap
            y = base
            for group in GROUP_IDS:
                num = bucket['groups'].get(group, 0)
                if not num:
                    continue
                h = max((base - top) * num / scale_max, 2)
                self.create_rectangle(x0, y - h, x1, y, fill=pal[group], outline=pal[group],
                                      stipple=GROUP_STIPPLE.get(group, ''))
                y -= h
            if bucket.get('bans'):
                self.create_text((x0 + x1) / 2, min(y, base) - 7, text='◆', fill=pal['login'],
                                 font='TkSmallCaptionFont')
            if bucket.get('current'):
                self.create_rectangle(x0 - gap, top - 4, x1 + gap, base, outline=fg, dash=(2, 2))
            if idx % self._label_every == 0:
                self.create_text(x0, base + 4, text=bucket_label(bucket['t'], self._bucket), anchor='nw',
                                 fill=fg, font='TkSmallCaptionFont')
        if not peak:
            self.create_text((self.PAD_L + width - self.PAD_R) / 2, (top + base) / 2, text=tr('sec_graph_empty'),
                             fill=fg)

    # ---- tooltip per bar
    def _on_motion(self, event):
        width, _h, slot = self._geometry()
        idx = int((event.x - self.PAD_L) // slot) if slot else -1
        if not 0 <= idx < len(self._buckets) or event.x < self.PAD_L:
            self._hide_tip()
            return
        if idx == self._hover and self._tip is not None:
            return
        self._hide_tip()
        self._hover = idx
        try:
            tip = tk.Toplevel(self)
            tip.wm_overrideredirect(True)
            tip.wm_geometry(f'+{event.x_root + 14}+{event.y_root + 10}')
            frame = ttk.Frame(tip, padding=6, relief=tk.SOLID, borderwidth=1)
            frame.pack()
            ttk.Label(frame, text=self._tooltip(self._buckets[idx]), justify=tk.LEFT).pack()
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def _hide_tip(self):
        self._hover = -1
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


class LineGraph(tk.Canvas):
    """ Two series (RX solid, TX dashed) over 60 minutes – traffic tab. """
    PAD_L, PAD_R, PAD_T, PAD_B = 56, 10, 12, 20

    def __init__(self, master, height=140, fmt=str, **kw):
        super().__init__(master, height=height, highlightthickness=0, borderwidth=0, **kw)
        self._series = []
        self._fmt = fmt
        self.bind('<Configure>', lambda _e: self.redraw())

    def set_data(self, series: list):
        if series == self._series:
            return
        self._series = series
        self.redraw()

    def redraw(self):
        self.delete('all')
        bg = theme_background(self)
        if bg:
            self.configure(background=bg)
        fg = theme_foreground(self)
        pal = sec_palette(self)
        width = max(self.winfo_width(), 200)
        height = max(self.winfo_height(), 80)
        base, top = height - self.PAD_B, self.PAD_T
        peak = max([max(rx, tx) for rx, tx in self._series] or [0])
        scale_max = _nice_max(peak)
        for frac in (0.5, 1.0):
            y = base - (base - top) * frac
            self.create_line(self.PAD_L, y, width - self.PAD_R, y, fill=pal['knock'], dash=(1, 3))
            self.create_text(self.PAD_L - 4, y, text=self._fmt(scale_max * frac / 60) + 'B/s', anchor='e', fill=fg,
                             font='TkSmallCaptionFont')
        self.create_line(self.PAD_L, base, width - self.PAD_R, base, fill=fg)
        count = len(self._series)
        if count < 2:
            return
        step = (width - self.PAD_L - self.PAD_R) / (count - 1)
        for col, (color, dash) in enumerate(((pal['ok'], ()), (pal['calls'], (4, 2)))):
            points = []
            for idx, values in enumerate(self._series):
                points += [self.PAD_L + idx * step, base - (base - top) * values[col] / scale_max]
            self.create_line(*points, fill=color, width=2, dash=dash)
        for minutes in (60, 45, 30, 15, 0):
            x = self.PAD_L + (count - 1 - minutes) * step
            self.create_text(x, base + 4, text=f'-{minutes}m' if minutes else tr('sec_now'),
                             anchor='n' if minutes else 'ne', fill=fg,
                             font='TkSmallCaptionFont')


def legend(master, totals: dict = None) -> list:
    """ Legend row: symbol + text (+ count) per group; returns the labels for update_legend. """
    frame = ttk.Frame(master)
    labels = []
    for idx, group in enumerate(GROUP_IDS):          # 2 rows x 3: fits long languages
        lab = ttk.Label(frame, text='')
        lab.grid(row=idx // 3, column=idx % 3, sticky='w', padx=(0, 18))
        labels.append((group, lab))
    update_legend(labels, totals or {})
    return frame, labels


def update_legend(labels, totals: dict):
    for group, lab in labels:
        num = totals.get(group, 0)
        text = f"{GROUP_SYMBOL[group]} {tr('sec_group_' + group)}" + (f' {num}' if num is not None else '')
        if lab.cget('text') != text:
            lab.configure(text=text)
        try:
            lab.configure(foreground=sec_palette(lab)[group])
        except tk.TclError:
            pass


class DetailText(ttk.Frame):
    """ Read-only text for detail lines [(text, tag)], wraps, keeps the scroll position. """

    def __init__(self, master, height=10, width=40):
        super().__init__(master)
        self.text = tk.Text(self, height=height, width=width, wrap=tk.WORD, borderwidth=0, highlightthickness=0,
                            padx=6, pady=6, font='TkDefaultFont')
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        self.text.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        bg, fg = theme_background(self), theme_foreground(self)
        if bg:
            self.text.configure(background=bg, foreground=fg, insertbackground=fg)
        apply_tags(self.text, self)
        self.text.tag_configure('head', font='TkHeadingFont')
        self._last = None
        self.text.configure(state=tk.DISABLED)

    def set_lines(self, lines: list):
        if lines == self._last:
            return
        self._last = lines
        pos = self.text.yview()[0]
        self.text.configure(state=tk.NORMAL)
        self.text.delete('1.0', tk.END)
        for idx, (line, tag) in enumerate(lines):
            tags = (tag, 'head') if idx == 0 else (tag,)
            self.text.insert(tk.END, line + '\n', tags)
        self.text.configure(state=tk.DISABLED)
        self.text.yview_moveto(pos)


def danger_frame(master, title: str) -> ttk.LabelFrame:
    """ Separate frame for dangerous actions, red heading (theme pair). """
    lab = ttk.Label(master, text=title)
    try:
        lab.configure(foreground=sec_palette(master)['login'])
    except tk.TclError:
        pass
    return ttk.LabelFrame(master, labelwidget=lab, padding=6)


def _nice_max(value) -> float:
    """ Axis maximum: 1, 2, 5 x 10^n above value (at least 4). """
    value = max(float(value), 4.0)
    mag = 1.0
    while mag * 10 <= value:
        mag *= 10
    for step in (1, 2, 5, 10):
        if step * mag >= value:
            return step * mag
    return 10 * mag


class ScrollFrame(ttk.Frame):
    """ Content frame (self.inner) that fills the space and scrolls when the window is smaller
        than its content (rules tab on small screens, e.g. 780x460). """

    def __init__(self, master, **kw):
        super().__init__(master)
        self._canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        bg = theme_background(self)
        if bg:
            self._canvas.configure(background=bg)
        self._ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._canvas.yview)
        self._xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self._canvas.xview)
        self._canvas.configure(yscrollcommand=self._ysb.set, xscrollcommand=self._xsb.set)
        self._canvas.grid(row=0, column=0, sticky='nsew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.inner = ttk.Frame(self._canvas, **kw)
        self._item = self._canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda _e: self._fit())
        self.bind('<Configure>', lambda _e: self._fit())
        self.bind('<Enter>', lambda _e: self._wheel(True))
        self.bind('<Leave>', lambda _e: self._wheel(False))

    def _fit(self):
        # decide from the OUTER size (fixed while the bars come and go): no show/hide loop
        width, height = self.winfo_width(), self.winfo_height()
        rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        bar_w, bar_h = self._ysb.winfo_reqwidth(), self._xsb.winfo_reqheight()
        need_y = rh > height
        need_x = rw > width - (bar_w if need_y else 0)
        need_y = need_y or (need_x and rh > height - bar_h)
        cw = width - (bar_w if need_y else 0)
        ch = height - (bar_h if need_x else 0)
        self._canvas.itemconfigure(self._item, width=max(cw, rw), height=max(ch, rh))
        self._canvas.configure(scrollregion=(0, 0, max(cw, rw), max(ch, rh)))
        for bar, need, pos in ((self._ysb, need_y, dict(row=0, column=1, sticky='ns')),
                               (self._xsb, need_x, dict(row=1, column=0, sticky='ew'))):
            if need and not bar.winfo_manager():
                bar.grid(**pos)
            elif not need and bar.winfo_manager():
                bar.grid_remove()

    def _wheel(self, on: bool):
        if not on:
            for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                self.unbind_all(seq)
            return
        self.bind_all('<MouseWheel>', lambda e: self._scroll(-1 if e.delta > 0 else 1))
        self.bind_all('<Button-4>', lambda _e: self._scroll(-1))
        self.bind_all('<Button-5>', lambda _e: self._scroll(1))

    def _scroll(self, step: int):
        if self._ysb.winfo_ismapped():
            self._canvas.yview_scroll(step, 'units')
