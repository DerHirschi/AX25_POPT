"""
Port settings, Dire Wolf port, frame "Timing proposal": the small dialog "Automatic…" (P99 (2) step 2; user 28.12.
via the coordination: "Ja, Automatik Dialog bauen"). Local only (not in the remote settings).

    [x] apply the proposals automatically
        value          lowest   highest
        TXD (RTT)      [    ]   [    ]
        T1 at least    [    ]   [    ]
        Maxframe       [    ]   [    ]
    changes of the automatic (ext.timing_auto_log)  [undo]
    [OK] [Cancel]

OK checks the fields (timing_auto_model.collect_form) and puts the values into the port's settings -
"Save" of the settings window stores them, as every other value. "undo" is the one direct action: the core sets
the old value of an automatic change back (ext.timing_auto_undo, never over a value changed by hand). All
decisions in timing_auto_model (Tk-free); this file only draws.
"""
import time
import tkinter as tk
from tkinter import ttk

from core.ext_process.timing_auto_const import AUTO_KEYS
from gui.settings.port_settings import timing_auto_model as tmodel
from gui.settings import core_link

WRAP = 380
LOG_LINES = 5


def log_line(get, entry) -> str:
    """ '08:15  T1 at least 3000 → 4500' (+ ' (undo)' / ' ✗' for an undone one) """
    when = time.strftime('%H:%M', time.localtime(entry.get('t', 0)))
    text = f"{when}  {get('dw_adv_k_' + str(entry.get('key')))} {entry.get('old')} → {entry.get('new')}"
    if entry.get('undo'):
        text += f" ({get('dw_auto_undo')})"
    elif entry.get('undone'):
        text += ' ✗'
    return text


class TimingAutoDialog:
    def __init__(self, parent, tab):
        self._tab = tab
        self._get = tab._get
        self._entries = []
        self.win = tk.Toplevel(parent)
        self.win.title(self._get('dw_auto_title'))
        self.win.transient(parent.winfo_toplevel())
        self.win.resizable(False, False)
        body = ttk.Frame(self.win, padding=(10, 8))
        body.grid(row=0, column=0, sticky='nsew')
        form = tmodel.form_from_cfg(tab.port_setting)
        self._on = tk.BooleanVar(self.win, value=form['on'])
        ttk.Checkbutton(body, text=self._get('dw_auto_on'), variable=self._on).grid(row=0, column=0, columnspan=3,
                                                                                  sticky='w')
        ttk.Label(body, text=self._get('dw_auto_hint'), wraplength=WRAP, justify='left'
                  ).grid(row=1, column=0, columnspan=3, sticky='w', pady=(2, 6))
        ttk.Label(body, text=self._get('dw_auto_low')).grid(row=2, column=1, sticky='w')
        ttk.Label(body, text=self._get('dw_auto_high')).grid(row=2, column=2, sticky='w')
        self._vars = {}
        for r, key in enumerate(AUTO_KEYS):
            ttk.Label(body, text=self._get('dw_adv_k_' + key) + ':').grid(row=3 + r, column=0, sticky='w', pady=1)
            for c, end in enumerate(('min', 'max')):
                var = tk.StringVar(self.win, value=form[f'{key}_{end}'])
                self._vars[f'{key}_{end}'] = var
                ttk.Entry(body, textvariable=var, width=7).grid(row=3 + r, column=1 + c, sticky='w', padx=(6, 6))
        self._error = ttk.Label(body, text='', wraplength=WRAP, justify='left', foreground='red')
        self._error.grid(row=6, column=0, columnspan=3, sticky='w')
        ttk.Label(body, text=self._get('dw_auto_log') + ':').grid(row=7, column=0, columnspan=3, sticky='w',
                                                                 pady=(6, 0))
        self._list = tk.Listbox(body, height=LOG_LINES, width=40, exportselection=False)
        self._list.grid(row=8, column=0, columnspan=2, sticky='we')
        self._undo_btn = ttk.Button(body, text=self._get('dw_auto_undo'), command=self._undo)
        self._undo_btn.grid(row=8, column=2, sticky='nw', padx=(6, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=9, column=0, columnspan=3, sticky='e', pady=(8, 0))
        ttk.Button(buttons, text=self._get('OK'), command=self.ok).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(buttons, text=self._get('cancel'), command=self.win.destroy).grid(row=0, column=1)
        self._load_log()

    def _port(self):
        return self._tab.port_setting.get('parm_PortNr', -1)

    def _load_log(self):
        win = getattr(self._tab, '_main_cl', None)
        port = self._port()
        answer = core_link.query(win, 'ext.timing_auto_log', port=port) if isinstance(port, int) and port >= 0 \
            else None
        self._entries = list(answer) if isinstance(answer, list) else []
        self._list.delete(0, 'end')
        for entry in self._entries[-50:]:
            self._list.insert('end', log_line(self._get, entry))
        if not self._entries:
            self._list.insert('end', self._get('dw_auto_none'))
        self._undo_btn.configure(state='normal' if self._entries else 'disabled')

    def _undo(self):
        sel = self._list.curselection()
        if not sel or not self._entries:
            return
        offset = max(0, len(self._entries) - 50)
        index = offset + int(sel[0])
        core_link.call_then(getattr(self._tab, '_main_cl', None), 'ext.timing_auto_undo', self._undo_done,
                            port=self._port(), index=index)

    def _undo_done(self, ok, error):
        try:
            if not ok:
                self._error.configure(text=str(error or ''))
            self._load_log()
        except tk.TclError:
            pass                # the dialog was closed meanwhile

    def form(self) -> dict:
        out = {'on': bool(self._on.get())}
        out.update({k: v.get() for k, v in self._vars.items()})
        return out

    def ok(self) -> bool:
        values, errors = tmodel.collect_form(self.form())
        if errors:
            self._error.configure(text='\n'.join(
                self._get('dw_auto_err').format(self._get('dw_adv_k_' + key), low, high)
                for key, (low, high) in errors))
            return False
        self._tab.port_setting.update(values)       # stored with "Save" of the settings window
        self.win.destroy()
        return True
