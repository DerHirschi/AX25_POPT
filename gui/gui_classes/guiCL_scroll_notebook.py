"""
ScrollNotebook (KOORDINATION>GUI-2-151, user 29.12.: tabs per object - ports, stations, beacons - keep their tab row;
when it does not fit, arrows ◀ ▶ page through it, the active tab is always shown, the look hardly changes).

A ttk.Notebook: the places swap only the constructor - add / insert / select / tab / forget / hide / index / tabs and
<<NotebookTabChanged>> are the notebook's own. When the row of the tabs is wider than the notebook, the tabs left and
right of a window around the selected one are hidden (state 'hidden', the notebook's own; tab(..., 'state') still
answers what the caller set) and two small buttons ◀ ▶ stand at the right end of the row. They select the tab before /
after the current one, as Ctrl+Page Up / Ctrl+Page Down (in the notebook and the widgets of its pages; the innermost
ScrollNotebook of the focus) and the mouse wheel over the tab row do. Without overflow there are no arrows and nothing
is hidden.

Widths: ttk draws a row that is too wide squeezed, cut tabs are not seen on the screen - a probe notebook of the same
style (never shown) measures each tab's own width in the current theme and fonts (winfo_reqwidth while adding the
tabs). While tabs are hidden, the pane width is pinned to the width the notebook has, so a window that sizes itself
by its content does not shrink with every hidden tab.

guiCL_fit.tab_cuts measures a ScrollNotebook as any notebook: what it shows fits (the hidden tabs are reachable over
the arrows), a row that would still be cut is red. No RTL. Tk only in ScrollNotebook; window() is pure (tests).
"""
import tkinter as tk
from tkinter import ttk

ARROW_PREV = '◀'
ARROW_NEXT = '▶'
ARROW_STYLE = 'ScrollNotebook.TLabel'
ARROW_PAD = (4, 0)          # px left/right of an arrow; no height of its own beyond the font (fits every tab row)
SELECTED_EXPAND = 4         # px a selected tab may grow (clam / alt 'expand') beyond its requested width
WHEEL_ROW_PX = 40           # the mouse wheel pages only over the tab row (and this much below the notebook's top)


def window(widths, avail: int, first: int, selected: int, margin: int = 0) -> tuple:
    """ (first, last) of the tabs shown, indexes into widths (the tabs the caller has not hidden, in order):
        selected is always inside; starting at first the row is filled to the right, room left over takes tabs
        from the left. widths[i] is the width of tab i, margin the row's own (tab margins) """
    count = len(widths)
    if count == 0:
        return 0, -1
    selected = min(max(selected, 0), count - 1)
    first = min(max(first, 0), count - 1)
    if selected < first:
        first = selected

    def fits(lo, hi):
        return margin + sum(widths[lo:hi + 1]) + SELECTED_EXPAND <= avail

    while first < selected and not fits(first, selected):
        first += 1                                  # the selected tab must be in the window
    last = first
    while last + 1 < count and fits(first, last + 1):
        last += 1
    while first > 0 and fits(first - 1, last):
        first -= 1                                  # room at the right end: earlier tabs come back
    return first, last


class Arrow(ttk.Label):
    """ ◀ / ▶: a flat label that acts as a button (click, invoke, state disabled). A ttk.Button was taller than the
        tab row in classic (+10 %: 9 px cut, Security > Lage); a label is only as high as its font """

    def __init__(self, master, text, command):
        super().__init__(master, text=text, style=ARROW_STYLE, cursor='hand2', takefocus=False)
        self._command = command
        self.bind('<Button-1>', lambda _e: self.invoke(), add='+')

    def invoke(self):
        if not self.instate(['disabled']):
            self._command()


