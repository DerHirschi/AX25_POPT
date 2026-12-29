"""
Shared tooltip and '?' help button (PRIO 40).

* Tooltip(widget, text): help text after a short delay while the mouse rests on the widget, or while the
  widget has the keyboard focus; Escape, a click or leaving hides it. text may be a function (read when the
  tip opens). Theme colours (ttk field colour, 1 px edge), word wrap, never off screen (tooltip_model.tip_position).
* HeadingTip(tree, text_of): the same for the column headings of a ttk.Treeview (text_of(column_id)).
* AreaTip(widget, area_of, text_of): the same for areas of a widget, e.g. the bars of a Canvas chart
  (area_of(x, y) -> key or None, text_of(key)); B31: the security graph had its own tip without the round.
* HelpButton(master, text, title=''): small '?' button; a click (or Space/Return) opens a non-modal help
  window with the longer text; Escape or the button closes it. Only one window per button.
* attach_help(widget, reference, key, lang, help_parent=None): tooltip from a parameter reference
  (tooltip_model.help_texts) and, with help_parent, a '?' button there for the long text;
  attach_texts(widget, short, long_text, help_parent) with ready texts.
All Tk calls run in the Tk thread (events and after()).
PRIO 152 (user 28.12.: tips stayed and covered the form): a tip never outlives its reason. A click into a field
gives no focus tip (the mouse is there: the hover tip); while a tip is shown, a round every WATCH_MS hides it when
the widget is no longer viewable (tab switch, withdrawn window, no <Leave> came), a hover tip's pointer is off the
widget or over another window (a lost <Leave>, Alt-Tab, composite ttk widgets), a focus tip's widget lost the focus
or the mouse moved. Every tip of PoPT derives from Tooltip (HeadingTip, CellTip, TabTip, AreaTip, the schema /
netmap / FT row / routing tips, the PRP admin status lights) and has the round.
"""
import time
import tkinter as tk
from tkinter import ttk

from gui.gui_classes.tooltip_model import tip_position, help_texts

DELAY_MS = 600
FOCUS_DELAY_MS = 900        # keyboard: a little longer, the user may only be passing through
WRAP = 360
WATCH_MS = 250              # PRIO 152: the round that hides a tip whose reason is gone
CLICK_FOCUS_S = 0.5         # PRIO 152: a focus within this after a click on the widget came from the mouse
MOVED_PX = 4                # PRIO 152: a focus tip goes when the mouse moves more than this


def tip_colors(widget) -> tuple:
    """ (text, background) of a tip from the ttk theme: the entry field colour sets the tip off from the
    window in light and dark themes. """
    style = ttk.Style(widget)
    fg = style.lookup('TLabel', 'foreground') or style.lookup('.', 'foreground') or 'black'
    bg = (style.lookup('TEntry', 'fieldbackground') or style.lookup('.', 'fieldbackground')
          or style.lookup('.', 'background') or 'white')
    return fg, bg


