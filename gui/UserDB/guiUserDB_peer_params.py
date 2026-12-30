"""
User DB window, tab "Stations": frame "Learned link parameters" (U7-6, KOORDINATION>USERDB-52;
AX25_GEGENSTATION_PARAMETER.md 6 "station info"). Read only.

The records come from the slow query userdb.peer_params (a DB read in the core's worker, R56): its answer
reaches the Tk thread through core_query_then. A newer selection makes an older answer obsolete. Texts and rows: UserDB/peer_params_view.py (Tk-free).
PRIO 99 (DW_EMPFANGSGUETE 7): below the table the reception quality of the chosen port - level median (range), n
and the FX.25 share in one line, the level over time as a small line (gui/UserDB/peer_rx_view.py, Tk-free); only
when the record has reception samples (a Dire Wolf port).
PRIO 99 c: below it the hint "MD2ABC sends FX.25 / IL2P, own transmit is off" with a button that opens the setting
of the port (gui/settings/port_open.py) - PoPT never switches it. The live summary (ext.rx_quality, query_async)
and the port's own FEC transmit (ext.rx_own_fec, slow, once per port) come without waiting; unknown: no hint.
PRIO 162 S4: beside the line a switch "Hours | Days" - days shows up to 90 day values the MH keeps (mh.rxq,
query_async, once per call and port) as the median line with the band min..max; the switch only when there are
day values.
"""
import tkinter as tk
from datetime import date, datetime
from tkinter import ttk

from cfg.logger_config import logger
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
import UserDB.peer_params_view as pv      # pure (IMPORT_PURE), named by its module
from gui.UserDB import peer_rx_view as rxv
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

COLUMNS = ('param', 'value', 'range', 'level', 'n', 'last')
COLUMN_KEYS = ('pp_col_param', 'pp_col_value', 'pp_col_range', 'pp_col_level', 'pp_col_n', 'pp_col_last')
COLUMN_WIDTHS = (110, 170, 140, 100, 60, 140)
WRAP = 760
SPARK_W, SPARK_H = 240, 34      # the time course of the receive level (P99)
SPAN_W = 100                    # P162 S4: room of the switch Hours | Days - the line's text gives it up (no wider)


