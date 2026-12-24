"""
    PoPT - APRS monitor: the tables (packets, stations, objects, WX, messages, bulletins) on the common
    MonTable, and the filter bar (PRIO 23 G3b, SKIZZE_APRS_GUI §3.2/3.3). Replaces the six
    guiAPRSmon_*_Tab classes with one definition each; IGate/Digi tabs stay (DEV-GUI contract).

    The row builders (row_*) are plain functions: entry dict -> (values, key, symbol), values as raw
    numbers/datetimes so the table sorts them as such.
"""
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_mon_filter import PACK_TYPES, SOURCES, APRSMonFilter, normalize_mon_filter_cfg, pack_type
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.aprs.guiAPRS_Monitor import detail_model, telem_model
from gui.aprs.guiAPRS_Monitor.mon_table import Col, MonTable
from gui.routing.common import is_dark, palette, theme_background

FILTER_CFG_KEY = 'gui_aprs_mon_filter'


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def _dist(ent):
    try:
        return float(ent.get('distance', -1))
    except (TypeError, ValueError):
        return -1.0


def _time(ent):
    value = ent.get('rx_time')
    return value if isinstance(value, datetime) else None


def _path(ent):
    return '>'.join(str(p) for p in (ent.get('path') or []))


def pack_text(pack: dict) -> str:
    return str(pack.get('text') or pack.get('comment') or pack.get('status') or pack.get('message_text') or '')


# ---------------------------------------------------------------------- columns + rows
COLS_PACKETS = [Col('from', 'aprs_mon_c_from', 85), Col('to', 'aprs_mon_c_to', 80),
                Col('port', 'Port', 50), Col('typ', 'aprs_mon_c_type', 60), Col('path', 'aprs_mon_c_path', 180),
                Col('loc', 'Locator', 70), Col('dist', 'km', 50, kind='num', anchor='e'),
                Col('rx_time', 'aprs_mon_c_time', 75, kind='time'),
                Col('comment', 'aprs_mon_c_text', 200, stretch=True), Col('raw', 'RAW', 200, stretch=True)]


def row_packet(pack: dict):
    values = [pack.get('from', ''), pack.get('to', ''), str(pack.get('port_id', '')),
              _tr(f'aprs_mon_t_{pack_type(pack)}'), _path(pack), pack.get('locator', ''), _dist(pack), _time(pack),
              pack_text(pack), pack.get('raw', '')]
    return values, None, (pack.get('symbol_table', ''), pack.get('symbol', ''))


COLS_NODES = [Col('node_id', 'ID', 85), Col('port', 'Port', 50), Col('via', 'VIA', 80),
              Col('path', 'aprs_mon_c_path', 140, stretch=True), Col('loc', 'Locator', 70),
              Col('dist', 'km', 50, kind='num', anchor='e'), Col('m_cap', 'aprs_mon_c_msg_cap', 60),
              Col('rx_time', 'aprs_mon_c_time', 75, kind='time')]


def row_node(ent: dict):
    node_id = ent.get('node_id', '')
    values = [node_id, str(ent.get('port_id', '')), ent.get('via', ''), _path(ent), ent.get('locator', ''),
              _dist(ent), _tr('aprs_mon_yes') if ent.get('message_capable') else '', _time(ent)]
    return values, node_id, tuple(ent.get('symbol', ('', ''))) if ent.get('symbol') else None


COLS_OBJECTS = [Col('node_id', 'ID', 90), Col('via', 'aprs_mon_c_reporter', 85), Col('port', 'Port', 50),
                Col('loc', 'Locator', 70), Col('dist', 'km', 50, kind='num', anchor='e'),
                Col('rx_time', 'aprs_mon_c_time', 75, kind='time'),
                Col('comment', 'aprs_mon_c_text', 200, stretch=True)]


def row_object(ent: dict):
    node_id = ent.get('node_id', '')
    values = [node_id, ent.get('reporter', ''), str(ent.get('port_id', '')), ent.get('locator', ''), _dist(ent),
              _time(ent), ent.get('comment', '')]
    return values, node_id, tuple(ent.get('symbol', ('', ''))) if ent.get('symbol') else None


