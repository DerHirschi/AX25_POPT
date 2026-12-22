"""A pane of a vertical ttk.PanedWindow that folds to a grip of one line (user 22.12., Direwolf monitor variant B,
sketch DEV-Direwolf/planung/DW_MONITOR_SKIZZE.md; also the quick filter bar MODE_PANE, mon_filter_host_model).

    pane = FoldPane(pw, title='Direwolf', opened=False, height=110, min_height=100, give='above',
                    other_min=120, on_change=None, too_small='')
    pw.insert(1, pane, weight=0)        # or pw.add(...); then pane.attached()
    view = MyView(pane.body)            # the caller's content lives in pane.body
    pane.set_info('● P3 running · ⚠1', fg=None)    # status text in the grip, also when folded

open() / close() / toggle() / is_open / height (the open height, also while folded).
on_change(is_open, height) after the user or a lack of room changed it - not after open()/close() of the caller;
the caller saves both (gui_main_parm, its own keys).

Folded the pane is only the grip (GRIP_H px): title and info text in one line, cut with '…' (full text as
tooltip), never wrapped - the window never needs a scroll bar for it. A click on the grip opens or folds it;
dragging the sash works too: dragged below min_height it folds, dragged open from the grip it opens.
give: which neighbour gives the room when it opens ('above': the pane before it in the PanedWindow, as the text
monitor above the Direwolf monitor; 'below': the one after it, as the text below the filter bar). other_min: what
that neighbour keeps at least; is there not enough room for min_height, the pane stays folded and the grip says
too_small. Knows nothing of Direwolf or filters; no context menu (N5).
"""
import tkinter as tk
from tkinter import ttk

from gui.gui_classes.guiCL_info import elide
from gui.gui_classes.guiCL_tooltip import Tooltip

GRIP_H = 18             # px: one line of the default font plus a little; measured again for wider fonts
GRIP_MARK = '≡'
DRAG_OPEN = 8           # px: a folded pane dragged this much larger counts as opened


def plan(want: int, own: int, neighbour: int, min_height: int, other_min: int, grip: int) -> tuple:
    """ Tk-free: (open, height) for a pane that wants `want` px, now has `own` px, next to a neighbour with
    `neighbour` px that keeps `other_min`. Opens with the most it can get up to want, at least min_height;
    else folded to the grip. """
    room = own + neighbour - max(0, other_min)
    want = max(want, min_height)
    if room < min_height:
        return False, grip
    return True, min(want, room)


