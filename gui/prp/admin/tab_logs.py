"""
Tab Logs, zwei Ansichten:

    Live     Log-Stream (OPT 28): die Station schickt neue Zeilen von selbst, gesammelt und komprimiert,
             nur wenn der Link frei ist und keine CLI wartet. Stufe, Quellen und Sammelzeit stellt man
             hier ein (State-Update OPT 26); die Zeile über der Ausgabe zeigt, was die Station gerade schickt.
    Abrufen  die letzten Zeilen einer Logdatei holen (Admin GET_LOGS), Kosten stehen am Knopf.
             v2-Stationen: Stufe wird schon auf der Station gefiltert, der nächste Abruf holt nur die
             neuen Zeilen seit dem letzten (Byte-Offset) und hängt sie an. Ältere: immer die letzten N.

Filtern geschieht lokal und kostet keine Sendezeit.
"""
import re
import tkinter as tk
from tkinter import ttk

from prp.prp_const import PRP_OPT_STATE_UPDATE, PRP_VER_LOG_STREAM
from prp.prp_log_stream import LOG_SOURCES, LOG_LEVELS, LOG_WAIT_RANGE, META_REPEAT, META_DROPPED, RX_HISTORY
from prp.prp_admin.prpAdmin_v2 import RAW_KEY

from .common import TabBase, confirm_by_call, wrap_to_width
from .theme import style_text, tr, palette, fmt_duration, fmt_bytes

_LEVEL_RE = re.compile(r'\b(CRITICAL|ERROR|WARNING|INFO|DEBUG)\b')
LOG_FILES = ('admin', 'popt', 'bbs')
BYTES_PER_LINE = 95          # typische Logzeile
FETCH_KEEP_LINES = 2000      # so viele abgerufene Zeilen bleiben lokal stehen
COMPRESSION_GUESS = 2.5      # LZHUF auf Logtext, bis eine echte Antwort vorliegt

LEVEL_NAME = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
LEVEL_KEY = {10: 'prpa_live_lvl_debug', 20: 'prpa_live_lvl_info', 30: 'prpa_live_lvl_warning',
             40: 'prpa_live_lvl_error', 50: 'prpa_live_lvl_critical'}
SRC_KEY = {'popt': 'prpa_live_src_popt', 'bbs': 'prpa_live_src_bbs', 'admin': 'prpa_live_src_admin',
           'netrom': 'prpa_live_src_netrom', 'logbook': 'prpa_live_src_logbook'}


def level_tag(level_name: str) -> str:
    return 'error' if level_name in ('ERROR', 'CRITICAL') else 'warning' if level_name == 'WARNING' else ''


def format_live_record(rec: dict):
    """ -> (Zeile, Tag) für einen empfangenen Log-Stream-Datensatz """
    stamp = rec['time'].strftime('%H:%M:%S') if rec.get('time') else '--:--:--'
    if 'meta' in rec:
        if rec['meta'] == META_REPEAT:
            return f"{stamp}          {tr('prpa_live_repeat').format(rec['count'])}", 'quiet'
        if rec['meta'] == META_DROPPED:
            return f"{stamp}          {tr('prpa_live_dropped').format(rec['count'])}", 'quiet'
        return '', ''
    name = LEVEL_NAME.get(rec['level'], '?')
    src = LOG_SOURCES[rec['src']][1] if rec['src'] < len(LOG_SOURCES) else str(rec['src'])
    return f"{stamp} {name:<8} {src}: {rec['text']}", level_tag(name)


class LogsTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._mode = tk.StringVar(self, value='live')
        self._filter = tk.StringVar(self)
        self._filter.trace_add('write', lambda *_: self._render())

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        for value, key in (('live', 'prpa_live_mode'), ('fetch', 'prpa_logs_mode_fetch')):
            ttk.Radiobutton(top, text=tr(key), value=value, variable=self._mode, style='Toolbutton',
                            command=self._show_mode).pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self._filter, width=18).pack(side=tk.RIGHT)
        ttk.Label(top, text=tr('prpa_logs_filter')).pack(side=tk.RIGHT, padx=(16, 6))

        self._live_f = ttk.Frame(self)
        self._fetch_f = ttk.Frame(self)
        self._live_f.columnconfigure(0, weight=1)
        self._fetch_f.columnconfigure(0, weight=1)
        self._build_live(self._live_f)
        self._build_fetch(self._fetch_f)

        txt_f = ttk.Frame(self)
        txt_f.grid(row=2, column=0, sticky='nsew')
        txt_f.columnconfigure(0, weight=1)
        txt_f.rowconfigure(0, weight=1)
        self._text = tk.Text(txt_f, wrap='none', font=self.fonts.mono, relief='flat', borderwidth=0,
                             state='disabled', height=8, padx=6, pady=4)
        self._text.grid(row=0, column=0, sticky='nsew')
        ysb = ttk.Scrollbar(txt_f, orient=tk.VERTICAL, command=self._text.yview)
        ysb.grid(row=0, column=1, sticky='ns')
        xsb = ttk.Scrollbar(txt_f, orient=tk.HORIZONTAL, command=self._text.xview)
        xsb.grid(row=1, column=0, sticky='ew')
        self._text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)

        self._foot = ttk.Frame(self)
        self._foot.grid(row=3, column=0, sticky='ew', pady=(10, 0))
        ttk.Button(self._foot, text=tr('prpa_logs_clear'), style='PRPDanger.TButton', command=self._clear).pack(
            side=tk.RIGHT)
        ttk.Label(self._foot, text=tr('prpa_logs_clear_txt'), style='PRPQuiet.TLabel').pack(side=tk.RIGHT, padx=10)

        self._fetch_lines = []
        self._live_lines = []        # [(text, tag)]
        self._live_seq = 0
        self._expect = None
        self._editor_open = False
        self._show_mode()

    # ==================================================================
    # Aufbau: Live
    # ==================================================================
    def _build_live(self, f):
        bar = ttk.Frame(f)
        bar.grid(row=0, column=0, sticky='ew')
        bar.columnconfigure(1, weight=1)
        self._live_btn = ttk.Button(bar, command=self._toggle_live, width=18)
        self._live_btn.grid(row=0, column=0, sticky='w')
        self._live_lbl = ttk.Label(bar, justify='left')
        self._live_lbl.grid(row=0, column=1, sticky='ew', padx=(12, 0))
        wrap_to_width(self._live_lbl)

        line = ttk.Frame(f)
        line.grid(row=1, column=0, sticky='ew', pady=(6, 8))
        line.columnconfigure(0, weight=1)
        self._sum_lbl = ttk.Label(line, style='PRPQuiet.TLabel', justify='left')
        self._sum_lbl.grid(row=0, column=0, sticky='ew', padx=(0, 10))
        wrap_to_width(self._sum_lbl)
        self._edit_btn = ttk.Button(line, command=self._toggle_editor)
        self._edit_btn.grid(row=0, column=1, sticky='e')

        ed = self._editor = ttk.Frame(f, padding=(0, 0, 0, 10))
        ed.grid(row=2, column=0, sticky='ew')
        ed.columnconfigure(5, weight=1)
        self._lvl_labels = {lvl: tr(LEVEL_KEY[lvl]) for lvl in LOG_LEVELS}
        self._lvl_var = tk.StringVar(self, value=self._lvl_labels[30])
        self._wait_var = tk.StringVar(self, value='30')
        ttk.Label(ed, text=tr('prpa_live_level')).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(ed, textvariable=self._lvl_var, state='readonly', width=12,
                     values=[self._lvl_labels[lvl] for lvl in LOG_LEVELS]).grid(row=0, column=1, sticky='w',
                                                                                 padx=(6, 18), pady=2)
        ttk.Label(ed, text=tr('prpa_mon_batch')).grid(row=0, column=2, sticky='w', pady=2)
        ttk.Spinbox(ed, from_=LOG_WAIT_RANGE[0], to=LOG_WAIT_RANGE[1], increment=10, width=5,
                    textvariable=self._wait_var).grid(row=0, column=3, sticky='w', padx=(6, 0), pady=2)
        ttk.Label(ed, text='s').grid(row=0, column=4, sticky='w', padx=(3, 0))
        src_f = ttk.Frame(ed)
        src_f.grid(row=1, column=0, columnspan=6, sticky='w', pady=(4, 0))
        ttk.Label(src_f, text=tr('prpa_live_sources')).pack(side=tk.LEFT, padx=(0, 8))
        self._src_vars = []
        for key, _logger in LOG_SOURCES:
            var = tk.BooleanVar(self, value=False)
            ttk.Checkbutton(src_f, text=tr(SRC_KEY[key]), variable=var).pack(side=tk.LEFT, padx=(0, 10))
            self._src_vars.append(var)
        hint = ttk.Label(ed, text=tr('prpa_live_hint'), style='PRPQuiet.TLabel', justify='left')
        hint.grid(row=2, column=0, columnspan=6, sticky='ew', pady=(6, 0))
        wrap_to_width(hint)
        self._apply_btn = ttk.Button(ed, text=tr('prpa_live_apply'), command=self._apply)
        self._apply_btn.grid(row=3, column=0, columnspan=4, sticky='w', pady=(8, 0))
        ed.grid_remove()
        self._edit_btn.configure(text=tr('prpa_live_edit'))

    # ==================================================================
    # Aufbau: Abrufen
    # ==================================================================
    def _build_fetch(self, f):
        bar = ttk.Frame(f)
        bar.grid(row=0, column=0, sticky='w')
        ttk.Label(bar, text=tr('prpa_logs_src')).pack(side=tk.LEFT)
        self._src = tk.StringVar(self, value='admin')
        src_cb = ttk.Combobox(bar, textvariable=self._src, values=LOG_FILES, state='readonly', width=8)
        src_cb.pack(side=tk.LEFT, padx=(6, 16))
        src_cb.bind('<<ComboboxSelected>>', lambda e: self._show_cached())
        ttk.Label(bar, text=tr('prpa_logs_lines')).pack(side=tk.LEFT)
        self._lines = tk.IntVar(self, value=30)
        ttk.Spinbox(bar, from_=10, to=500, increment=10, width=5, textvariable=self._lines).pack(
            side=tk.LEFT, padx=(6, 16))
        ttk.Label(bar, text=tr('prpa_live_level')).pack(side=tk.LEFT)
        self._fetch_lvl_labels = [(None, tr('prpa_logs_level_all'))] + [
            (LEVEL_NAME[lvl], tr(LEVEL_KEY[lvl])) for lvl in LOG_LEVELS if lvl >= 20]
        self._fetch_lvl = tk.StringVar(self, value=self._fetch_lvl_labels[0][1])
        ttk.Combobox(bar, textvariable=self._fetch_lvl, state='readonly', width=11,
                     values=[lbl for _n, lbl in self._fetch_lvl_labels]).pack(side=tk.LEFT, padx=(6, 16))
        self._fetch_btn = ttk.Button(bar, text=tr('prpa_logs_fetch'), command=self._fetch)
        self._fetch_btn.pack(side=tk.LEFT)
        self._info = ttk.Label(f, style='PRPQuiet.TLabel')
        self._info.grid(row=1, column=0, sticky='w', pady=(8, 8))

    def _show_mode(self):
        if self._mode.get() == 'live':
            self._fetch_f.grid_remove()
            self._foot.grid_remove()
            self._live_f.grid(row=1, column=0, sticky='ew')
        else:
            self._live_f.grid_remove()
            self._fetch_f.grid(row=1, column=0, sticky='ew')
            self._foot.grid()
        self._render()

    # ==================================================================
    # Station
    # ==================================================================
    def on_station(self):
        pal = palette(self)
        style_text(self._text)
        self._text.tag_configure('error', foreground=pal['danger'])
        self._text.tag_configure('warning', foreground=pal['air'])
        self._text.tag_configure('quiet', foreground=pal['quiet'])
        self._live_lines = []
        self._live_seq = 0
        self._expect = None
        self._toggle_editor(False)
        if self.prp is not None:
            self._load_remote_settings()
            self._pull_live()
        self._show_cached()

    def _stream(self):
        return getattr(self.prp, 'prp_log_stream', None) if self.prp is not None else None

    def _load_remote_settings(self):
        rem = self.prp.get_rem_states
        self._lvl_var.set(self._lvl_labels.get(rem.get('log_level', 30), self._lvl_labels[30]))
        self._wait_var.set(str(rem.get('log_wait', 30)))
        mask = int(rem.get('log_src', 0b111) or 0)
        for i, var in enumerate(self._src_vars):
            var.set(bool((mask >> i) & 1))

    # ==================================================================
    # Live: Steuerung
    # ==================================================================
    def _supported(self):
        stream = self._stream()
        return bool(stream is not None and stream.remote_supports())

    def _logged_in(self):
        return bool(self.prp is not None and self.prp.get_rem_state_by_key('login_ok'))

    def _running(self):
        return bool(self.prp is not None and self.prp.get_rem_state_by_key('log_stream') and self._logged_in())

    def _pending(self):
        try:
            pend = self.prp.prp_state_manager.pending_states.get(PRP_OPT_STATE_UPDATE) or {}
        except AttributeError:
            return False
        return any(k.startswith('log_') for k in list(pend))

    def _settings(self):
        lvl = {v: k for k, v in self._lvl_labels.items()}.get(self._lvl_var.get(), 30)
        try:
            wait = int(self._wait_var.get())
        except (ValueError, tk.TclError):
            wait = 30
        wait = min(max(wait, LOG_WAIT_RANGE[0]), LOG_WAIT_RANGE[1])
        mask = sum(1 << i for i, var in enumerate(self._src_vars) if var.get())
        return dict(log_level=lvl, log_src=mask, log_wait=wait)

    def _send(self, updates, what):
        if self.prp is None or self._pending():
            return
        if not self.prp.send_remote_state_update(updates):
            if what == 'apply':
                self.win.set_status(tr('prpa_mon_no_change'), 'quiet')
            return
        self._expect = what

    def _toggle_live(self):
        if self._running():
            self._send({'log_stream': False}, 'stop')
            return
        updates = self._settings()
        if not updates['log_src']:
            self.win.set_status(tr('prpa_live_no_source'), 'danger')
            self._toggle_editor(True)
            return
        updates['log_stream'] = True
        self._send(updates, 'start')

    def _apply(self):
        updates = self._settings()
        if not updates['log_src']:
            self.win.set_status(tr('prpa_live_no_source'), 'danger')
            return
        self._send(updates, 'apply')

    def _toggle_editor(self, open_=None):
        self._editor_open = (not self._editor_open) if open_ is None else open_
        if self._editor_open:
            if self.prp is not None and not self._pending():
                self._load_remote_settings()
            self._editor.grid()
        else:
            self._editor.grid_remove()
        self._edit_btn.configure(text=tr('prpa_live_edit_close' if self._editor_open else 'prpa_live_edit'))

    def summary(self):
        """ 'Die Station schickt ab Warnung aus PoPT, BBS, sammelt 30 s (Fehler sofort)' """
        rem = self.prp.get_rem_states
        lvl = tr(LEVEL_KEY.get(rem.get('log_level', 30), 'prpa_live_lvl_warning'))
        mask = int(rem.get('log_src', 0) or 0)
        srcs = ', '.join(tr(SRC_KEY[k]) for i, (k, _n) in enumerate(LOG_SOURCES) if (mask >> i) & 1) or '–'
        wait = int(rem.get('log_wait', 30) or 0)
        batch = tr('prpa_live_sum_wait').format(wait) if wait else tr('prpa_live_sum_nowait')
        return tr('prpa_live_sum').format(lvl, srcs, batch)

    # ==================================================================
    # Live: Empfang
    # ==================================================================
    def _pull_live(self):
        stream = self._stream()
        if stream is None:
            return False
        seq, recs = stream.rx_since(self._live_seq)
        if seq == self._live_seq:
            return False
        self._live_seq = seq
        for rec in recs:
            line = format_live_record(rec)
            if line[0]:
                self._live_lines.append(line)
        del self._live_lines[:-RX_HISTORY]
        return bool(recs)

    # ==================================================================
    # Tick
    # ==================================================================
    def tick(self, now):
        if self.client is None:
            return
        if self._mode.get() == 'fetch':
            self._tick_fetch()
            return
        if self._pull_live():
            self._render()
        supported, logged_in = self._supported(), self._logged_in()
        running, pending = self._running(), self._pending()
        if self._expect is not None and not pending:
            if self._expect == 'start' and not running:
                self.win.set_status(tr('prpa_live_refused'), 'danger')
            elif self._expect == 'apply':
                self.win.set_status(tr('prpa_mon_applied'), 'ready')
            if self._expect in ('start', 'apply'):
                self._toggle_editor(False)
            self._expect = None

        stream = self._stream()
        if not supported:
            text, style = tr('prpa_live_unsupported').format(PRP_VER_LOG_STREAM), 'PRPQuiet.TLabel'
            btn_state = 'disabled'
        elif not logged_in:
            text, style, btn_state = tr('prpa_live_login_first'), 'PRPQuiet.TLabel', 'disabled'
        elif pending:
            text, style, btn_state = tr('prpa_mon_wait_ack'), 'PRPAir.TLabel', 'disabled'
        elif running:
            text = tr('prpa_live_running').format(len(self._live_lines), fmt_bytes(stream.rx_bytes))
            style, btn_state = 'PRPReady.TLabel', 'normal'
        else:
            text, style, btn_state = tr('prpa_live_off'), 'PRPQuiet.TLabel', 'normal'
        self._live_btn.configure(text=tr('prpa_live_stop' if running else 'prpa_live_start'), state=btn_state)
        self._apply_btn.configure(state='disabled' if (pending or not supported or not logged_in) else 'normal')
        self._edit_btn.configure(state='normal' if supported else 'disabled')
        if self._live_lbl.cget('text') != text or str(self._live_lbl.cget('style')) != style:
            self._live_lbl.configure(text=text, style=style)
        summary = self.summary() if (supported and running) else ''
        if self._sum_lbl.cget('text') != summary:
            self._sum_lbl.configure(text=summary)

    # ==================================================================
    # Abrufen
    # ==================================================================
    @staticmethod
    def _cache_key(src):
        return ('logs', src)

    def _fetch_level(self):
        return dict((lbl, name) for name, lbl in self._fetch_lvl_labels).get(self._fetch_lvl.get())

    def _incremental_from(self):
        """ Letzter v2-Abruf mit gleicher Stufe -> nur neue Zeilen holen """
        entry = self.client.cached(self._cache_key(self._src.get())) if self.client else None
        prev = entry['value'] if entry else None
        if (prev and self.client.remote_v2 and prev.get('file') and 'off' in prev
                and prev.get('lvl') == self._fetch_level()):
            return prev
        return None

    def _tick_fetch(self):
        if self._incremental_from() is not None:
            self._fetch_btn.configure(text=tr('prpa_logs_fetch_new'))
        else:
            self._fetch_btn.configure(
                text=f"{tr('prpa_logs_fetch')}  {tr('prpa_cost').format(fmt_duration(self._estimate_seconds()))}")
        entry = self.client.cached(self._cache_key(self._src.get()))
        self._info.configure(text=self.age_text(self._cache_key(self._src.get())) if entry else tr('prpa_logs_empty'))

    def _estimate_bytes(self):
        try:
            lines = max(1, int(self._lines.get()))
        except (tk.TclError, ValueError):
            lines = 30
        entry = self.client.cached(self._cache_key(self._src.get())) if self.client else None
        if entry and entry.get('wire_bytes') and entry['value'].get('wire_lines'):
            per_line = entry['wire_bytes'] / max(1, entry['value']['wire_lines'])
            return int(per_line * lines)
        return int(lines * BYTES_PER_LINE / COMPRESSION_GUESS)

    def _estimate_seconds(self):
        return self.client.seconds_for(self._estimate_bytes()) if self.client else 0

    def _fetch(self):
        src = self._src.get()
        try:
            lines = max(1, min(500, int(self._lines.get())))
        except (tk.TclError, ValueError):
            lines = 30
        args = {'log': src, 'lines': lines}
        lvl = self._fetch_level()
        if lvl:
            args['lvl'] = lvl
        prev = self._incremental_from()
        if prev is not None:
            args.update(f=prev['file'], off=prev['off'])
        self.request('GET_LOGS', args,
                     label=tr('prpa_job_logs').format(src, lines),
                     on_done=lambda job, p=prev, lv=lvl: self._on_logs(job, p, lv),
                     expect_bytes=None if prev is not None else self._estimate_bytes())

    def _on_logs(self, job, prev, lvl):
        if not job.ok:
            self.win.report_error(job)
            return
        r = job.result
        src = job.args.get('log')
        if job.v2:
            new_text = r.get(RAW_KEY, b'').decode('utf-8', errors='replace')
            new_lines = new_text.splitlines()
            if r.get('append') and prev is not None:
                lines = prev['lines'] + new_lines
                self.win.set_status(tr('prpa_logs_new_lines').format(len(new_lines)) if new_lines
                                    else tr('prpa_logs_no_new'), 'ready' if new_lines else 'quiet')
            else:
                lines = new_lines
            value = {'file': r.get('file', ''), 'off': r.get('off', 0), 'lvl': lvl,
                     'lines': lines[-FETCH_KEEP_LINES:], 'wire_lines': max(1, len(new_lines))}
        else:
            lines = [str(l).rstrip('\n') for l in r.get('lines', [])]
            value = {'file': r.get('file', ''), 'lines': lines, 'wire_lines': max(1, len(lines))}
        self.client.store_cache(self._cache_key(src), value, wire_bytes=job.rx_total)
        if src == self._src.get():
            self._show_cached()

    def _show_cached(self):
        entry = self.client.cached(self._cache_key(self._src.get())) if self.client else None
        self._fetch_lines = list(entry['value'].get('lines', [])) if entry else []
        self._render()

    # ==================================================================
    # Ausgabe
    # ==================================================================
    def _render(self):
        flt = self._filter.get().strip().lower()
        if self._mode.get() == 'live':
            lines = self._live_lines
        else:
            lines = []
            for line in self._fetch_lines:
                level = _LEVEL_RE.search(line)
                lines.append((line, level_tag(level.group(1) if level else '')))
        at_end = self._text.yview()[1] >= 0.999
        self._text.configure(state='normal')
        self._text.delete('1.0', tk.END)
        for line, tag in lines:
            if flt and flt not in line.lower():
                continue
            self._text.insert(tk.END, line + '\n', tag)
        if at_end or self._mode.get() == 'fetch':
            self._text.see(tk.END)
        self._text.configure(state='disabled')

    def _clear(self):
        if self.prp is None:
            return
        src = self._src.get()
        if not confirm_by_call(self, self.fonts, self.call, tr('prpa_logs_clear'),
                               tr('prpa_logs_clear_confirm').format(src)):
            return
        self.request('CLEAR_LOGS', {'log': src}, label=tr('prpa_logs_clear') + f' ({src})',
                     on_done=self._on_clear)

    def _on_clear(self, job):
        if job.ok:
            res = job.result
            self.win.set_status(tr('prpa_logs_cleared').format(res.get('deleted', 0),
                                                               len(res.get('skipped_open', []))), 'ready')
        else:
            self.win.report_error(job)