COLS_WX = [Col('node_id', 'ID', 85), Col('port', 'Port', 50), Col('via', 'VIA', 80), Col('loc', 'Locator', 70),
           Col('dist', 'km', 50, kind='num', anchor='e'), Col('rx_time', 'aprs_mon_c_time', 75, kind='time'),
           Col('comment', 'aprs_mon_c_wx', 250, stretch=True)]


def row_wx(pack: dict):
    data = ' - '.join(f'{k}: {v}' for k, v in (pack.get('weather') or {}).items())
    call = pack.get('from', '')
    values = [call, str(pack.get('port_id', '')), pack.get('via', ''), pack.get('locator', ''), _dist(pack),
              _time(pack), data]
    return values, call, None


COLS_MSG = [Col('node_id', 'aprs_mon_c_from', 85), Col('to', 'aprs_mon_c_to', 85), Col('port', 'Port', 50),
            Col('via', 'VIA', 80), Col('path', 'aprs_mon_c_path', 140), Col('loc', 'Locator', 70),
            Col('dist', 'km', 50, kind='num', anchor='e'), Col('rx_time', 'aprs_mon_c_time', 75, kind='time'),
            Col('comment', 'aprs_mon_c_text', 200, stretch=True)]


def row_msg(pack: dict):
    text = pack.get('message_text', '')
    if not text and pack.get('response'):
        text = f"{pack.get('response', '')} {pack.get('msgNo', '')}"
    values = [pack.get('from', ''), pack.get('addresse') or pack.get('to', ''), str(pack.get('port_id', '')),
              pack.get('via', ''), _path(pack), pack.get('locator', ''), _dist(pack), _time(pack), text]
    return values, None, None


COLS_BULLETIN = [Col('node_id', 'aprs_mon_c_from', 85), Col('to', 'aprs_mon_c_bln', 60),
                 Col('port', 'Port', 50), Col('via', 'VIA', 80), Col('path', 'aprs_mon_c_path', 140),
                 Col('loc', 'Locator', 70), Col('dist', 'km', 50, kind='num', anchor='e'),
                 Col('rx_time', 'aprs_mon_c_time', 75, kind='time'),
                 Col('comment', 'aprs_mon_c_text', 200, stretch=True)]


def row_bulletin(pack: dict):
    values = [pack.get('from', ''), pack.get('msgNo', ''), str(pack.get('port_id', '')), pack.get('via', ''),
              _path(pack), pack.get('locator', ''), _dist(pack), _time(pack), pack.get('message_text', '')]
    return values, None, None


# table id -> (columns, keyed, check_type, row builder, tab title key)
TABLES = {
    'nodes':    (COLS_NODES, True, False, row_node, 'aprs_mon_tab_nodes'),
    'objects':  (COLS_OBJECTS, True, False, row_object, 'aprs_mon_tab_objects'),
    'wx':       (COLS_WX, True, True, row_wx, 'aprs_mon_tab_wx'),
    'msg':      (COLS_MSG, False, True, row_msg, 'aprs_mon_tab_msg'),
    'bulletin': (COLS_BULLETIN, False, True, row_bulletin, 'aprs_mon_tab_bulletin'),
    'packets':  (COLS_PACKETS, False, True, row_packet, 'aprs_mon_tab_packets'),
}


def make_table(master, table_id, icons=None, max_rows=10000):
    cols, keyed, check_type, _row, _title = TABLES[table_id]
    table = MonTable(master, cols, keyed=keyed, max_rows=max_rows, icons=icons, check_type=check_type)
    table.table_id = table_id
    return table


def table_add(table, entry: dict, symbol=None):
    """ entry (packet / node tab / object tab entry) -> row; the entry itself is the filter input """
    values, key, sym = TABLES[table.table_id][3](entry)
    return table.add(values, entry, key=key, symbol=symbol or sym)


def load_filter_cfg(owner) -> dict:
    """ the monitor filter from the GUI's own config (gui_main_parm over the config mirror of owner's main window) """
    from gui.aprs import aprs_ui
    return normalize_mon_filter_cfg(aprs_ui.cfg(owner).get_guiPARM_main_param_by_key(FILTER_CFG_KEY))


