"""
P182 (KOORDINATION>DIREWOLF-60, sketch DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md 1.3): the frame "GPIO
status" - a plain ttk.Frame (no Toplevel), so DEV-GUI can put it where it belongs: compact (one port: signal, pin,
state) on the Dire Wolf page of the port settings, full (port choice, since, changes, hints) as a side tab.
All logic is in gpio_status_model (Tk-free); this file only draws.

* Asks the core with ext.gpio_status over ask(name, done, **args) -> ticket (gui_ask: core_query_async, local and
  in the remote GUI alike) - never in the Tk thread, at most one ask on the way (GUI-2 rule 3), every POLL_MS and
  only while the frame is mapped and its window not iconified. No answer: the last rows stay, grey and marked
  "stale" in their text; the next tick asks again (ask_again inventory: TICK).
* Colour is never the only hint: every state has its symbol and its word, a hint its own line (GUI-2 rule 5).
* Fit (GUI-2 rule 1): no fixed character widths; the columns are measured from the texts in the tree's font.
* Shows, never controls (P-11); no keyboard shortcut. Below admin (remote GUI: viewer, operator) it asks
  ext.gpio_state - no pin numbers in the answer, so the pin and changes columns are left out (P182 F6).
"""
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable, Optional

from gui.guiMain import gpio_status_model as gm
from gui.settings.port_settings.common import STATE_COLORS, STATE_SYMBOL, is_dark

COLS_FULL = ('signal', 'pin', 'state', 'since', 'changes')
COLS_COMPACT = ('signal', 'pin', 'state')
COLS_SIDE = ('signal', 'state', 'since')    # pin, changes and the hint in the row's tooltip
NO_PIN_COLS = ('pin', 'changes')  # not in the viewer answer: the columns go
COL_KEYS = {'signal': 'dw_gs_col_signal', 'pin': 'dw_gs_col_pin', 'state': 'dw_gs_col_state',
            'since': 'dw_gs_col_since', 'changes': 'dw_gs_col_changes'}
COL_PAD = 18                 # px around a measured column text
COMPACT_ROWS = 4             # rows the compact tree shows (a port has at most five signals)
FULL_ROWS = 8
SIDE_ROWS = 5                # side tab: a port has at most five signals
SIDE_MAX_W = 425             # px: a page of the side frame at 1280x720 (DEV-GUI, GUI>DIREWOLF-9; R48 measured)
HINT_WRAP_MIN = 200         # px: the hint lines wrap at least this wide


def gui_ask(gui) -> Callable:
    """ ask() for the frame: core_query_async of the main window (S3.4c: done follows in a later collector round) """
    from gui.guiMain.ui_access import core_query_async

    def ask(name, done, /, **args):
        return core_query_async(gui, name, done, **args)
    return ask


def gui_is_admin(gui) -> Callable[[], bool]:
    """ local GUI: always; remote GUI: the login's role (ext.gpio_status is admin) """
    def admin():
        if getattr(gui, '_popt_handler', None) is not None:
            return True
        from gui.guiMain.ui_access import client_of
        return getattr(client_of(gui), 'role', '') == 'admin'
    return admin