class ScrollNotebook(ttk.Notebook):
    """ ttk.Notebook whose tab row pages with ◀ ▶ when it does not fit (see module) """

    def __init__(self, master=None, **kw):
        self._pane_width = int(kw.get('width', 0) or 0)     # the caller's pane width (0: by the pages)
        super().__init__(master, **kw)
        self._user_hidden = set()           # tab paths the caller hid (state 'hidden' / hide())
        self._scrolled_out = set()          # tab paths hidden here (paging)
        self._first = 0
        self._job = None
        self._busy = False
        self._again = False
        self._pinned = False
        self._pad = None                    # px of the pane beyond its width (probe, per theme)
        self._probe = None
        self._cache_key = None
        self._cache = None
        self._arrows = ttk.Frame(self, name='scroll_arrows')
        self._prev = Arrow(self._arrows, ARROW_PREV, lambda: self.step(-1))
        self._next = Arrow(self._arrows, ARROW_NEXT, lambda: self.step(1))
        self._prev.pack(side='left')
        self._next.pack(side='left')
        self._style_arrows()
        self.bind('<Configure>', lambda _e: self.relayout_soon(), add='+')
        self.bind('<<NotebookTabChanged>>', lambda _e: self.relayout_soon(), add='+')
        self.bind('<<ThemeChanged>>', self._theme_changed, add='+')
        self.bind('<Destroy>', self._on_destroy, add='+')
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.bind(seq, self._wheel, add='+')
        try:
            top = self.winfo_toplevel()
            top.bind('<Control-Next>', lambda e: self._key(e, 1), add='+')
            top.bind('<Control-Prior>', lambda e: self._key(e, -1), add='+')
        except tk.TclError:
            pass

    # ------------------------------------------------------------ the notebook's own calls, kept in step
    def add(self, child, **kw):
        super().add(child, **kw)
        if 'state' not in kw:
            # ttk: add() of a hidden tab restores it at its place (the side frame shows pages and groups so)
            self._user_hidden.discard(self._path(child))
        self._note_state(child, kw)
        self._changed()

    def insert(self, pos, child, **kw):
        super().insert(pos, child, **kw)
        self._note_state(child, kw)
        self._changed()

    def forget(self, tab_id):
        path = self._path(tab_id)
        super().forget(tab_id)
        self._user_hidden.discard(path)
        self._scrolled_out.discard(path)
        self._changed()

    def hide(self, tab_id):
        path = self._path(tab_id)
        super().hide(tab_id)
        self._user_hidden.add(path)
        self._scrolled_out.discard(path)
        self._changed()

    def select(self, tab_id=None):
        if tab_id is None:
            return super().select()
        path = self._path(tab_id)
        if path in self._scrolled_out:
            self._show(path)                # ttk does not select a hidden tab
        result = super().select(tab_id)
        self.relayout_soon()
        return result

    def tab(self, tab_id, option=None, **kw):
        path = self._path(tab_id)
        if 'state' in kw:
            self._note_state(path, kw)
            if path in self._scrolled_out and kw['state'] != 'hidden':
                kw = dict(kw, state='hidden')   # stays paged out until its turn
            elif kw['state'] == 'hidden':
                self._scrolled_out.discard(path)
        result = super().tab(tab_id, option, **kw)
        if path in self._scrolled_out:
            if option == 'state':
                return 'normal'
            if option is None and not kw and isinstance(result, dict):
                result = dict(result, state='normal')
        if kw:
            self._changed()
        return result

    # ------------------------------------------------------------ paging
    def step(self, delta: int):
        """ the tab delta places before / after the selected one (the caller's hidden tabs left out) """
        tabs = self._shown_by_caller()
        if not tabs:
            return
        try:
            current = self._path(self.select())
            index = tabs.index(current)
        except (ValueError, tk.TclError):
            index = 0
        index = min(max(index + delta, 0), len(tabs) - 1)
        self.select(tabs[index])

    def overflowing(self) -> bool:
        """ the arrows are shown (tests, fit) """
        return bool(self._scrolled_out) or self._arrows.winfo_ismapped()

    def shown_tabs(self) -> list:
        """ the tab paths in the row now (tests) """
        return [p for p in self._shown_by_caller() if p not in self._scrolled_out]

    def relayout_soon(self):
        if self._busy:
            self._again = True              # a <Configure> while measuring (update_idletasks): once more after
            return
        if self._job is None:
            try:
                self._job = self.after_idle(self.relayout)
            except tk.TclError:
                self._job = None

    def relayout(self):
        """ shows the window of tabs that fits around the selected one, the arrows when not all fit """
        self._job = None
        if self._busy:
            return
        self._busy = True
        self._again = False
        try:
            self._relayout()
        except tk.TclError:
            pass                            # closing
        finally:
            self._busy = False
        if self._again:
            self.relayout_soon()

    def _relayout(self):
        tabs = self._shown_by_caller()
        widths, margin = self._widths(tabs)     # first: the probe's update_idletasks lays out the window too
        if self._pad is None:
            self._pad = self._pane_pad()
        room = self.winfo_width()
        if room <= 1:
            room = self.winfo_reqwidth()
        if not tabs or margin + sum(widths) <= room:
            self._first = 0
            self._set_out(set())
            if self._pane_width and self._pane_width + self._pad > room > 1:
                self._pin(room)             # the caller's width is a wish (GUI-121): never wider than the room
            else:
                self._unpin()
            self._arrows.place_forget()
            return
        self._arrows.update_idletasks()
        avail = room - self._arrows.winfo_reqwidth()
        try:
            selected = tabs.index(self._path(super().select()))
        except (ValueError, tk.TclError):
            selected = 0
        self._first, last = window(widths, avail, self._first, selected, margin)
        self._pin(room)                     # before hiding: else the window by content shrinks in between
        self._set_out({p for i, p in enumerate(tabs) if not self._first <= i <= last})
        self._prev.state(['disabled'] if self._first == 0 else ['!disabled'])
        self._next.state(['disabled'] if last >= len(tabs) - 1 else ['!disabled'])
        self._arrows.place(in_=self, relx=1.0, x=0, y=0, anchor='ne', height=self._row_height())
        self._arrows.lift()

    # ------------------------------------------------------------ helpers
    def _path(self, tab_id) -> str:
        if isinstance(tab_id, (tk.Misc,)):
            return str(tab_id)
        text = str(tab_id)
        if text.startswith('.'):
            return text
        try:
            return str(self.tabs()[self.index(tab_id)])
        except (tk.TclError, IndexError):
            return text

    def _note_state(self, child, kw):
        state = kw.get('state')
        if state is None:
            return
        path = self._path(child)
        if state == 'hidden':
            self._user_hidden.add(path)
        else:
            self._user_hidden.discard(path)

    def _shown_by_caller(self) -> list:
        return [str(p) for p in self.tabs() if str(p) not in self._user_hidden]

    def _changed(self):
        self._cache_key = None
        self.relayout_soon()

    def _show(self, path):
        self._scrolled_out.discard(path)
        super().tab(path, state='normal')

    def _set_out(self, out: set):
        for path in self._scrolled_out - out:
            if path in self._user_hidden:
                continue
            try:
                super().tab(path, state='normal')
            except tk.TclError:
                pass
        for path in out - self._scrolled_out:
            try:
                super().tab(path, state='hidden')
            except tk.TclError:
                pass
        self._scrolled_out = set(out)

    def _pin(self, room):
        """ while tabs are hidden the pane keeps the notebook's width (a window by content does not shrink) """
        if self._pad is None:
            self._pad = self._pane_pad()
        width = room - self._pad            # the room, not the caller's width: that one may be wider than the room
        if width > 0 and (not self._pinned or int(str(self.cget('width')) or 0) != width):
            super().configure(width=width)      # follows the room: a narrower window pins it narrower
        self._pinned = width > 0

    def _unpin(self):
        if self._pinned:
            super().configure(width=self._pane_width)
            self._pinned = False

    def _pane_pad(self) -> int:
        probe = self._get_probe()
        for old in probe.tabs():
            probe.forget(old)
        probe.configure(width=200)
        probe.update_idletasks()
        pad = probe.winfo_reqwidth() - 200
        probe.configure(width=0)
        return max(0, pad)

    def _get_probe(self):
        if self._probe is None or not self._probe.winfo_exists():
            self._probe = ttk.Notebook(self.master)
            self._probe_pages = []
        self._probe.configure(style=str(self.cget('style')) or 'TNotebook')
        return self._probe

    def _widths(self, tabs) -> tuple:
        """ ([width of each tab], margin of the row): measured with the probe in the current theme and fonts """
        opts = ('text', 'image', 'compound', 'underline', 'padding')
        key = (str(self.cget('style')), ttk.Style(self).theme_use(),
               tuple(tuple(str(super(ScrollNotebook, self).tab(p, o)) for o in opts) for p in tabs))
        if key == self._cache_key and self._cache is not None:
            return self._cache
        probe = self._get_probe()
        for old in probe.tabs():
            probe.forget(old)
        probe.configure(width=0)
        while len(self._probe_pages) < len(tabs) + 1:
            self._probe_pages.append(ttk.Frame(probe, width=1, height=1))
        reqs = []
        order = list(tabs) + list(tabs[:1])            # the first again at the end: its own width
        for page, path in zip(self._probe_pages, order):
            kw = {}
            for o in opts:
                value = super(ScrollNotebook, self).tab(path, o)
                if value not in ('', None):
                    kw[o] = value
            probe.add(page, **kw)
            probe.update_idletasks()
            reqs.append(probe.winfo_reqwidth())
        if not tabs:
            result = ([], 0)
        else:
            widths = [0] * len(tabs)
            for i in range(1, len(tabs)):
                widths[i] = reqs[i] - reqs[i - 1]
            widths[0] = reqs[-1] - reqs[-2] if len(tabs) > 1 else reqs[0]
            margin = reqs[0] - widths[0] if len(tabs) > 1 else 0
            result = (widths, max(0, margin))
        for old in probe.tabs():
            probe.forget(old)
        self._cache_key, self._cache = key, result
        return result

    def _row_height(self) -> int:
        try:
            page = self.nametowidget(super().select())
            height = page.winfo_y()
        except (tk.TclError, KeyError, ValueError):
            height = 0
        return max(height - 2, self._arrows.winfo_reqheight())     # never below the arrows' own height (no cut)

    def _style_arrows(self):
        try:
            style = ttk.Style(self)
            style.configure(ARROW_STYLE, padding=ARROW_PAD, anchor='center')
            style.map(ARROW_STYLE, foreground=[('disabled', style.lookup('TLabel', 'foreground', ['disabled'])
                                                 or 'gray60')])
        except tk.TclError:
            pass

    def _theme_changed(self, _event=None):
        self._pad = None
        self._style_arrows()
        self._changed()

    def _wheel(self, event):
        if not self.overflowing():
            return None
        try:
            page = self.nametowidget(super().select())
            row = page.winfo_y() or WHEEL_ROW_PX
        except (tk.TclError, KeyError, ValueError):
            row = WHEEL_ROW_PX
        if event.y > row:
            return None
        delta = getattr(event, 'delta', 0)
        num = getattr(event, 'num', 0)
        self.step(-1 if (delta > 0 or num == 4) else 1)
        return 'break'

    def _key(self, event, delta):
        """ Ctrl+Page Up / Down: only for the innermost ScrollNotebook around the focus """
        try:
            focus = self.focus_get()
        except (tk.TclError, KeyError):
            return None
        widget = focus
        while widget is not None:
            if isinstance(widget, ScrollNotebook):
                break
            widget = getattr(widget, 'master', None)
        if widget is not self:
            return None
        self.step(delta)
        return 'break'

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._probe is not None:
            try:
                self._probe.destroy()
            except tk.TclError:
                pass
            self._probe = None