def save_filter_cfg(owner, cfg: dict):
    """ the GUI's own config, never sent to the core (Fern-GUI S2: ui_access.gui_cfg_merge, only a key the
    area already has, as before) """
    from gui.aprs import aprs_ui
    from gui.guiMain import ui_access
    ui_access.gui_cfg_merge(aprs_ui.main_gui(owner), 'gui_main_parm', {FILTER_CFG_KEY: dict(cfg)})


# ---------------------------------------------------------------------- filter bar
class MonFilterBar(ttk.Frame):
    """ one filter for the tables and the text monitor; on_apply(APRSMonFilter), on_pause(bool) """

    def __init__(self, master, cfg: dict, ports: list, on_apply, on_pause=None):
        super().__init__(master)
        self._on_apply = on_apply
        self._on_pause = on_pause
        self.paused = False
        cfg = normalize_mon_filter_cfg(cfg)
        # GUI>APRS-7 #2: three short rows (fits 800 px); buttons are packed first on the right so they
        # stay visible when the window gets narrower still
        row1 = ttk.Frame(self)
        row1.pack(side=tk.TOP, fill=tk.X)
        row2 = ttk.Frame(self)
        row2.pack(side=tk.TOP, fill=tk.X)
        row3 = ttk.Frame(self)
        row3.pack(side=tk.TOP, fill=tk.X)
        self.calls_var = tk.StringVar(self, value=cfg['calls'])
        self.digi_var = tk.StringVar(self, value=cfg['digi'])
        self.text_var = tk.StringVar(self, value=cfg['text'])
        self.port_var = tk.StringVar(self, value=cfg['port'])
        self.source_var = tk.StringVar(self, value=cfg['source'])
        self.regex_var = tk.BooleanVar(self, value=cfg['regex'])
        self.tables_var = tk.BooleanVar(self, value=cfg['tables'])
        self.monitor_var = tk.BooleanVar(self, value=cfg['monitor'])
        self.type_vars = {t: tk.BooleanVar(self, value=t in cfg['types']) for t in PACK_TYPES}
        # row 1: buttons (right), calls, port (GUI>APRS-14: source moved to row 2, fits 800 px with DejaVu)
        self.pause_btn = ttk.Button(row1, text=_tr('aprs_mon_pause'), command=self.toggle_pause)
        self.pause_btn.pack(side=tk.RIGHT, padx=(4, 2))
        ttk.Button(row1, text=_tr('aprs_mon_f_reset'), command=self.reset).pack(side=tk.RIGHT, padx=2)
        ttk.Button(row1, text=_tr('aprs_mon_f_apply'), command=self.apply).pack(side=tk.RIGHT, padx=2)
        ttk.Label(row1, text=_tr('aprs_mon_f_calls')).pack(side=tk.LEFT, padx=(4, 2))
        calls = ttk.Entry(row1, textvariable=self.calls_var, width=16)
        calls.pack(side=tk.LEFT)
        ttk.Label(row1, text='Port').pack(side=tk.LEFT, padx=(10, 2))
        port_box = ttk.Combobox(row1, textvariable=self.port_var, width=6, state='readonly',
                                values=[''] + [APRS_INET_PORT_ID] + [str(p) for p in ports])
        port_box.pack(side=tk.LEFT)
        port_box.bind('<<ComboboxSelected>>', lambda _e: self.apply())
        # row 2: packet types, source
        ttk.Label(row2, text=_tr('aprs_mon_f_type')).pack(side=tk.LEFT, padx=(4, 2))
        for typ in PACK_TYPES:
            ttk.Checkbutton(row2, text=_tr(f'aprs_mon_t_{typ}'), variable=self.type_vars[typ],
                            command=self.apply).pack(side=tk.LEFT)
        ttk.Label(row2, text=_tr('aprs_mon_f_source')).pack(side=tk.LEFT, padx=(10, 2))
        for src in SOURCES:
            ttk.Radiobutton(row2, text=_tr(f'aprs_mon_src_{src}'), value=src, variable=self.source_var,
                            command=self.apply).pack(side=tk.LEFT)
        # row 3: where the filter applies (right), digi, text, regex
        ttk.Checkbutton(row3, text=_tr('aprs_mon_f_monitor'), variable=self.monitor_var,
                        command=self.apply).pack(side=tk.RIGHT, padx=(0, 2))
        ttk.Checkbutton(row3, text=_tr('aprs_mon_f_tables'), variable=self.tables_var,
                        command=self.apply).pack(side=tk.RIGHT)
        ttk.Label(row3, text=_tr('aprs_mon_f_where')).pack(side=tk.RIGHT, padx=(8, 2))
        ttk.Label(row3, text=_tr('aprs_mon_f_digi')).pack(side=tk.LEFT, padx=(4, 2))
        digi = ttk.Entry(row3, textvariable=self.digi_var, width=10)
        digi.pack(side=tk.LEFT)
        ttk.Label(row3, text=_tr('aprs_mon_f_text')).pack(side=tk.LEFT, padx=(10, 2))
        text = ttk.Entry(row3, textvariable=self.text_var, width=14)
        text.pack(side=tk.LEFT)
        ttk.Checkbutton(row3, text='Regex', variable=self.regex_var, command=self.apply).pack(side=tk.LEFT, padx=2)
        self.status_var = tk.StringVar(self, value='')
        ttk.Label(row2, textvariable=self.status_var).pack(side=tk.RIGHT, padx=4)
        for entry in (calls, digi, text):
            entry.bind('<Return>', lambda _e: self.apply())
        self.filter = APRSMonFilter(cfg)

    def get_cfg(self) -> dict:
        return normalize_mon_filter_cfg({
            'calls': self.calls_var.get(), 'types': [t for t, v in self.type_vars.items() if v.get()],
            'source': self.source_var.get(), 'port': self.port_var.get(), 'digi': self.digi_var.get(),
            'text': self.text_var.get(), 'regex': self.regex_var.get(), 'tables': self.tables_var.get(),
            'monitor': self.monitor_var.get()})

    def set_cfg(self, cfg: dict):
        cfg = normalize_mon_filter_cfg(cfg)
        self.calls_var.set(cfg['calls'])
        self.digi_var.set(cfg['digi'])
        self.text_var.set(cfg['text'])
        self.port_var.set(cfg['port'])
        self.source_var.set(cfg['source'])
        self.regex_var.set(cfg['regex'])
        self.tables_var.set(cfg['tables'])
        self.monitor_var.set(cfg['monitor'])
        for typ, var in self.type_vars.items():
            var.set(typ in cfg['types'])

    def apply(self):
        self.filter = APRSMonFilter(self.get_cfg())
        self.status_var.set(_tr(f'aprs_mon_f_err_{self.filter.error}') if self.filter.error else '')
        self._on_apply(self.filter)

    def reset(self):
        self.set_cfg({})
        self.apply()

    def filter_call(self, call: str):
        """ row menu 'filter on this station' """
        self.calls_var.set(str(call or '').strip())
        self.apply()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_btn.configure(text=_tr('aprs_mon_resume' if self.paused else 'aprs_mon_pause'))
        if self._on_pause:
            self._on_pause(self.paused)


