"""
User DB window, tab "Stations": frame "Learned link parameters" (U7-6, KOORDINATION>USERDB-52;
AX25_GEGENSTATION_PARAMETER.md 6 "station info"). Read only.

The records come from the core's PeerParamsStore (get_all_ports, a DB read): read in a worker thread, shown by
the Tk thread, which polls the result with after() (Tk is never called from the worker). A newer selection makes
an older read obsolete. Texts and rows: UserDB/peer_params_view.py (Tk-free).
"""
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.logger_config import logger
from fnc.str_fnc import conv_time_DE_str, get_strTab
from UserDB import peer_params_view as pv

COLUMNS = ('param', 'value', 'range', 'level', 'n', 'last')
COLUMN_KEYS = ('pp_col_param', 'pp_col_value', 'pp_col_range', 'pp_col_level', 'pp_col_n', 'pp_col_last')
COLUMN_WIDTHS = (110, 170, 140, 100, 60, 140)
POLL_MS = 50
WRAP = 760


def fmt_time(epoch) -> str:
    try:
        return conv_time_DE_str(datetime.fromtimestamp(int(epoch)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


class GuiPeerParams(ttk.LabelFrame):
    def __init__(self, parent, get_store, lang: int, learning_on=lambda: True):
        """ get_store() -> PeerParamsStore or None; learning_on() -> the switch db_maint_cfg.peer_params """
        ttk.LabelFrame.__init__(self, parent, text=get_strTab('pp_frame', lang), padding=(8, 4))
        self._get_store = get_store
        self._lang = lang
        self._learning_on = learning_on
        self._records = []
        self._token = 0
        self._result = None             # (token, records or None) handed over by the worker
        self._port_var = tk.StringVar(self, value='')
        self._info_var = tk.StringVar(self, value='')
        self._empty_var = tk.StringVar(self, value='')
        self.columnconfigure(1, weight=1)

        ttk.Label(self, text='Port:').grid(row=0, column=0, sticky='w')
        self._port_box = ttk.Combobox(self, textvariable=self._port_var, state='readonly', width=6)
        self._port_box.grid(row=0, column=1, sticky='w', padx=(4, 0))
        self._port_box.bind('<<ComboboxSelected>>', lambda e: self._show_port())
        ttk.Label(self, textvariable=self._empty_var, wraplength=WRAP, justify='left').grid(
            row=0, column=2, sticky='w', padx=(12, 0))
        self._tree = ttk.Treeview(self, columns=COLUMNS, show='headings', height=len(pv.ROW_ORDER))
        for col, key, width in zip(COLUMNS, COLUMN_KEYS, COLUMN_WIDTHS):
            self._tree.heading(col, text=get_strTab(key, lang))
            self._tree.column(col, anchor='w', stretch=col == 'value', width=width)
        self._tree.grid(row=1, column=0, columnspan=3, sticky='we', pady=(4, 2))
        ttk.Label(self, textvariable=self._info_var, wraplength=WRAP, justify='left').grid(
            row=2, column=0, columnspan=3, sticky='w')

    # ------------------------------------------------------------------ public
    def show(self, call: str):
        """ the selected entry: read its records in the background """
        self._token += 1
        token = self._token
        self._result = None
        self._records = []
        self._fill(None)
        self._port_box.configure(values=[])
        self._port_var.set('')
        if not call:
            self._empty_var.set('')
            return
        store = self._store()
        if store is None:
            self._empty_var.set(pv.empty_text(self._lang, available=False))
            return
        self._empty_var.set('')

        def work():
            try:
                records = store.get_all_ports(call)
            except Exception as ex:     # noqa: a DB error must never reach the window; shown as "not available"
                logger.warning(f'peer_params view: {ex!r}')
                records = None
            self._result = (token, records)
        threading.Thread(target=work, name='PeerParamsRead', daemon=True).start()
        self.after(POLL_MS, self._poll)

    # ------------------------------------------------------------------ internal
    def _store(self):
        try:
            return self._get_store()
        except Exception as ex:     # noqa: no core or no store: shown as "not available"
            logger.warning(f'peer_params view: no store: {ex!r}')
            return None

    def _poll(self):
        result = self._result
        if result is None:
            if self.winfo_exists():
                self.after(POLL_MS, self._poll)
            return
        token, records = result
        if token != self._token or not self.winfo_exists():
            return                      # a newer selection took over
        self._result = None
        if records is None:
            self._empty_var.set(pv.empty_text(self._lang, available=False))
            return
        self._records = records
        ports = pv.ports(records)
        self._port_box.configure(values=[str(p) for p in ports])
        if not ports:
            self._empty_var.set(pv.empty_text(self._lang, learning_on=self._is_learning_on()))
            return
        self._empty_var.set('')
        self._port_var.set(str(ports[0]))
        self._show_port()

    def _is_learning_on(self) -> bool:
        try:
            return bool(self._learning_on())
        except Exception:   # noqa: unreadable switch: say nothing about it
            return True

    def _show_port(self):
        port = self._port_var.get()
        rec = next((r for r in self._records if r and str(r.get('port')) == port), None)
        self._fill(rec)

    def _fill(self, rec):
        children = self._tree.get_children()
        if children:
            self._tree.delete(*children)
        if rec is None:
            self._info_var.set('')
            return
        for row in pv.table_rows(rec, self._lang, fmt_time):
            self._tree.insert('', 'end', values=row)
        self._info_var.set(pv.info_line(rec, self._lang, fmt_time))