class Tooltip:
    DELAY = DELAY_MS

    def __init__(self, widget, text, wraplength: int = WRAP, delay: int = None, focus: bool = True):
        self._widget, self._text, self._wrap = widget, text, wraplength
        self._delay = self.DELAY if delay is None else delay
        self._after = None
        self._watch_after = None
        self._tip = None
        self._label = None
        self._by_focus = False
        self._pressed_at = -1e9
        self._shown_pointer = (0, 0)
        for seq, fnc in (('<Enter>', self._schedule), ('<Leave>', self._hide), ('<ButtonPress>', self._pressed),
                         ('<Escape>', self._hide), ('<Destroy>', self._on_destroy)):
            widget.bind(seq, fnc, add='+')
        if focus:
            widget.bind('<FocusIn>', self._schedule_focus, add='+')
            widget.bind('<FocusOut>', self._hide, add='+')

    # ------------------------------------------------------------------ public
    @property
    def text(self) -> str:
        text = self._text() if callable(self._text) else self._text
        return str(text or '')

    def set_text(self, text):
        """ New help text; an open tip shows it at once. """
        self._text = text
        if self._label is not None:
            try:
                self._label.configure(text=self.text)
            except tk.TclError:
                pass

    def is_shown(self) -> bool:
        return self._tip is not None

    def hide(self):
        self._hide()

    # ------------------------------------------------------------------ events
    def _schedule(self, _event=None, delay=None, by_focus=False):
        self._cancel()
        self._by_focus = by_focus
        try:
            self._after = self._widget.after(self._delay if delay is None else delay, self._show)
        except tk.TclError:
            self._after = None

    def _schedule_focus(self, _event=None):
        if time.monotonic() - self._pressed_at < CLICK_FOCUS_S:
            return              # PRIO 152: the focus of a click - the mouse is there, a focus tip would stay
        self._schedule(delay=max(self._delay, FOCUS_DELAY_MS), by_focus=True)

    def _pressed(self, _event=None):
        self._pressed_at = time.monotonic()
        self._hide()

    def _cancel(self):
        if self._after is not None:
            try:
                self._widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self):
        self._after = None
        text = self.text
        if self._tip is not None or not text:
            return
        try:
            if not self._widget.winfo_viewable():
                return
            tip = tk.Toplevel(self._widget)
            tip.wm_overrideredirect(True)
            tip.withdraw()
            fg, bg = tip_colors(self._widget)
            tip.configure(background=fg)                      # 1 px edge in the text colour (dark themes too)
            self._label = tk.Label(tip, text=text, wraplength=self._wrap, justify=tk.LEFT, foreground=fg,
                                   background=bg, font='TkDefaultFont', padx=6, pady=4)
            self._label.pack(padx=1, pady=1)
            tip.update_idletasks()
            wx, wy, wh = self._anchor()
            x, y = tip_position(wx, wy, wh, tip.winfo_reqwidth(), tip.winfo_reqheight(),
                                self._widget.winfo_screenwidth(), self._widget.winfo_screenheight())
            tip.wm_geometry(f'+{x}+{y}')
            tip.deiconify()
            self._tip = tip
            self._shown_pointer = self._pointer_xy()
            self._watch_after = self._widget.after(WATCH_MS, self._watch)
        except tk.TclError:
            self._tip = self._label = None

    # ------------------------------------------------------------------ PRIO 152: no tip outlives its reason
    def _pointer_xy(self) -> tuple:
        return self._widget.winfo_pointerxy()

    def _pointer_on_widget(self, x, y) -> bool:
        """ the pointer over the widget's rectangle and over a window of this application (not another program's
            window in front, Alt-Tab); by geometry, so a composite ttk widget's inner parts count as the widget """
        w = self._widget
        rx, ry = w.winfo_rootx(), w.winfo_rooty()
        if not (rx <= x < rx + w.winfo_width() and ry <= y < ry + w.winfo_height()):
            return False
        return w.winfo_containing(x, y) is not None

    def _reason_gone(self) -> bool:
        """ the round's question: has the reason of the open tip gone (it opens as before, the round follows) """
        try:
            if not self._widget.winfo_viewable():
                return True
            x, y = self._pointer_xy()
            if not self._by_focus:
                return not self._pointer_on_widget(x, y)
            try:
                focused = self._widget.focus_get() is self._widget
            except (KeyError, tk.TclError):         # the focus in a ttk popdown (no Python widget)
                focused = False
            if not focused:
                return True
            sx, sy = self._shown_pointer
            return abs(x - sx) > MOVED_PX or abs(y - sy) > MOVED_PX
        except tk.TclError:
            return True             # the widget is gone

    def _watch(self):
        self._watch_after = None
        if self._tip is None:
            return
        if self._reason_gone():
            self._hide()
            return
        try:
            self._watch_after = self._widget.after(WATCH_MS, self._watch)
        except tk.TclError:
            self._hide()

    def _anchor(self) -> tuple:
        """ (x, y, height) on the screen of what the tip explains: the widget. """
        return self._widget.winfo_rootx(), self._widget.winfo_rooty(), self._widget.winfo_height()

    def _hide(self, _event=None):
        self._cancel()
        if self._watch_after is not None:
            try:
                self._widget.after_cancel(self._watch_after)
            except tk.TclError:
                pass
            self._watch_after = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
        self._tip = self._label = None

    def _on_destroy(self, event=None):
        if event is None or event.widget is self._widget:
            self._hide()


class HeadingTip(Tooltip):
    """ Tooltip for the column headings of a ttk.Treeview: text_of(column_id) gives the text
    ('' = no tip for this column); moving to another heading shows its text. """

    def __init__(self, tree, text_of, **kw):
        self._text_of = text_of
        self._col = None
        self._pointer = (0, 0)
        super().__init__(tree, self._column_text, focus=False, **kw)
        tree.bind('<Motion>', self._motion, add='+')

    def _column_text(self) -> str:
        return self._text_of(self._col) if self._col else ''

    def _motion(self, event):
        col = None
        try:
            if self._widget.identify_region(event.x, event.y) == 'heading':
                col = self._widget.column(self._widget.identify_column(event.x), 'id')
        except tk.TclError:
            col = None
        self._pointer = (event.x, event.y)
        if col != self._col:
            self._col = col
            self._hide()
            if col:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty(), y + 20


class TabTip(Tooltip):
    """ Tooltip for the tabs of a ttk.Notebook: text_of(page_widget) gives the text ('' = no tip);
    moving to another tab shows its text (side frame, short tab texts, user 22.12.). """

    def __init__(self, notebook, text_of, **kw):
        self._text_of = text_of
        self._tab = None
        self._pointer = (0, 0)
        super().__init__(notebook, self._tab_text, focus=False, **kw)
        notebook.bind('<Motion>', self._motion, add='+')

    def _tab_text(self) -> str:
        if self._tab is None:
            return ''
        try:
            return self._text_of(self._widget.nametowidget(self._tab))
        except (tk.TclError, KeyError):
            return ''

    def _motion(self, event):
        tab = None
        try:
            if self._widget.identify(event.x, event.y):           # an element of the tab row, not the page
                tab = self._widget.tabs()[self._widget.index(f'@{event.x},{event.y}')]
        except (tk.TclError, IndexError):
            tab = None
        self._pointer = (event.x, event.y)
        if tab != self._tab:
            self._tab = tab
            self._hide()
            if tab:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty(), y + 20