# ---------------------------------------------------------------------- details (G4)
class MonDetailFrame(ttk.Frame):
    """ one packet in detail (SKIZZE_APRS_GUI §3.4); the data comes from detail_model (Tk-free).
    get_buffer() -> RX buffer (read), get_decisions(raw) -> {'igate': [...], 'digi': [...]},
    on_filter_call(call) """

    def __init__(self, master, get_buffer, get_decisions, on_filter_call=None, get_telemetry=None):
        super().__init__(master)
        self._get_buffer = get_buffer
        self._get_telemetry = get_telemetry      # -> TelemetryStore or None (PRIO 37 T2)
        self._get_decisions = get_decisions
        self._on_filter_call = on_filter_call
        self.pack_data = None
        self.show_fields = False
        bar = ttk.Frame(self)
        bar.pack(side=tk.BOTTOM, fill=tk.X, pady=2)
        ttk.Button(bar, text=_tr('aprs_mon_m_copy_raw'), command=self.copy_raw).pack(side=tk.LEFT, padx=2)
        self.fields_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=_tr('aprs_det_all_fields'), variable=self.fields_var,
                        command=self._fields_toggled).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text=_tr('aprs_det_station'), command=self._filter_station).pack(side=tk.LEFT, padx=2)
        self.text = tk.Text(self, wrap='word', height=12, borderwidth=0, highlightthickness=0,
                            tabs=('9c',))      # one tab stop: values in one column (proportional labels)
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._theme()
        self.show(None)

    def _theme(self):
        dark = is_dark(self)
        colors = palette(self)
        bg = theme_background(self) or ('#333333' if dark else '#ffffff')
        fg = '#d0d0d0' if dark else '#202020'
        self.text.configure(background=bg, foreground=fg, insertbackground=fg)
        self.text.tag_configure('label', font=('TkDefaultFont', 9, 'bold'))
        self.text.tag_configure('head', foreground=colors['static'])
        self.text.tag_configure('path', foreground=colors['wait'])
        self.text.tag_configure('info', foreground=fg)
        self.text.tag_configure('sent', foreground=colors['up'])
        self.text.tag_configure('notsent', foreground=colors['off'])
        self.text.tag_configure('dim', foreground=colors['off'])

    def show(self, pack):
        """ pack: a packet dict (or None) """
        self.pack_data = pack if isinstance(pack, dict) else None
        text = self.text
        text.configure(state='normal')
        text.delete('1.0', tk.END)
        if not self.pack_data:
            text.insert(tk.END, _tr('aprs_det_select'), 'dim')
            text.configure(state='disabled')
            return
        pack = self.pack_data
        raw = str(pack.get('raw', '') or '')
        head, path, info = detail_model.split_raw(raw)
        text.insert(tk.END, 'RAW\t', 'label')
        if path or info:
            text.insert(tk.END, head, 'head')
            if path:
                text.insert(tk.END, ',' + ','.join(path), 'path')
            text.insert(tk.END, ':', 'dim')
            text.insert(tk.END, info, 'info')
        else:
            text.insert(tk.END, raw, 'info')
        text.insert(tk.END, '\n\n')
        decisions = {}
        try:
            decisions = self._get_decisions(raw) if raw else {}
        except Exception:   # noqa: BLE001 - display aid
            decisions = {}
        sent_lines = {t for _p, sent, t in detail_model.decision_lines(decisions, _tr) if sent}
        for label, value in detail_model.detail_rows(pack, self._get_buffer(), decisions, _tr):
            text.insert(tk.END, f'{label}\t', 'label')
            tag = ()
            if label in ('IGate', 'Digi'):
                tag = 'sent' if value in sent_lines else 'notsent'
            text.insert(tk.END, f'{value}\n', tag)
        telem_rows = self._telem_rows(pack)
        if telem_rows:
            text.insert(tk.END, '\n')
            for label, value in telem_rows:
                text.insert(tk.END, f'{label}\t', 'label')
                text.insert(tk.END, f'{value}\n')
        if self.fields_var.get():
            text.insert(tk.END, '\n')
            for key, value in detail_model.fields(pack):
                text.insert(tk.END, f'{key:<18} ', 'dim')
                text.insert(tk.END, f'{value}\n')
        text.configure(state='disabled')

    def _telem_rows(self, pack):
        """ T# report: channels converted with the station's definition; PARM/UNIT/...: for which station """
        try:
            store = self._get_telemetry() if self._get_telemetry else None
        except Exception:   # noqa: BLE001 - display aid
            store = None
        if store is None:
            definition_of = lambda _call: None      # noqa: E731 - raw values, A1..A5
        else:
            definition_of = store.definition
        return telem_model.detail_rows(pack, definition_of, _tr)

    def _fields_toggled(self):
        self.show(self.pack_data)

    def copy_raw(self):
        raw = (self.pack_data or {}).get('raw', '')
        if raw:
            self.clipboard_clear()
            self.clipboard_append(raw)

    def _filter_station(self):
        call = (self.pack_data or {}).get('from', '')
        if call and self._on_filter_call:
            self._on_filter_call(call)

    def content(self) -> str:
        """ shown text (tests) """
        return self.text.get('1.0', tk.END)
