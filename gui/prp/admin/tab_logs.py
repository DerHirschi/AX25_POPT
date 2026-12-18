"""
Tab Logs: die letzten Zeilen einer Logdatei der Gegenstation abrufen.
Die geschätzte Sendezeit steht vor dem Klick am Knopf. Filtern geschieht lokal (kostet keine Sendezeit).
Der Log-Stream (Phase 4) kommt hier dazu.
"""
import re
import tkinter as tk
from tkinter import ttk

from .common import TabBase, confirm_by_call
from .theme import style_text, tr, palette, fmt_duration

_LEVEL_RE = re.compile(r'\b(CRITICAL|ERROR|WARNING|INFO|DEBUG)\b')
LOG_SOURCES = ('admin', 'popt', 'bbs')
BYTES_PER_LINE = 95          # typische Logzeile
COMPRESSION_GUESS = 2.5      # LZHUF auf Logtext, bis eine echte Antwort vorliegt


class LogsTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky='ew')
        ttk.Label(bar, text=tr('prpa_logs_src')).pack(side=tk.LEFT)
        self._src = tk.StringVar(self, value='admin')
        src_cb = ttk.Combobox(bar, textvariable=self._src, values=LOG_SOURCES, state='readonly', width=8)
        src_cb.pack(side=tk.LEFT, padx=(6, 16))
        src_cb.bind('<<ComboboxSelected>>', lambda e: self._show_cached())
        ttk.Label(bar, text=tr('prpa_logs_lines')).pack(side=tk.LEFT)
        self._lines = tk.IntVar(self, value=30)
        ttk.Spinbox(bar, from_=10, to=500, increment=10, width=5, textvariable=self._lines).pack(
            side=tk.LEFT, padx=(6, 16))
        self._fetch_btn = ttk.Button(bar, text=tr('prpa_logs_fetch'), command=self._fetch)
        self._fetch_btn.pack(side=tk.LEFT)
        ttk.Label(bar, text=tr('prpa_logs_filter')).pack(side=tk.LEFT, padx=(24, 6))
        self._filter = tk.StringVar(self)
        self._filter.trace_add('write', lambda *_: self._render())
        ttk.Entry(bar, textvariable=self._filter, width=18).pack(side=tk.LEFT)

        self._info = ttk.Label(self, style='PRPQuiet.TLabel')
        self._info.grid(row=1, column=0, sticky='w', pady=(8, 4))

        txt_f = ttk.Frame(self)
        txt_f.grid(row=2, column=0, sticky='nsew')
        txt_f.columnconfigure(0, weight=1)
        txt_f.rowconfigure(0, weight=1)
        self._text = tk.Text(txt_f, wrap='none', font=self.fonts.mono, relief='flat', borderwidth=0,
                             state='disabled')
        self._text.grid(row=0, column=0, sticky='nsew')
        ysb = ttk.Scrollbar(txt_f, orient=tk.VERTICAL, command=self._text.yview)
        ysb.grid(row=0, column=1, sticky='ns')
        xsb = ttk.Scrollbar(txt_f, orient=tk.HORIZONTAL, command=self._text.xview)
        xsb.grid(row=1, column=0, sticky='ew')
        self._text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)

        foot = ttk.Frame(self)
        foot.grid(row=3, column=0, sticky='ew', pady=(10, 0))
        ttk.Button(foot, text=tr('prpa_logs_clear'), style='PRPDanger.TButton', command=self._clear).pack(
            side=tk.RIGHT)
        ttk.Label(foot, text=tr('prpa_logs_clear_txt'), style='PRPQuiet.TLabel').pack(side=tk.RIGHT, padx=10)
        self._lines_data = []

    @staticmethod
    def _cache_key(src):
        return ('logs', src)

    def on_station(self):
        pal = palette(self)
        style_text(self._text)
        self._text.tag_configure('error', foreground=pal['danger'])
        self._text.tag_configure('warning', foreground=pal['air'])
        self._text.tag_configure('match', underline=True)
        self._show_cached()

    def tick(self, now):
        if self.client is None:
            return
        self._fetch_btn.configure(text=f"{tr('prpa_logs_fetch')}  {tr('prpa_cost').format(fmt_duration(self._estimate_seconds()))}")
        entry = self.client.cached(self._cache_key(self._src.get()))
        self._info.configure(text=self.age_text(self._cache_key(self._src.get())) if entry else tr('prpa_logs_empty'))

    def _estimate_bytes(self):
        try:
            lines = max(1, int(self._lines.get()))
        except (tk.TclError, ValueError):
            lines = 30
        entry = self.client.cached(self._cache_key(self._src.get())) if self.client else None
        if entry and entry.get('wire_bytes') and entry['value'].get('lines'):
            per_line = entry['wire_bytes'] / max(1, len(entry['value']['lines']))
            return int(per_line * lines)
        return int(lines * BYTES_PER_LINE / COMPRESSION_GUESS)

    def _estimate_seconds(self):
        return self.client.seconds_for(self._estimate_bytes()) if self.client else 0

    # ------------------------------------------------------------------
    def _fetch(self):
        src = self._src.get()
        try:
            lines = max(1, min(500, int(self._lines.get())))
        except (tk.TclError, ValueError):
            lines = 30
        self.request('GET_LOGS', {'log': src, 'lines': lines},
                     label=tr('prpa_job_logs').format(src, lines),
                     cache_key=self._cache_key(src), on_done=self._on_logs,
                     expect_bytes=self._estimate_bytes())

    def _on_logs(self, job):
        if not job.ok:
            self.win.report_error(job)
            return
        if job.args.get('log') == self._src.get():
            self._show_cached()

    def _show_cached(self):
        entry = self.client.cached(self._cache_key(self._src.get())) if self.client else None
        self._lines_data = [str(l).rstrip('\n') for l in (entry['value'].get('lines', []) if entry else [])]
        self._render()

    def _render(self):
        flt = self._filter.get().strip().lower()
        self._text.configure(state='normal')
        self._text.delete('1.0', tk.END)
        for line in self._lines_data:
            if flt and flt not in line.lower():
                continue
            level = _LEVEL_RE.search(line)
            level = level.group(1) if level else ''
            tag = 'error' if level in ('ERROR', 'CRITICAL') else 'warning' if level == 'WARNING' else ''
            self._text.insert(tk.END, line + '\n', tag)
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
