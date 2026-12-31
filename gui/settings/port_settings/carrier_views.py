"""
R83 N3: the dialog "carrier protection" - the state of the carrier protection of every running port (on, pause,
locked after 3 trips, no PTT source, off) as sign and text, and for a locked port the button that releases it
(ext.carrier_release: admin, audited). Opened by the button beside the field on the AX.25 page of the port settings.
The core is asked without waiting (core_link.query_async: ext.carrier); the model is carrier_model (Tk-free).
One dialog per settings window (open_dialog lifts an open one).
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings import core_link
from gui.settings.port_settings import carrier_model as cm
from cfg.constant import MAX_PORTS
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.port_settings.common import show_state

WRAP = 860                      # the intro in 2 lines: 640 left 9 px of height (classic, CZ, +10 %)
ROWS_PER_COL = MAX_PORTS        # one column: PoPT runs at most MAX_PORTS ports
_OPEN_ATTR = '_carrier_dialog'


def open_dialog(parent, get, win):
    top = parent.winfo_toplevel()
    old = getattr(top, _OPEN_ATTR, None)
    if old is not None and old.alive():
        old.top.lift()
        return old
    dialog = CarrierDialog(parent, get, win)
    setattr(top, _OPEN_ATTR, dialog)
    return dialog


class CarrierDialog:
    def __init__(self, parent, get, win):
        self._get, self._win = get, win
        self._loading = True
        self._rows = []
        self._again = AskAgain()            # the read of ext.carrier, again after a timeout (R73)
        owner = parent.winfo_toplevel()     # not the page: a rebuild of the port tabs must not take the dialog along
        self.top = top = tk.Toplevel(owner)
        top.title(get('cg_title'))
        top.transient(owner)
        top.protocol('WM_DELETE_WINDOW', self.close)
        top.busy = lambda: self._loading     # GUI-300: P176 takes the window once the answer is in
        top.bind('<Escape>', lambda _e=None: self.close())
        ttk.Label(top, text=get('cg_intro'), wraplength=WRAP, justify='left').grid(
            row=0, column=0, sticky='w', padx=12, pady=(10, 6))
        self._list = ttk.Frame(top)
        self._list.grid(row=1, column=0, sticky='nw', padx=12)
        self._msg = ttk.Label(top, wraplength=WRAP, justify='left')
        self._msg.grid(row=2, column=0, sticky='w', padx=12, pady=(6, 0))
        buttons = ttk.Frame(top)
        buttons.grid(row=3, column=0, sticky='e', padx=12, pady=(6, 10))
        self._reload = ttk.Button(buttons, text=get('cg_reload'), command=self._load)
        self._reload.grid(row=0, column=0, padx=(0, 6))
        ttk.Button(buttons, text=get('close'), command=self.close).grid(row=0, column=1)
        self._show()
        self._load()

    # ------------------------------------------------------------------ core
    def _load(self):
        self._loading = True
        self._show()
        if not core_link.query_async(self._win, 'ext.carrier', self._loaded):
            self._loading = False
            self._rows = []
            show_state(self._msg, 'down', self._get('cg_no_core'))
            self._reload.state(['disabled'])
            self._show()

    def _loaded(self, ok, error, answer):
        if not self.alive():
            return
        self._loading = False
        if not ok:
            show_state(self._msg, 'down', self._get('cg_refused').format(error or self._get('cg_no_core')))
            self._show()
            after_again(self.top, self._again, self._load)  # no answer is 'unknown': asked again (NETMAP-LEER)
            return
        self._again.answered()
        self.set_rows(cm.rows_of(answer))

    def set_rows(self, rows: list):
        """ the rows (tests; after the core's answer) """
        self._rows = list(rows)
        self._show()

    def _release(self, port_id):
        def done(ok, error):
            if not self.alive():
                return
            if ok:
                show_state(self._msg, 'up', self._get('cg_released').format(port_id))
                self._load()
            else:
                show_state(self._msg, 'down', self._get('cg_refused').format(error or ''))
        if not core_link.call_then(self._win, 'ext.carrier_release', done, port_id=port_id):
            show_state(self._msg, 'down', self._get('cg_no_core'))

    # ------------------------------------------------------------------ widgets
    def _show(self):
        for child in self._list.winfo_children():
            child.destroy()
        if self._loading or not self._rows:
            text = self._get('cg_loading') if self._loading else self._get('cg_none')
            label = ttk.Label(self._list, wraplength=WRAP, justify='left')
            label.grid(row=0, column=0, sticky='w')
            show_state(label, 'wait' if self._loading else 'off', text)
            return
        for n, row in enumerate(self._rows):
            col, line = 3 * (n // ROWS_PER_COL), n % ROWS_PER_COL
            ttk.Label(self._list, text=cm.port_label(row)).grid(row=line, column=col, sticky='w', padx=(0, 8))
            tag, text = cm.state_text(self._get, row)
            state = ttk.Label(self._list)
            show_state(state, tag, text)
            state.grid(row=line, column=col + 1, sticky='w', pady=1)
            tip = cm.last_text(self._get, row)
            if tip:
                Tooltip(state, tip)
            if cm.can_release(row):
                ttk.Button(self._list, text=self._get('cg_release'),
                           command=lambda pid=row['id']: self._release(pid)).grid(
                    row=line, column=col + 2, sticky='w', padx=(8, 16))

    # ------------------------------------------------------------------ window
    def alive(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass                    # closed by the window manager already
