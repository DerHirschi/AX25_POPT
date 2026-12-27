"""
User DB window, tab "Stations": frame "Learned link parameters" (U7-6, KOORDINATION>USERDB-52;
AX25_GEGENSTATION_PARAMETER.md 6 "station info"). Read only.

The records come from the slow query userdb.peer_params (a DB read in the core's worker, R56): its answer
reaches the Tk thread through core_query_then. A newer selection makes an older answer obsolete. Texts and rows: UserDB/peer_params_view.py (Tk-free).
PRIO 99 (DW_EMPFANGSGUETE 7): below the table the reception quality of the chosen port - level median (range), n
and the FX.25 share in one line, the level over time as a small line (gui/UserDB/peer_rx_view.py, Tk-free); only
when the record has reception samples (a Dire Wolf port).
"""
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.logger_config import logger
from fnc.str_fnc import conv_time_DE_str, get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
import UserDB.peer_params_view as pv      # pure (IMPORT_PURE), named by its module
from gui.UserDB import peer_rx_view as rxv

COLUMNS = ('param', 'value', 'range', 'level', 'n', 'last')
COLUMN_KEYS = ('pp_col_param', 'pp_col_value', 'pp_col_range', 'pp_col_level', 'pp_col_n', 'pp_col_last')
COLUMN_WIDTHS = (110, 170, 140, 100, 60, 140)
WRAP = 760
SPARK_W, SPARK_H = 240, 34      # the time course of the receive level (P99)


def fmt_time(epoch) -> str:
    try:
        return conv_time_DE_str(datetime.fromtimestamp(int(epoch)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


class GuiPeerParams(ttk.LabelFrame):
    def __init__(self, parent, read, lang: int, learning_on=lambda: True):
        """ read(call, done) -> job id, 0 if not sent; done(ok, error, records or None) in the Tk thread
            (gui/guiMain/ui_access.core_query_then); learning_on() -> the switch db_maint_cfg.peer_params """
        ttk.LabelFrame.__init__(self, parent, text=get_strTab('pp_frame', lang), padding=(8, 4))
        self._read = read
        self._lang = lang
        self._learning_on = learning_on
        self._records = []
        self._token = 0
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
        # P99: reception quality (Dire Wolf ports), hidden without samples
        self._rx_var = tk.StringVar(self, value='')
        self._rx_box = ttk.Frame(self)
        self._rx_box.columnconfigure(0, weight=1)
        ttk.Label(self._rx_box, textvariable=self._rx_var, wraplength=WRAP - SPARK_W - 16, justify='left').grid(
            row=0, column=0, sticky='w')
        self._spark = tk.Canvas(self._rx_box, width=SPARK_W, height=SPARK_H, highlightthickness=1,
                                highlightbackground='#a0a0a0', background='white')
        self._spark.grid(row=0, column=1, sticky='e', padx=(8, 0))
        self._spark_tip = ''            # the time range of the line (tooltip)
        Tooltip(self._spark, lambda: self._spark_tip)

    # ------------------------------------------------------------------ public
    def show(self, call: str):
        """ the selected entry: read its records in the background """
        self._token += 1
        token = self._token
        self._records = []
        self._fill(None)
        self._port_box.configure(values=[])
        self._port_var.set('')
        if not call:
            self._empty_var.set('')
            return
        self._empty_var.set('')
        try:
            sent = self._read(call, lambda ok, _error, records: self._answer(token, records if ok else None))
        except Exception as ex:     # noqa: no core: shown as "not available"
            logger.warning(f'peer_params view: not asked: {ex!r}')
            sent = 0
        if not sent:
            self._empty_var.set(pv.empty_text(self._lang, available=False))

    # ------------------------------------------------------------------ internal
    def _answer(self, token, records):
        if token != self._token or not self.winfo_exists():
            return                      # a newer selection took over
        if records is None:
            self._empty_var.set(pv.empty_text(self._lang, available=False))
            return
        self._records = list(records)
        ports = pv.ports(self._records)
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
        self._fill_rx(rec)
        if rec is None:
            self._info_var.set('')
            return
        for row in pv.table_rows(rec, self._lang, fmt_time):
            self._tree.insert('', 'end', values=row)
        self._info_var.set(pv.info_line(rec, self._lang, fmt_time))

    def _fill_rx(self, rec):
        """ P99: the reception line and the level over time of the chosen port; hidden without samples """
        text = rxv.line(rec, lambda key: get_strTab(key, self._lang))
        points = rxv.series(rec)
        self._spark.delete('all')
        if not text:
            self._rx_var.set('')
            self._rx_box.grid_remove()
            return
        self._rx_var.set(text)
        line = rxv.spark_points(points, SPARK_W, SPARK_H)
        if line:
            self._spark.create_line(*line, fill='#2e6da4', width=1.5, tags=('rx_level',))
            self._spark.create_text(3, 2, anchor='nw', text=str(max(v for _t, v in points)), font='TkSmallCaptionFont',
                                    fill='#606060', tags=('rx_scale',))
            self._spark.create_text(3, SPARK_H - 2, anchor='sw', text=str(min(v for _t, v in points)),
                                    font='TkSmallCaptionFont', fill='#606060', tags=('rx_scale',))
        self._spark_tip = f'{fmt_time(points[0][0])} – {fmt_time(points[-1][0])}' if points else ''
        self._rx_box.grid(row=3, column=0, columnspan=3, sticky='we', pady=(4, 0))
