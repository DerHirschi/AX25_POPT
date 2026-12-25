"""
Tab Monitor: mithören, was die Gegenstation auf einem ihrer Ports hört und sendet (Remote-Monitor, OPT 0-19).

Jedes mitgehörte Paket läuft ein zweites Mal über diesen Link. Deshalb stehen Filter und Sammeln
gleich neben dem Start-Knopf, und die Kopfzeile sagt, was der Monitor gerade kostet.

Daten: Der Kern puffert die Remote-Monitor-Pakete je Verbindung (prp/prp_mon_ring.py); das Fenster holt sie
über prp.mon_text (R62: mit dem Monitortext, im Kern gerendert und ohne PRP-Login-/Admin-Inhalte) und reicht
die neuen per add_packet() herein.
Steuerung: PRP-State-Update (OPT 26) wie im alten Remote-Monitor-Fenster.
"""
import datetime
import time
import tkinter as tk
from tkinter import ttk

from cfg.constant import PARAM_MAX_MON_LEN, PARAM_MAX_MON_TREE_ITEMS, ENCODINGS
from cfg.logger_config import logger
from fnc.mon_decode import payload_text
from fnc.str_fnc import tk_filter_bad_chars
from prp.prp_const import PRP_OPT_STATE_UPDATE

from .common import TabBase, wrap_to_width
from .theme import tr, palette, style_text, fmt_age
from . import row_menu as rmenu

HISTORY_ON_SWITCH = 400          # so viele gepufferte Pakete beim Stationswechsel anzeigen
BATCH_MODES = ('auto', 'on', 'off')
BATCH_WAIT_RANGE = (30, 120)
PORT_RANGE = (0, 19)

COLUMNS = (
    # key       Überschrift          Breite  Anker
    ('dir',   'prpa_mon_col_dir',    36,  'center'),
    ('time',  'prpa_mon_col_time',   70,  'w'),
    ('port',  'prpa_mon_col_port',   40,  'center'),
    ('from',  'prpa_mon_col_from',   90,  'w'),
    ('to',    'prpa_mon_col_to',     90,  'w'),
    ('via',   'prpa_mon_col_via',   110,  'w'),
    ('ctl',   'prpa_mon_col_ctl',    55,  'center'),
    ('pid',   'prpa_mon_col_pid',    80,  'center'),
    ('size',  'prpa_mon_col_size',   55,  'e'),
    ('data',  'prpa_mon_col_data',  420,  'w'),
)


def calls_from_text(text):
    """ 'db0abc  dl1xyz-2' -> ['DB0ABC', 'DL1XYZ-2'] """
    return [part.upper() for part in str(text or '').replace(',', ' ').split() if part]


def tree_row(pack: dict, encoding: str = 'Auto'):
    """ Werte einer Zeile der Paketliste. Text über dieselbe Rückfallkette wie der Hauptmonitor
        (fnc/mon_decode: gewählte Kodierung, UTF-8, CP437/Latin-1; Binärdaten als '<BIN> n Bytes'). """
    via = '>'.join(f"{call}{'*' if c_bit else ''}" for call, c_bit in pack.get('via_calls_str_c_bit', []))
    payload = pack.get('payload', b'') or b''
    text, _label = payload_text(payload, encoding)
    text = text.replace('\r', ' ').replace('\n', ' ')
    rx_time = pack.get('rx_time')
    stamp = rx_time.strftime('%H:%M:%S') if isinstance(rx_time, datetime.datetime) else ''
    row = ('TX' if pack.get('tx', False) else 'RX', stamp, pack.get('port', ''), pack.get('from_call_str', ''), pack.get('to_call_str', ''), via,
           pack.get('ctl_flag', ''), pack.get('pid_flag', ''), len(payload), text[:200])
    return [tk_filter_bad_chars(v) if isinstance(v, str) else v for v in row]


def masked_note(pack) -> str:
    """ R62 KANN (SECURITY>PRP-55): the core masked this frame (prp_masked) - a PRP login/admin frame or, on a
    connection that carried PRP, a payload that is not clean PRP (up to 1 h, fail closed). Said in the text, so no one
    takes the empty frame for a fault. """
    if not isinstance(pack, dict) or not pack.get('prp_masked'):
        return ''
    return f"   └─▶ [{tr('prpa_mon_masked')}]\n"

class MonitorTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self._uid = None
        self._count = 0
        self._bytes = 0
        self._last_rx = 0.0
        self._expect = None          # ('start'|'stop'|'filter', ts) bis die Gegenstation quittiert
        self._pal = palette(self)

        self._port_var = tk.StringVar(self, value='0')
        self._incl_var = tk.StringVar(self)
        self._excl_var = tk.StringVar(self)
        self._batch_labels = {
            'auto': tr('prpa_mon_batch_auto'), 'on': tr('prpa_mon_batch_on'), 'off': tr('prpa_mon_batch_off')}
        self._batch_var = tk.StringVar(self, value=self._batch_labels['auto'])
        self._wait_var = tk.StringVar(self, value='60')
        self._aprs_var = tk.BooleanVar(self, value=True)
        self._nr_var = tk.BooleanVar(self, value=True)
        self._hex_var = tk.BooleanVar(self, value=False)
        self._enc_var = tk.StringVar(self, value='Auto')
        self._follow_var = tk.BooleanVar(self, value=True)
        self._view_var = tk.StringVar(self, value='text')

        self._filter_open = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_bar()
        self._build_filter()
        self._build_views()
        self._toggle_filter(False)

    # ==================================================================
    # Aufbau
    # ==================================================================
    def _build_bar(self):
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky='ew', pady=(0, 6))
        bar.columnconfigure(1, weight=1)
        self._run_btn = ttk.Button(bar, command=self._toggle_run, width=18)
        self._run_btn.grid(row=0, column=0, sticky='w')
        self._run_lbl = ttk.Label(bar, justify='left')
        self._run_lbl.grid(row=0, column=1, sticky='ew', padx=(12, 10))
        wrap_to_width(self._run_lbl)
        self._build_display_menu(bar).grid(row=0, column=2, sticky='e', padx=(0, 10))
        views = ttk.Frame(bar)
        views.grid(row=0, column=3, sticky='e')
        for value, key in (('text', 'prpa_mon_view_text'), ('list', 'prpa_mon_view_list')):
            ttk.Radiobutton(views, text=tr(key), value=value, variable=self._view_var, style='Toolbutton',
                            command=self._show_view).pack(side=tk.LEFT)

    def _build_display_menu(self, bar):
        """ Lokale Anzeigeoptionen: selten geändert, daher im Menü statt im Weg """
        btn = ttk.Menubutton(bar, text=tr('prpa_mon_display'))
        menu = tk.Menu(btn, tearoff=False)
        for var, key in ((self._aprs_var, 'prpa_mon_aprs'), (self._nr_var, 'prpa_mon_netrom'),
                         (self._hex_var, 'prpa_mon_hex'), (self._follow_var, 'prpa_mon_follow')):
            menu.add_checkbutton(label=tr(key), variable=var)
        enc = tk.Menu(menu, tearoff=False)
        for name in ['Auto'] + list(ENCODINGS):
            enc.add_radiobutton(label=name, value=name, variable=self._enc_var)
        menu.add_separator()
        menu.add_cascade(label=tr('prpa_mon_encoding'), menu=enc)
        menu.add_separator()
        menu.add_command(label=tr('prpa_mon_clear'), command=self._clear)
        btn.configure(menu=menu)
        return btn

    def _build_views(self):
        self._views = ttk.Frame(self)
        self._views.grid(row=3, column=0, sticky='nsew')
        self._views.columnconfigure(0, weight=1)
        self._views.rowconfigure(0, weight=1)

        # == Text
        self._text_f = ttk.Frame(self._views)
        self._text_f.columnconfigure(0, weight=1)
        self._text_f.rowconfigure(0, weight=1)
        self._txt = tk.Text(self._text_f, font=self.fonts.mono, wrap='none', height=10, width=60,
                            state='disabled', padx=6, pady=4)
        style_text(self._txt)
        self._txt.tag_configure('tx', foreground=self._pal['air'])
        ys = ttk.Scrollbar(self._text_f, orient=tk.VERTICAL, command=self._txt.yview)
        xs = ttk.Scrollbar(self._text_f, orient=tk.HORIZONTAL, command=self._txt.xview)
        self._txt.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self._txt.grid(row=0, column=0, sticky='nsew')
        ys.grid(row=0, column=1, sticky='ns')
        xs.grid(row=1, column=0, sticky='ew')

        # == Liste
        self._list_f = ttk.Frame(self._views)
        self._list_f.columnconfigure(0, weight=1)
        self._list_f.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(self._list_f, columns=[c[0] for c in COLUMNS], show='headings',
                                  selectmode='browse')
        for key, head, width, anchor in COLUMNS:
            self._tree.heading(key, text=tr(head), anchor=anchor if anchor != 'e' else 'e')
            self._tree.column(key, width=width, anchor=anchor, stretch=(key == 'data'))
        self._tree.tag_configure('tx', foreground=self._pal['air'])
        rmenu.attach(self._tree, [('copy', 'prpa_rm_copy_data', 'data'), ('copy', 'prpa_rm_copy_from', 'from'),
                                  ('copy', 'prpa_rm_copy_to', 'to')])
        ys = ttk.Scrollbar(self._list_f, orient=tk.VERTICAL, command=self._tree.yview)
        xs = ttk.Scrollbar(self._list_f, orient=tk.HORIZONTAL, command=self._tree.xview)
        self._tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self._tree.grid(row=0, column=0, sticky='nsew')
        ys.grid(row=0, column=1, sticky='ns')
        xs.grid(row=1, column=0, sticky='ew')

        self._show_view()

    def _build_filter(self):
        """ Zeile: was die Station gerade schickt (ihr Zustand, nicht die Eingabe) + aufklappbarer Editor """
        line = ttk.Frame(self)
        line.grid(row=1, column=0, sticky='ew', pady=(0, 8))
        line.columnconfigure(0, weight=1)
        self._sum_lbl = ttk.Label(line, style='PRPQuiet.TLabel', justify='left')
        self._sum_lbl.grid(row=0, column=0, sticky='ew', padx=(0, 10))
        wrap_to_width(self._sum_lbl)
        self._filter_btn = ttk.Button(line, command=self._toggle_filter)
        self._filter_btn.grid(row=0, column=1, sticky='e')

        ed = self._editor = ttk.Frame(self, padding=(0, 0, 0, 10))
        ed.grid(row=2, column=0, sticky='ew')
        ed.columnconfigure(3, weight=1)
        # zwei Spalten, damit es auch bei 760 px Fensterbreite passt
        ttk.Label(ed, text=tr('prpa_mon_port')).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Spinbox(ed, from_=PORT_RANGE[0], to=PORT_RANGE[1], width=4,
                    textvariable=self._port_var).grid(row=0, column=1, sticky='w', padx=(6, 18), pady=2)
        ttk.Label(ed, text=tr('prpa_mon_incl')).grid(row=0, column=2, sticky='w', pady=2)
        ttk.Entry(ed, textvariable=self._incl_var, width=8).grid(row=0, column=3, sticky='ew', padx=(6, 0), pady=2)
        ttk.Label(ed, text=tr('prpa_mon_batch')).grid(row=1, column=0, sticky='w', pady=2)
        batch_f = ttk.Frame(ed)
        batch_f.grid(row=1, column=1, sticky='w', padx=(6, 18), pady=2)
        ttk.Combobox(batch_f, textvariable=self._batch_var, state='readonly', width=11,
                     values=[self._batch_labels[m] for m in BATCH_MODES]).pack(side=tk.LEFT)
        ttk.Spinbox(batch_f, from_=BATCH_WAIT_RANGE[0], to=BATCH_WAIT_RANGE[1], increment=10, width=4,
                    textvariable=self._wait_var).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(batch_f, text='s').pack(side=tk.LEFT, padx=(3, 0))
        ttk.Label(ed, text=tr('prpa_mon_excl')).grid(row=1, column=2, sticky='w', pady=2)
        ttk.Entry(ed, textvariable=self._excl_var, width=8).grid(row=1, column=3, sticky='ew', padx=(6, 0), pady=2)

        hint = ttk.Label(ed, text=tr('prpa_mon_remote_hint') + ' ' + tr('prpa_mon_calls_hint'),
                         style='PRPQuiet.TLabel', justify='left')
        hint.grid(row=2, column=0, columnspan=4, sticky='ew', pady=(4, 0))
        wrap_to_width(hint)
        self._apply_btn = ttk.Button(ed, text=tr('prpa_mon_apply'), command=self._apply_filter)
        self._apply_btn.grid(row=3, column=0, columnspan=4, sticky='w', pady=(8, 0))
        ed.grid_remove()

    def _toggle_filter(self, open_=None):
        self._filter_open = (not self._filter_open) if open_ is None else open_
        if self._filter_open:
            if self.prp is not None and not self._pending():
                self._load_remote_settings()
            self._editor.grid()
        else:
            self._editor.grid_remove()
        self._filter_btn.configure(text=tr('prpa_mon_filter_close' if self._filter_open else 'prpa_mon_filter_edit'))

    def _summary(self):
        """ 'Die Station schickt: Port 1, ohne DB0BEACON, sammelt bei Bedarf bis 60 s' """
        rem = self.prp.get_rem_states
        parts = [tr('prpa_mon_sum_port').format(rem.get('rem_mon_port', 0))]
        if rem.get('rem_mon_incl'):
            parts.append(tr('prpa_mon_sum_only').format(' '.join(rem['rem_mon_incl'])))
        if rem.get('rem_mon_excl'):
            parts.append(tr('prpa_mon_sum_except').format(' '.join(rem['rem_mon_excl'])))
        mode = rem.get('batch_mode', 'auto')
        key = {'on': 'prpa_mon_sum_batch_on', 'off': 'prpa_mon_sum_batch_off'}.get(mode, 'prpa_mon_sum_batch_auto')
        parts.append(tr(key).format(rem.get('batch_wait', 60)))
        return tr('prpa_mon_sum').format(', '.join(parts))

    # ==================================================================
    # Station
    # ==================================================================
    def on_station(self):
        uid = str(self.prp.uid) if self.prp is not None else None
        if uid == self._uid:
            return
        self._uid = uid
        self._clear()
        self._expect = None
        self._last_rx = 0.0
        if self.prp is None:
            return
        self._load_remote_settings()
        self._toggle_filter(False)
        for pack, text in self.win.monitor_history(uid)[-HISTORY_ON_SWITCH:]:
            self._add(pack, text, history=True)
        self._see_end()

    def _load_remote_settings(self):
        rem = self.prp.get_rem_states
        self._port_var.set(str(rem.get('rem_mon_port', 0)))
        self._incl_var.set(' '.join(rem.get('rem_mon_incl', []) or []))
        self._excl_var.set(' '.join(rem.get('rem_mon_excl', []) or []))
        self._batch_var.set(self._batch_labels.get(rem.get('batch_mode', 'auto'), self._batch_labels['auto']))
        self._wait_var.set(str(rem.get('batch_wait', 60)))

    # ==================================================================
    # Steuerung (OPT 26)
    # ==================================================================
    def _running(self):
        return bool(self.prp is not None and self.prp.get_rem_state_by_key('gui_rem_mon'))

    def _pending(self):
        try:
            return PRP_OPT_STATE_UPDATE in self.prp.prp_state_manager.pending_states
        except AttributeError:
            return False

    def _settings(self):
        try:
            port = int(self._port_var.get())
        except ValueError:
            port = 0
        port = min(max(port, PORT_RANGE[0]), PORT_RANGE[1])
        try:
            wait = int(self._wait_var.get())
        except ValueError:
            wait = 60
        wait = min(max(wait, BATCH_WAIT_RANGE[0]), BATCH_WAIT_RANGE[1])
        mode = {v: k for k, v in self._batch_labels.items()}.get(self._batch_var.get(), 'auto')
        wish = dict(rem_mon_port=port,
                    rem_mon_incl=calls_from_text(self._incl_var.get()),
                    rem_mon_excl=calls_from_text(self._excl_var.get()),
                    batch_mode=mode,
                    batch_wait=wait)
        if self.prp is not None:
            self.prp.rem_mon_wish = dict(wish)
        return wish

    def _send(self, updates, what):
        if self.prp is None:
            return
        if self._pending():
            logger.info("PRP Monitor: vorherige Änderung noch nicht bestätigt, nichts gesendet")
            self.win.set_status(tr('prpa_mon_wait_ack'), 'quiet')
            return
        if not self.prp.send_remote_state_update(updates):
            if what == 'filter':
                self.win.set_status(tr('prpa_mon_no_change'), 'quiet')
            return
        self._expect = (what, time.time())

    def _toggle_run(self):
        if self._running():
            self._send(dict(gui_rem_mon=False), 'stop')
        else:
            updates = self._settings()
            updates['gui_rem_mon'] = True
            self._send(updates, 'start')

    def _apply_filter(self):
        self._send(self._settings(), 'filter')

    # ==================================================================
    # Pakete
    # ==================================================================
    def mon_cfg(self) -> dict:
        """ die Anzeige-Einstellungen für prp.mon_text: der Kern rendert den Text (R62) """
        return {'distance': False, 'aprs_dec': bool(self._aprs_var.get()), 'nr_dec': bool(self._nr_var.get()),
                'hex_out': bool(self._hex_var.get()), 'decoding': str(self._enc_var.get())}

    def add_packet(self, pack: dict, text: str = ''):
        """ Neues Paket der ausgewählten Station mit seinem Monitortext aus dem Kern (Tk-Thread, vom Fenster) """
        self._add(pack, text)
        if self._follow_var.get():
            self._see_end()

    def _add(self, pack, text='', history=False):
        if not isinstance(pack, dict):
            return
        self._count += 1
        self._bytes += len(pack.get('payload', b'') or b'')
        if not history:
            self._last_rx = time.time()
        is_tx = bool(pack.get('tx', False))
        tag = ('tx',) if is_tx else ()
        text = tk_filter_bad_chars(text) if isinstance(text, str) else ''     # gerendert im Kern (prp.mon_text)
        text += masked_note(pack)
        if text:
            txt = self._txt
            txt.configure(state='normal')
            # Richtung auch ohne Farbe erkennbar
            txt.insert(tk.END, ('TX ' if is_tx else 'RX ') + text, tag)
            over = int(txt.index('end-1c').split('.')[0]) - PARAM_MAX_MON_LEN
            if over > 0:
                txt.delete('1.0', f'{over + 1}.0')
            txt.configure(state='disabled')

        try:
            self._tree.insert('', tk.END, values=tree_row(pack, str(self._enc_var.get())), tags=tag)
        except tk.TclError as ex:
            logger.warning(f'PRP-Admin Monitor: {ex}')
        items = self._tree.get_children('')
        if len(items) > PARAM_MAX_MON_TREE_ITEMS:
            self._tree.delete(*items[:len(items) - PARAM_MAX_MON_TREE_ITEMS])

    def _see_end(self):
        self._txt.see(tk.END)
        items = self._tree.get_children('')
        if items:
            self._tree.see(items[-1])

    def _clear(self):
        self._txt.configure(state='normal')
        self._txt.delete('1.0', tk.END)
        self._txt.configure(state='disabled')
        self._tree.delete(*self._tree.get_children(''))
        self._count = 0
        self._bytes = 0

    def _show_view(self):
        if self._view_var.get() == 'list':
            self._text_f.grid_remove()
            self._list_f.grid(row=0, column=0, sticky='nsew')
        else:
            self._list_f.grid_remove()
            self._text_f.grid(row=0, column=0, sticky='nsew')

    # ==================================================================
    # Tick
    # ==================================================================
    def tick(self, now):
        if self.prp is None:
            return
        running = self._running()
        pending = self._pending()
        # Antwort der Gegenstation auswerten
        if self._expect is not None and not pending:
            what, _ts = self._expect
            self._expect = None
            if what == 'start' and not running:
                self.win.set_status(tr('prpa_mon_refused'), 'danger')
            elif what == 'filter':
                self.win.set_status(tr('prpa_mon_applied'), 'ready')
                self._toggle_filter(False)
            elif what == 'start':
                self._toggle_filter(False)

        if pending:
            btn = tr('prpa_mon_stop' if running else 'prpa_mon_start')
            state_text, style = tr('prpa_mon_wait_ack'), 'PRPAir.TLabel'
        elif running:
            btn = tr('prpa_mon_stop')
            state_text = tr('prpa_mon_running').format(self._count)
            if self._last_rx:
                state_text += ', ' + tr('prpa_mon_last').format(fmt_age(self._last_rx, now))
            style = 'PRPReady.TLabel'
        else:
            btn = tr('prpa_mon_start')
            state_text, style = tr('prpa_mon_off'), 'PRPQuiet.TLabel'
        self._run_btn.configure(text=btn, state='disabled' if pending else 'normal')
        self._apply_btn.configure(state='disabled' if pending else 'normal')
        if self._run_lbl.cget('text') != state_text:
            self._run_lbl.configure(text=state_text, style=style)
        summary = self._summary()
        if self._sum_lbl.cget('text') != summary:
            self._sum_lbl.configure(text=summary)