def fmt_time(epoch) -> str:
    try:
        return date_fmt.de_str(datetime.fromtimestamp(int(epoch)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def _fmt_day(ordinal) -> str:
    try:
        return date_fmt.strftime('%d.%m.%y', date.fromordinal(int(ordinal)))
    except (TypeError, ValueError, OverflowError):
        return ''


class GuiPeerParams(ttk.LabelFrame):
    def __init__(self, parent, read, lang: int, learning_on=lambda: True, ask_live=None, ask_own=None,
                 open_setting=None, ask_days=None):
        """ read(call, done) -> job id, 0 if not sent; done(ok, error, records or None) in the Tk thread
            (gui/guiMain/ui_access.core_query_then); learning_on() -> the switch db_maint_cfg.peer_params.
            P99 c (all three or the hint is not shown): ask_live(call, port, done) -> ticket (ext.rx_quality),
            ask_own(port, done) -> job (ext.rx_own_fec), open_setting(port, field).
            P162 S4: ask_days(call, port, done) -> ticket (mh.rxq); without it no switch """
        ttk.LabelFrame.__init__(self, parent, text=get_strTab('pp_frame', lang), padding=(8, 4))
        self._read = read
        self._lang = lang
        self._learning_on = learning_on
        self._ask_live, self._ask_own, self._open_setting = ask_live, ask_own, open_setting
        self._ask_days = ask_days
        self._days = {}                 # (call, port) -> day rows of mh.rxq ([] none), asked once (P162 S4)
        self._rec_rx = None             # the record the reception box shows
        self._call = ''
        self._rec = None
        self._live = None               # the live summary of the shown port (P99 c)
        self._own = {}                  # port -> ext.rx_own_fec answer, asked once per port
        self._hint_field = ''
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
        self._rx_label = ttk.Label(self._rx_box, textvariable=self._rx_var, wraplength=WRAP - SPARK_W - 16,
                                   justify='left')
        self._rx_label.grid(row=0, column=0, sticky='w')
        self._spark = tk.Canvas(self._rx_box, width=SPARK_W, height=SPARK_H, highlightthickness=1,
                                highlightbackground='#a0a0a0', background='white')
        self._spark.grid(row=0, column=1, sticky='e', padx=(8, 0))
        self._spark_tip = ''            # the time range of the line (tooltip)
        Tooltip(self._spark, lambda: self._spark_tip)
        # P162 S4: Hours (the minute values above) | Days (mh.rxq), stacked right of the line - only with day values
        self._span_var = tk.StringVar(self, value='hours')
        self._span_box = ttk.Frame(self._rx_box)
        for row, (value, key) in enumerate((('hours', 'pp_rx_hours'), ('days', 'pp_rx_days'))):
            ttk.Radiobutton(self._span_box, text=get_strTab(key, lang), value=value, variable=self._span_var,
                            command=self._draw_rx).grid(row=row, column=0, sticky='w')
        # P99 c: the FX.25 / IL2P hint with the button to the setting, hidden without a hint
        self._hint_var = tk.StringVar(self, value='')
        self._hint_box = ttk.Frame(self)
        self._hint_box.columnconfigure(0, weight=1)
        ttk.Label(self._hint_box, textvariable=self._hint_var, wraplength=WRAP - 180, justify='left',
                  foreground='#a05a00').grid(row=0, column=0, sticky='w')
        self._hint_btn = ttk.Button(self._hint_box, text=get_strTab('dw_rxq_btn_setting', lang),
                                    command=self._open_hint)
        self._hint_btn.grid(row=0, column=1, sticky='e', padx=(8, 0))

    # ------------------------------------------------------------------ public
    def show(self, call: str):
        """ the selected entry: read its records in the background """
        self._token += 1
        token = self._token
        self._call = str(call or '')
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
        self._ask_hint(rec)
        if rec is None:
            self._info_var.set('')
            return
        for row in pv.table_rows(rec, self._lang, fmt_time):
            self._tree.insert('', 'end', values=row)
        self._info_var.set(pv.info_line(rec, self._lang, fmt_time))

    def _fill_rx(self, rec):
        """ P99: the reception line and the level over time of the chosen port; hidden without samples.
            P162 S4: the day values of the port asked once (the switch comes with them) """
        self._rec_rx = rec
        self._ask_day_values(rec)
        self._draw_rx()

    def _key_of(self, rec):
        return (self._call, rec.get('port')) if isinstance(rec, dict) and self._call else None

    def _ask_day_values(self, rec):
        key = self._key_of(rec)
        if key is None or self._ask_days is None or key in self._days:
            return
        self._days[key] = []            # asked: no second ask while it runs
        token = self._token

        def done(ok, _error='', value=None):
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            self._days[key] = rxv.day_rows(value) if ok else []
            if token == self._token and self._key_of(self._rec_rx) == key:
                self._draw_rx()
        try:
            port = int(key[1])
            if not self._ask_days(key[0], port, done):
                self._days.pop(key, None)       # not sent (busy, no client): asked again with the next show
        except Exception as ex:     # noqa: BLE001 - no core / no port: no day values, the view as before
            logger.debug(f'peer_params view: day values not asked: {ex!r}')
            self._days.pop(key, None)

    def _draw_rx(self):
        rec = self._rec_rx
        days = self._days.get(self._key_of(rec)) or []
        text = rxv.line(rec, lambda key: get_strTab(key, self._lang))
        self._spark.delete('all')
        if not text and not days:
            self._rx_var.set('')
            self._rx_box.grid_remove()
            return
        if days:
            self._span_box.grid(row=0, column=2, sticky='ns', padx=(6, 0))
            self._rx_label.configure(wraplength=WRAP - SPARK_W - 16 - SPAN_W)
        else:
            self._span_box.grid_remove()
            self._rx_label.configure(wraplength=WRAP - SPARK_W - 16)
        if days and (self._span_var.get() == 'days' or not text):
            self._rx_var.set(text or rxv.day_tip(days, _fmt_day))
            self._draw_days(days)
        else:
            self._rx_var.set(text)
            self._draw_hours(rxv.series(rec))
        self._rx_box.grid(row=3, column=0, columnspan=3, sticky='we', pady=(4, 0))

    def _draw_days(self, rows):
        line, band = rxv.band_points(rows, SPARK_W, SPARK_H)
        if band:
            self._spark.create_polygon(*band, fill='#c9dcef', outline='', tags=('rx_band',))
        if line:
            self._spark.create_line(*line, fill='#2e6da4', width=1.5, tags=('rx_days',))
            self._scale(max(r[3] for r in rows), min(r[2] for r in rows))
        self._spark_tip = rxv.day_tip(rows, _fmt_day)

    def _scale(self, top, bottom):
        self._spark.create_text(3, 2, anchor='nw', text=str(top), font='TkSmallCaptionFont', fill='#606060',
                                tags=('rx_scale',))
        self._spark.create_text(3, SPARK_H - 2, anchor='sw', text=str(bottom), font='TkSmallCaptionFont',
                                fill='#606060', tags=('rx_scale',))

    def _draw_hours(self, points):
        line = rxv.spark_points(points, SPARK_W, SPARK_H)
        if line:
            self._spark.create_line(*line, fill='#2e6da4', width=1.5, tags=('rx_level',))
            self._scale(max(v for _t, v in points), min(v for _t, v in points))
        self._spark_tip = f'{fmt_time(points[0][0])} – {fmt_time(points[-1][0])}' if points else ''

    # ------------------------------------------------------------------ P99 c: FX.25 / IL2P hint
    def _hint_on(self) -> bool:
        return all(callable(f) for f in (self._ask_live, self._ask_own, self._open_setting))

    def _ask_hint(self, rec):
        """ a port with reception samples: its live summary and (once) its own FEC transmit, both without waiting """
        self._rec, self._live = rec, None
        self._show_hint()
        if rec is None or not self._hint_on() or rxv.summary_of(rec) is None:
            return
        port, call, token = rec.get('port'), self._call, self._token

        def live(ok, _error='', value=None):
            if token == self._token and self._rec is rec and ok:
                self._live = value
                self._show_hint()

        def own(ok, _error='', value=None):
            if ok and isinstance(value, dict):
                self._own[port] = value
            elif self._own.get(port) is None:
                self._own.pop(port, None)       # NETMAP-LEER (R73): no answer - asked again at the next show
            if token == self._token and self._rec is rec:
                self._show_hint()
        try:
            self._ask_live(call, port, live)
            if port not in self._own:
                self._own[port] = None          # asked: once per port
                if not self._ask_own(port, own):
                    self._own.pop(port, None)
        except Exception as ex:     # noqa: BLE001 - no core: no hint
            logger.warning(f'peer_params view: reception hint not asked: {ex!r}')

    def _alive(self) -> bool:
        """ the view still shown - an answer after the window closed draws nothing (KOORDINATION>USERDB-142) """
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def _show_hint(self):
        if not self._alive():
            return
        rec = self._rec
        found = [] if rec is None else rxv.hints(rxv.merged(self._live, rec), self._own.get(rec.get('port')))
        if not found:
            self._hint_field = ''
            self._hint_var.set('')
            self._hint_box.grid_remove()
            return
        self._hint_field = found[0][0]
        self._hint_var.set('\n'.join(get_strTab(key, self._lang).format(self._call) for _field, key in found))
        self._hint_box.grid(row=4, column=0, columnspan=3, sticky='we', pady=(4, 0))

    def _open_hint(self):
        """ opens the setting of the port with the field in sight - never switches it """
        if self._rec is not None and self._hint_field and callable(self._open_setting):
            self._open_setting(self._rec.get('port'), self._hint_field)
