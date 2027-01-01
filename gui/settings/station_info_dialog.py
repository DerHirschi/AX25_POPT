"""
Dialog 'Station map (MAP): accesses' (P159, KOORDINATION>WEB-49 F3): behind a button of the page General, no tab
of its own, no scroll bar. One row per configured access: name, on/off, tick 'public', public address.
Values and checks: gui/settings/station_info_model.py. Writes through cfg_tx (set_station_info_cfg: normalized and
audited by the core, SECURITY>KOORDINATION-716).
"""
import tkinter as tk
from tkinter import ttk

from gui.settings import station_info_model as model
from gui.settings.cfg_write import cfg_tx

ADDR_WIDTH = 34
WRAP = 760


def open_dialog(page):
    """ the dialog for a settings page (its _get, cfg_view and the owner for cfg_tx); one at a time """
    win = getattr(page, '_station_info_win', None)
    try:
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_set()
            return win
        win = tk.Toplevel(page)
    except tk.TclError:
        return None
    page._station_info_win = win
    StationInfoDialog(win, page)
    return win


class StationInfoDialog:
    def __init__(self, win, page):
        self.win, self.page = win, page
        get = page._get
        cfg = page.cfg_view()
        self.stored = cfg.get_station_info_cfg()
        self.rows = model.rows(cfg)
        win.title(get('cfg_si_dlg_title'))
        win.transient(page.winfo_toplevel())
        win.resizable(False, False)
        body = ttk.Frame(win, padding=10)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text=get('cfg_si_dlg_note'), wraplength=WRAP, justify='left').grid(
            row=0, column=0, columnspan=4, sticky='w', pady=(0, 8))
        self.vars = {}
        self.entries = {}
        if not self.rows:
            ttk.Label(body, text=get('cfg_si_none')).grid(row=1, column=0, columnspan=4, sticky='w')
        else:
            for col, key in enumerate(('cfg_si_col_access', 'cfg_si_col_state', 'cfg_si_col_public', 'cfg_si_col_addr')):
                ttk.Label(body, text=get(key)).grid(row=1, column=col, sticky='w', padx=(0, 10))
        for i, row in enumerate(self.rows, start=2):
            public = tk.BooleanVar(win, value=row['public'])
            addr = tk.StringVar(win, value=row['addr'])
            self.vars[row['key']] = (public, addr)
            ttk.Label(body, text=row['label']).grid(row=i, column=0, sticky='w', padx=(0, 10), pady=0)
            ttk.Label(body, text=get('cfg_si_on') if row['on'] else get('cfg_si_off')).grid(
                row=i, column=1, sticky='w', padx=(0, 10), pady=0)
            ttk.Checkbutton(body, variable=public).grid(row=i, column=2, sticky='w', padx=(0, 10), pady=0)
            entry = ttk.Entry(body, textvariable=addr, width=ADDR_WIDTH)
            entry.grid(row=i, column=3, sticky='w', pady=0)
            self.entries[row['key']] = entry
        last = len(self.rows) + 2
        self.note = ttk.Label(body, text='', wraplength=WRAP, justify='left')
        self.note.grid(row=last, column=0, columnspan=4, sticky='w', pady=(6, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=last + 1, column=0, columnspan=4, sticky='e', pady=(10, 0))
        ttk.Button(buttons, text=get('OK'), command=self.ok).pack(side='left', padx=(0, 6))
        ttk.Button(buttons, text=get('cancel'), command=self.close).pack(side='left')
        win.protocol('WM_DELETE_WINDOW', self.close)
        win.bind('<Escape>', lambda _e=None: self.close())

    def form(self) -> dict:
        return {key: (public.get(), addr.get()) for key, (public, addr) in self.vars.items()}

    def ok(self) -> bool:
        """ stores and closes; a refused address keeps the dialog open with a note. True = stored or nothing to do """
        new, errors = model.collect(self.form(), self.stored)
        if errors:
            labels = ', '.join(row['label'] for row in self.rows if row['key'] in errors)
            self.note.configure(text=self.page._get('cfg_si_err_addr').format(labels))
            self.entries[errors[0]].focus_set()
            return False
        if model.changed(new, self.stored):
            with cfg_tx(self.page) as tx:
                tx.set_station_info_cfg(new)
        self.close()
        return True

    def close(self):
        try:
            self.win.destroy()
        except tk.TclError:     # closed already (window manager or the parent went first)
            pass
