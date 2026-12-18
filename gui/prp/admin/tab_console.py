"""
Tab Konsole: Admin-Anfragen direkt eingeben, Antworten als formatiertes JSON.
Der einzige Ort mit Roh-Daten - für Sysops, die genau wissen, was sie abfragen.

Eingabe:  SYS_INFO
          GET_CONFIG op=get key=gui
          GET_LOGS {"log": "bbs", "lines": 20}
Tab vervollständigt den Befehl, Pfeil hoch/runter blättert im Verlauf.
"""
import json
import tkinter as tk
from tkinter import ttk

from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from .common import TabBase
from .theme import style_text, tr, palette, fmt_bytes, fmt_duration

HISTORY_MAX = 50
DANGEROUS = ('RESTART_POPT', 'REBOOT', 'SHUTDOWN', 'DISCONNECT_ALL', 'RUN_COMMAND',
             'CLEAR_LOGS', 'CLEAR_STATS', 'SET_CONFIG', 'SET_USERDB')


def _printable(value):
    """ Ergebnis für json.dumps: Binäranteile (v2 '_raw') als Text bzw. Größe statt TypeError """
    if isinstance(value, dict):
        return {k: _printable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_printable(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        try:
            return bytes(value).decode('utf-8')
        except UnicodeDecodeError:
            return f'<{len(value)} B binär>'
    return value


def parse_console_line(line: str):
    """ 'GET_CONFIG op=get key=gui' -> ('GET_CONFIG', {'op': 'get', 'key': 'gui'}); ValueError bei Fehler """
    line = line.strip()
    if not line:
        raise ValueError('empty')
    name, _, rest = line.partition(' ')
    name = name.upper()
    if name not in ADMIN_SUB_OP:
        raise ValueError(tr('prpa_con_unknown').format(name))
    rest = rest.strip()
    if not rest:
        return name, {}
    if rest.startswith('{'):
        args = json.loads(rest)
        if not isinstance(args, dict):
            raise ValueError(tr('prpa_con_bad_args'))
        return name, args
    args = {}
    for tok in rest.split():
        key, sep, val = tok.partition('=')
        if not sep or not key:
            raise ValueError(tr('prpa_con_bad_args'))
        try:
            args[key] = json.loads(val)        # Zahlen, true/false, "text"
        except json.JSONDecodeError:
            args[key] = val
    return name, args


class ConsoleTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._history = []
        self._hist_idx = 0

        out_f = ttk.Frame(self)
        out_f.grid(row=0, column=0, sticky='nsew')
        out_f.columnconfigure(0, weight=1)
        out_f.rowconfigure(0, weight=1)
        self._out = tk.Text(out_f, wrap='word', font=self.fonts.mono, relief='flat', borderwidth=0,
                            state='disabled', padx=6, pady=4)
        self._out.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(out_f, orient=tk.VERTICAL, command=self._out.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self._out.configure(yscrollcommand=sb.set)

        in_f = ttk.Frame(self)
        in_f.grid(row=1, column=0, sticky='ew', pady=(8, 0))
        in_f.columnconfigure(0, weight=1)
        self._var = tk.StringVar(self)
        self._entry = ttk.Entry(in_f, textvariable=self._var, font=self.fonts.mono)
        self._entry.grid(row=0, column=0, sticky='ew')
        ttk.Button(in_f, text=tr('prpa_con_send'), command=self._send).grid(row=0, column=1, padx=(8, 0))
        ttk.Label(self, text=tr('prpa_con_hint'), style='PRPQuiet.TLabel').grid(row=2, column=0, sticky='w',
                                                                               pady=(4, 0))
        self._entry.bind('<Return>', lambda e: self._send())
        self._entry.bind('<Up>', lambda e: self._hist(-1))
        self._entry.bind('<Down>', lambda e: self._hist(1))
        self._entry.bind('<Tab>', self._complete)

    def on_station(self):
        # Ausgabe der vorigen Station weg: sonst sieht es aus, als liefe die nächste Eingabe dorthin
        self._out.configure(state='normal')
        self._out.delete('1.0', tk.END)
        self._out.configure(state='disabled')
        if self.prp is not None:
            self._write(tr('prpa_con_station').format(self.call), 'meta')
        pal = palette(self)
        style_text(self._out)
        self._out.tag_configure('cmd', font=self.fonts.mono_bold)
        self._out.tag_configure('err', foreground=pal['danger'])
        self._out.tag_configure('meta', foreground=pal['quiet'])

    def focus_input(self):
        self._entry.focus_set()

    # ------------------------------------------------------------------
    def _write(self, text, tag=''):
        self._out.configure(state='normal')
        self._out.insert(tk.END, text + '\n', tag)
        self._out.see(tk.END)
        self._out.configure(state='disabled')

    def _send(self):
        line = self._var.get().strip()
        if not line or self.client is None:
            return
        if not self._history or self._history[-1] != line:
            self._history.append(line)
            del self._history[:-HISTORY_MAX]
        self._hist_idx = len(self._history)
        try:
            name, args = parse_console_line(line)
        except (ValueError, json.JSONDecodeError) as e:
            self._write(f'> {line}', 'cmd')
            self._write(str(e) or tr('prpa_con_bad_args'), 'err')
            return
        if name in DANGEROUS:
            self._write(f'> {line}', 'cmd')
            self._write(tr('prpa_con_dangerous'), 'err')
            return
        self._var.set('')
        self._write(f'> {line}', 'cmd')
        self.request(name, args, label=tr('prpa_job_console').format(name), on_done=self._on_done)

    def _on_done(self, job):
        took = (job.done_at - (job.sent_at or job.created)) if job.done_at else 0
        meta = tr('prpa_con_meta').format(job.sub_op, fmt_bytes(job.rx_total), fmt_duration(took))
        self._write(meta, 'meta')
        if job.result is not None:
            self._write(json.dumps(_printable(job.result), indent=2, ensure_ascii=False), '' if job.ok else 'err')
        else:
            self._write(tr('prpa_error_reason').format(job.error), 'err')

    def _hist(self, step):
        if not self._history:
            return 'break'
        self._hist_idx = max(0, min(len(self._history), self._hist_idx + step))
        self._var.set(self._history[self._hist_idx] if self._hist_idx < len(self._history) else '')
        self._entry.icursor(tk.END)
        return 'break'

    def _complete(self, _event):
        text = self._var.get()
        if ' ' in text.strip():
            return 'break'
        prefix = text.strip().upper()
        names = sorted(n for n in ADMIN_SUB_OP if n.startswith(prefix) and n not in DANGEROUS)
        if len(names) == 1:
            self._var.set(names[0] + ' ')
        elif names:
            common = names[0]
            for n in names[1:]:
                while not n.startswith(common):
                    common = common[:-1]
            if len(common) > len(prefix):
                self._var.set(common)
            else:
                self._write('  '.join(names), 'meta')
        self._entry.icursor(tk.END)
        return 'break'