class AreaTip(Tooltip):
    """ Tooltip for areas of a widget (the bars of a Canvas chart): area_of(x, y) gives a key or None, text_of(key)
    its text ('' = no tip); moving to another area shows its text (B31, audit: no tip without the round). """

    def __init__(self, widget, area_of, text_of, **kw):
        self._area_of, self._text_of = area_of, text_of
        self._area = None
        self._pointer = (0, 0)
        super().__init__(widget, self._area_text, focus=False, **kw)
        widget.bind('<Motion>', self._motion, add='+')

    def _area_text(self) -> str:
        return self._text_of(self._area) if self._area is not None else ''

    def _motion(self, event):
        try:
            area = self._area_of(event.x, event.y)
        except Exception:           # noqa: BLE001 - a chart redrawn meanwhile: no tip
            area = None
        self._pointer = (event.x, event.y)
        if area != self._area:
            self._area = area
            self._hide()
            if area is not None:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty() + y, 20


class CellTip(Tooltip):
    """ Tooltip for the cells of a ttk.Treeview: text_of(row_iid, column_id) gives the text
    ('' = no tip for this cell); moving to another cell shows its text (PRIO 10: locks column). """

    def __init__(self, tree, text_of, **kw):
        self._text_of = text_of
        self._cell = None
        self._pointer = (0, 0)
        super().__init__(tree, self._cell_text, focus=False, **kw)
        tree.bind('<Motion>', self._motion, add='+')

    def _cell_text(self) -> str:
        return self._text_of(*self._cell) if self._cell else ''

    def _motion(self, event):
        cell = None
        try:
            if self._widget.identify_region(event.x, event.y) == 'cell':
                row = self._widget.identify_row(event.y)
                col = self._widget.column(self._widget.identify_column(event.x), 'id')
                cell = (row, col) if row else None
        except tk.TclError:
            cell = None
        self._pointer = (event.x, event.y)
        if cell != self._cell:
            self._cell = cell
            self._hide()
            if cell:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty() + y, 20


class HelpButton(ttk.Button):
    """ '?' button with a longer help text in a small non-modal window. """

    def __init__(self, master, text, title: str = '', tip: str = '', wraplength: int = 460, **kw):
        kw.setdefault('width', 2)
        super().__init__(master, text='?', command=self.toggle, **kw)
        self._help, self._title, self._wrap = text, title, wraplength
        self._win = None
        self.tooltip = Tooltip(self, tip) if tip else None
        self.bind('<Destroy>', lambda e: self.close() if e.widget is self else None, add='+')

    @property
    def help_text(self) -> str:
        text = self._help() if callable(self._help) else self._help
        return str(text or '')

    def set_help(self, text, tip=None):
        self._help = text
        if tip is not None and self.tooltip is not None:
            self.tooltip.set_text(tip)

    def is_open(self) -> bool:
        return self._win is not None

    def toggle(self):
        if self._win is not None:
            self.close()
        else:
            self.open()

    def open(self):
        if self._win is not None or not self.help_text:
            return
        if self.tooltip is not None:
            self.tooltip.hide()
        win = tk.Toplevel(self)
        win.title(self._title or '?')
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text=self.help_text, wraplength=self._wrap, justify=tk.LEFT).pack(anchor='w')
        close = ttk.Button(frame, text='OK', command=self.close)
        close.pack(anchor='e', pady=(8, 0))
        win.bind('<Escape>', lambda _e: self.close())
        win.protocol('WM_DELETE_WINDOW', self.close)
        win.update_idletasks()
        x, y = tip_position(self.winfo_rootx(), self.winfo_rooty(), self.winfo_height(),
                            win.winfo_reqwidth(), win.winfo_reqheight(),
                            self.winfo_screenwidth(), self.winfo_screenheight())
        win.wm_geometry(f'+{x}+{y}')
        close.focus_set()
        self._win = win

    def close(self):
        win, self._win = self._win, None
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass


def attach_help(widget, reference: dict, key: str, lang: str, help_parent=None, title: str = '', **grid):
    """ Tooltip (short text) on widget from a parameter reference dict (tooltip_model.help_texts); with
    help_parent also a '?' button there (gridded with **grid, else packed left) when a longer text exists.
    -> (Tooltip|None, HelpButton|None) """
    short, long_text = help_texts(reference, key, lang)
    return attach_texts(widget, short, long_text, help_parent, title, **grid)


def attach_texts(widget, short: str, long_text: str = '', help_parent=None, title: str = '', **grid):
    """ Same with ready texts, e.g. from core/routing/param_doc.tooltip()/help() (DEV-NetRom, PRIO 40). """
    tip = Tooltip(widget, short) if short else None
    button = None
    if help_parent is not None and long_text and long_text != short:
        button = HelpButton(help_parent, long_text, title=title, tip=short)
        if grid:
            button.grid(**grid)
        else:
            button.pack(side='left', padx=(2, 0))
    return tip, button