class GpioStatusFrame(ttk.Frame):
    def __init__(self, parent, ask: Callable, text: Optional[Callable[[str], str]] = None, compact: bool = False,
                 get_port: Optional[Callable[[], Optional[int]]] = None, is_admin: Optional[Callable[[], bool]] = None,
                 poll_ms: int = gm.POLL_MS, clock: Callable[[], float] = time.monotonic,
                 on_open: Optional[Callable[[], None]] = None, side: bool = False):
        """ ask(name, done, **args) -> ticket (0 = not sent); compact: one port (get_port() -> port id), three
            columns; on_open: a button "Details ..." (compact only) that opens the full view.
            side: the side tab (SIDE_MAX_W x 178 px): one line with the port choice and the state line (cut,
            the whole text in its tooltip), signal / state / since; pin, changes and the hint of a row in the
            row's tooltip """
        super().__init__(parent)
        self.model = gm.GpioStatusModel(text=text)
        self._ask = ask
        self._side = bool(side) and not compact
        self._compact = bool(compact)
        self._tips = {}                 # side: tree item -> tooltip text
        self._hover = None
        self._status = ''
        self._get_port = get_port or (lambda: None)
        self._is_admin = is_admin or (lambda: True)
        self._poll_ms = int(poll_ms)
        self._clock = clock
        self._job = None
        self._ticket = 0
        self._choice = None             # full view: None = all ports, else a port id
        self._choices = []
        self._build(on_open)
        # the timer ends with the frame: a tick after the frame went would schedule the next one on the interpreter
        # and that Tcl command would keep the frame - and the main window - alive (close GUI only, R82 only_close)
        self.bind('<Destroy>', self._on_destroy, add='+')

    tr = property(lambda self: self.model.tr)

    # ================================================================ building
    def _cols(self, admin: bool) -> tuple:
        cols = COLS_COMPACT if self._compact else (COLS_SIDE if self._side else COLS_FULL)
        return cols if admin else tuple(c for c in cols if c not in NO_PIN_COLS)

    def _set_cols(self, admin: bool):
        """ the columns for the role (the remote GUI's login may change) """
        cols = self._cols(admin)
        if tuple(self.tree['columns']) == cols:
            return
        self.tree.configure(columns=cols)
        for col in cols:
            self.tree.heading(col, text=self.tr(COL_KEYS[col]), anchor='w')
            self.tree.column(col, stretch=(col == 'signal'), anchor='w')

    def _build(self, on_open):
        cols = self._cols(True)
        top = None
        if not self._compact:
            top = ttk.Frame(self)
            top.pack(side='top', fill='x')
            first = '' if self._side else self.tr('dw_gs_all')
            self._choice_var = tk.StringVar(value=first)
            self.choice = ttk.Combobox(top, textvariable=self._choice_var, state='readonly',
                                       values=[first] if first else [], width=8)
            self.choice.pack(side='left', padx=2, pady=2)
            self.choice.bind('<<ComboboxSelected>>', self._on_choice)
        self.head = ttk.Label(top if self._side else self, text='')
        if self._side:
            self.head.pack(side='left', fill='x', expand=True, padx=2)
            from gui.gui_classes.guiCL_tooltip import Tooltip
            self._head_tip = Tooltip(self.head, lambda: self._status)
        else:
            self.head.pack(side='top', fill='x', padx=2)
        body = ttk.Frame(self)
        body.pack(side='top', fill='both', expand=True)
        rows = COMPACT_ROWS if self._compact else (SIDE_ROWS if self._side else FULL_ROWS)
        self.tree = ttk.Treeview(body, columns=cols, show='headings', selectmode='none', height=rows)
        for col in cols:
            self.tree.heading(col, text=self.tr(COL_KEYS[col]), anchor='w')
            self.tree.column(col, stretch=(col == 'signal'), anchor='w')
        self.tree.pack(side='left', fill='both', expand=True)
        self.hints = ttk.Label(self, text='', justify='left')
        if self._side:
            from gui.gui_classes.guiCL_tooltip import Tooltip
            self.tree.bind('<Motion>', self._on_motion, add='+')
            self._row_tip = Tooltip(self.tree, lambda: self._tips.get(self._hover, ''))
        else:
            self.hints.pack(side='top', fill='x', padx=2)
        self.open_btn = None
        if self._compact and on_open is not None:
            self.open_btn = ttk.Button(self, text=self.tr('dw_gs_open'), command=on_open)
            self.open_btn.pack(side='top', anchor='e', padx=2, pady=2)
        self._set_tags()
        self._fit_columns([])

    def _set_tags(self):
        dark = is_dark(self)
        for key, colors in STATE_COLORS.items():
            self.tree.tag_configure(key, foreground=colors[1] if dark else colors[0])
        grey = STATE_COLORS['off']
        self.tree.tag_configure('stale', foreground=grey[1] if dark else grey[0])

    def set_tags(self):
        """ after a theme change """
        self._set_tags()
        self.refresh()

    def _font(self):
        try:
            return tkfont.nametofont(ttk.Style(self).lookup('Treeview', 'font') or 'TkDefaultFont')
        except (tk.TclError, ValueError):
            return tkfont.nametofont('TkDefaultFont')

    def _fit_columns(self, rows):
        """ every column as wide as its widest text (header included), measured in the tree's font """
        font = self._font()
        try:
            head_font = tkfont.nametofont(ttk.Style(self).lookup('Treeview.Heading', 'font') or 'TkHeadingFont')
        except (tk.TclError, ValueError):
            head_font = font
        total = 0
        for col in self.tree['columns']:
            texts = [self._cell(r, col) for r in rows]
            width = max([head_font.measure(self.tr(COL_KEYS[col]))] + [font.measure(t) for t in texts])
            self.tree.column(col, width=width + COL_PAD, minwidth=width + COL_PAD)
            total += width + COL_PAD
        # the hint lines wrap at the table's width: a long hint never widens the frame (GUI-2 rule 1)
        for label in ((self.hints,) if self._side else (self.head, self.hints)):
            label.configure(wraplength=max(HINT_WRAP_MIN, total))

    @staticmethod
    def _cell(row: dict, col: str) -> str:
        if col == 'state':
            return f"{STATE_SYMBOL.get(row['state_key'], '?')} {row['state']}"
        return str(row.get(col, ''))

    # ================================================================ polling
    def start(self):
        if self._job is None:
            self._tick()

    def stop(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:     # the frame is already destroyed: no timer left
                pass
            self._job = None

    def _on_destroy(self, event):
        if event.widget is self:
            self.stop()

    def _alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:         # the interpreter is gone
            return False

    def _shown(self) -> bool:
        try:
            if not self.winfo_ismapped():
                return False
            return self.winfo_toplevel().state() != 'iconic'
        except tk.TclError:
            return False

    def _tick(self):
        self._job = None
        try:
            if self._shown():
                self.poll()
        finally:
            try:
                if self._alive():
                    self._job = self.after(self._poll_ms, self._tick)
            except tk.TclError:         # destroyed
                self._job = None

    def poll(self):
        """ one ask, if none is on the way; below admin the query without pins (ext.gpio_state) """
        if self._ticket:
            return
        admin = bool(self._is_admin())
        try:
            self._set_cols(admin)
        except tk.TclError:         # destroyed: the next tick ends
            return
        port = self._get_port() if self._compact else -1
        if self._compact and port is None:
            return
        # ext.gpio_status (admin: with pins, levels, changes) is slow, ext.gpio_state (viewer / operator, P182 F6) is
        # not; both go the asynchronous way: ask is gui_ask (core_query_async). The names stand in the call itself,
        # so test_gui_slow_query_async sees that way (a name constant counted as a bare string, R82 integration)
        core_query_async = self._ask
        try:
            if admin:
                ticket = int(core_query_async('ext.gpio_status', self._done, port=int(port)) or 0)
            else:
                ticket = int(core_query_async('ext.gpio_state', self._done, port=int(port)) or 0)
        except Exception as ex:     # noqa: BLE001  no connection: stale, the next tick asks again
            ticket = 0
            self.model.failed(ex, self._clock())
        self._ticket = ticket
        if not ticket:
            self.model.failed('not sent', self._clock())
            self.refresh()

    def _done(self, ok, error, value):
        self._ticket = 0
        if ok:
            self.model.update(value, self._clock())
        else:
            self.model.failed(error, self._clock())
        self.refresh()

    # ================================================================ drawing
    def _show_text(self, text: str):
        try:
            self.head.configure(text=text)
            self.tree.delete(*self.tree.get_children())
            self.hints.configure(text='')
        except tk.TclError:         # destroyed while the text came: nothing to show
            pass

    def _on_motion(self, event):
        self._hover = self.tree.identify_row(event.y) or None

    def _on_choice(self, _event=None):
        idx = self.choice.current()
        if self._side:
            self._choice = self._choices[idx] if 0 <= idx < len(self._choices) else None
        else:
            self._choice = None if idx <= 0 or idx > len(self._choices) else self._choices[idx - 1]
        self.refresh()

    def _update_choices(self):
        ids = self.model.port_ids()
        if ids == self._choices:
            return
        self._choices = ids
        lead = [] if self._side else [self.tr('dw_gs_all')]
        values = lead + [self.tr('dw_gs_port').format(p) for p in ids]
        self.choice.configure(values=values)
        if self._choice in ids:
            self.choice.current(ids.index(self._choice) + len(lead))
        elif self._side and ids:
            self._choice = ids[0]
            self.choice.current(0)
        elif not self._side:
            self._choice = None
            self.choice.current(0)
        if not values:
            return
        font = self._font()
        self.choice.configure(width=max(8, max(font.measure(v) for v in values) // max(1, font.measure('0')) + 2))

    def refresh(self):
        now = self._clock()
        try:
            if self._compact:
                rows = self.model.rows(now, port=self._get_port(), all_ports=False)
            elif self._side:
                self._update_choices()
                rows = self.model.rows(now, port=self._choice, all_ports=False, stale_word=False)
            else:
                self._update_choices()
                rows = self.model.rows(now, port=self._choice, all_ports=self._choice is None)
            self.tree.delete(*self.tree.get_children())
            self._tips = {}
            for r in rows:
                values = [self._cell(r, c) for c in self.tree['columns']]
                item = self.tree.insert('', 'end', values=values, tags=('stale' if r['stale'] else r['state_key'],))
                self._tips[item] = ' · '.join(t for t in (r['pin'], r['changes'] and
                                                          f"{self.tr('dw_gs_col_changes')} {r['changes']}",
                                                          r['hint']) if t)
            hints = []
            for r in rows:
                if r['hint'] and f"{r['signal']}: {r['hint']}" not in hints:
                    hints.append(f"{r['signal']}: {r['hint']}")
            hint_text = '\n'.join(f"{STATE_SYMBOL['wait']} {h}" for h in hints)
            head = self.model.head(now)
            if self._side:
                self._status = '\n'.join(t for t in (head, hint_text) if t)
                self.head.configure(text=self._cut(self._status.split('\n')[0] if self._status else ''))
            else:
                self.head.configure(text=head)
                self.hints.configure(text=hint_text)
            self._fit_columns(rows)
        except tk.TclError:         # destroyed while an answer came
            pass

    def _cut(self, text: str) -> str:
        """ side: the state line within what is left next to the port choice ('…' at the end; the whole text is
            in the tooltip) """
        font = tkfont.nametofont('TkDefaultFont')
        try:
            font = tkfont.nametofont(ttk.Style(self).lookup('TLabel', 'font') or 'TkDefaultFont')
        except (tk.TclError, ValueError):   # the theme names no label font: the default font measures
            pass
        room = max(40, SIDE_MAX_W - self.choice.winfo_reqwidth() - 16)
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + '…') > room:
            text = text[:-1]
        return text + '…'