class FoldPane(ttk.Frame):
    def __init__(self, pw, title='', opened=False, height=110, min_height=100, give='above', other_min=0,
                 on_change=None, too_small='', **kw):
        super().__init__(pw, **kw)
        if give not in ('above', 'below'):
            raise ValueError(f'give must be above or below, not {give!r}')
        self._pw = pw
        self._title = str(title or '')
        self._give = give
        self._min = max(1, int(min_height))
        self._other_min = max(0, int(other_min))
        self._height = max(self._min, int(height or 0))
        self._open = bool(opened)
        self._on_change = on_change
        self._too_small = str(too_small or '')
        self._info = ''
        self._info_full = ''
        self._lack = False              # folded for want of room (grip says too_small)
        self._applying = False
        self._pending = None

        self.grip = ttk.Frame(self, cursor='hand2')
        self.grip.pack(side='top', fill='x')
        self._title_label = ttk.Label(self.grip, text=f'{GRIP_MARK} {self._title}'.rstrip())
        self._title_label.pack(side='left', padx=(6, 8))
        self._info_label = ttk.Label(self.grip, text='', anchor='w', width=1)
        self._info_label.pack(side='left', fill='x', expand=True)
        Tooltip(self._info_label, lambda: self._info_full)
        for widget in (self.grip, self._title_label, self._info_label):
            widget.bind('<Button-1>', self._on_grip_click, add='+')
        self.grip.bind('<Configure>', lambda e: self._fit_info(), add='+')
        self.body = ttk.Frame(self)
        if self._open:
            self.body.pack(side='top', fill='both', expand=True)

    # ------------------------------------------------------------------ public
    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def height(self) -> int:
        """ the open height (kept while folded) """
        return self._height

    def attached(self):
        """ call once after pw.add/insert: watches window size and sash drags """
        self._pw.bind('<Configure>', lambda e: self._schedule(), add='+')
        self._pw.bind('<ButtonRelease-1>', lambda e: self._after_drag(), add='+')
        self._schedule()

    def open(self, height=None):
        if height is not None:
            self._height = max(self._min, int(height))
        self._set_open(True, notify=False)

    def close(self):
        self._set_open(False, notify=False)

    def toggle(self):
        self._set_open(not self._open, notify=True)

    def refit(self):
        """ size the pane again after someone else moved a sash (e.g. restored sash positions at start) """
        self._schedule()

    def set_info(self, text: str = '', fg=None):
        """ status text in the grip (shown open and folded); fg: colour or None for the theme's """
        self._info = str(text or '')
        self._lack = False
        self._show_info(fg)

    def grip_height(self) -> int:
        try:
            return max(GRIP_H, self.grip.winfo_reqheight())
        except tk.TclError:
            return GRIP_H

    # ------------------------------------------------------------------ inside
    def _show_info(self, fg=None):
        text = self._info
        if self._lack and self._too_small:
            text = f'{self._too_small} · {text}' if text else self._too_small
        self._info_full = text
        if fg is not None:
            self._info_label.configure(foreground=fg)
        self._fit_info()

    def _fit_info(self):
        try:
            room = self.grip.winfo_width() - self._title_label.winfo_reqwidth() - 20
            elide(self._info_label, self._info_full, max(1, room))
        except tk.TclError:
            pass

    def _on_grip_click(self, _event=None):
        self.toggle()
        return 'break'

    def _set_open(self, value: bool, notify: bool):
        was = self._open
        self._open = bool(value)
        if self._open:
            self.body.pack(side='top', fill='both', expand=True)
        else:
            self.body.pack_forget()
        ok = self._apply()
        if notify and (was != self._open or ok is False) and callable(self._on_change):
            self._on_change(self._open, self._height)

    def _index(self):
        try:
            panes = [str(p) for p in self._pw.panes()]
            return panes.index(str(self)), len(panes)
        except (ValueError, tk.TclError):
            return None, 0

    def _neighbour(self, idx, count):
        nidx = idx - 1 if self._give == 'above' else idx + 1
        if not 0 <= nidx < count:
            return None
        return self._pw.nametowidget(str(self._pw.panes()[nidx]))

    def _set_pane_height(self, idx, count, height):
        """ move the sash on the give side so the pane gets height px """
        if self._give == 'above':
            if idx == 0:
                return
            bottom = self._pw.sashpos(idx) if idx < count - 1 else self._pw.winfo_height()
            self._pw.sashpos(idx - 1, max(0, bottom - height - self._sash_w(idx - 1)))
        else:
            if idx >= count - 1:
                return
            top = (self._pw.sashpos(idx - 1) + self._sash_w(idx - 1)) if idx > 0 else 0
            self._pw.sashpos(idx, top + height)

    def _sash_w(self, sash) -> int:
        """ px between the end of one pane and the start of the next (the sash itself) """
        try:
            above = self._pw.nametowidget(str(self._pw.panes()[sash]))
            below = self._pw.nametowidget(str(self._pw.panes()[sash + 1]))
            return max(0, below.winfo_y() - (above.winfo_y() + above.winfo_height()))
        except (tk.TclError, IndexError, KeyError):
            return 0

    def _apply(self):
        """ sizes the pane as its state says; returns False when it had to fold for want of room """
        if self._applying:
            return None
        idx, count = self._index()
        if idx is None or not self._pw.winfo_ismapped():
            return None
        neighbour = self._neighbour(idx, count)
        if neighbour is None:
            return None
        self._applying = True
        try:
            self.update_idletasks()
            grip = self.grip_height()
            own, other = self.winfo_height(), neighbour.winfo_height()
            result = True
            if self._open:
                is_open, height = plan(self._height, own, other, self._min, self._other_min, grip)
                if not is_open:
                    self._open = False
                    self.body.pack_forget()
                    self._lack = True
                    self._show_info()
                    height, result = grip, False
                elif self._lack:
                    self._lack = False
                    self._show_info()
            else:
                height = grip
            self._set_pane_height(idx, count, height)
            return result
        finally:
            self._applying = False

    def _schedule(self):
        if self._pending is None:
            try:
                self._pending = self.after_idle(self._run_scheduled)
            except tk.TclError:
                pass

    def _run_scheduled(self):
        self._pending = None
        if self._apply() is False and callable(self._on_change):
            self._on_change(self._open, self._height)

    def _after_drag(self):
        """ the user let go of a sash: take the new size as open height, or fold / open """
        try:
            self.update_idletasks()
            own = self.winfo_height()
        except tk.TclError:
            return
        grip = self.grip_height()
        if self._open:
            if own < self._min:
                self._set_open(False, notify=True)
            elif own != self._height:
                self._height = own
                if callable(self._on_change):
                    self._on_change(True, own)
        elif own > grip + DRAG_OPEN:
            self._height = max(self._min, own)
            self._set_open(True, notify=True)
        else:
            self._apply()       # back to the grip
