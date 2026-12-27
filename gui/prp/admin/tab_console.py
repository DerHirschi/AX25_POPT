"""
Tab Konsole: Admin-Anfragen direkt eingeben, Antworten als formatiertes JSON.
Der einzige Ort mit Roh-Daten - für Sysops, die genau wissen, was sie abfragen.

Eingabe:  SYS_INFO
          GET_CONFIG op=get key=gui
          GET_LOGS {"log": "bbs", "lines": 20}
Tab vervollständigt den Befehl, Pfeil hoch/runter blättert im Verlauf.

PRIO 104 K6 (spec prp.md D.12): second mode "Linux shell" in this tab (no tab of its own) - head line, the pair's
shell key (set / not set), output, input with history, Open / Ctrl-C / Close, the throttle. Everything signed and
checked in the core (prp/prp_shell/client.py); answers without a valid tag are never shown. Below PRP_VER_SHELL the
mode is greyed out with "the peer has no console".
"""
import json
import tkinter as tk
from tkinter import ttk

from prp.prp_admin.admin_const import ADMIN_SUB_OP
from prp.prp_shell_const import parse_pasted
from .common import TabBase
from .shell_link import ShellLink
from .theme import style_text, tr, palette, fmt_bytes, fmt_duration

HISTORY_MAX = 50
SHELL_LINES_MAX = 5000      # SECURITY>PRP-72 KANN 1: the output field keeps the newest lines only
SHELL_POLL_S = 1.0          # the window reads the core's shell rows this often (the core polls the remote)
SH_KINDS = {'in': 'cmd', 'out': '', 'err': 'err', 'drop': 'err', 'unsigned': 'err', 'end': 'meta', 'open': 'meta',
            'intr': 'meta', 'dropped': 'meta'}
DANGEROUS = ('RESTART_POPT', 'REBOOT', 'SHUTDOWN', 'DISCONNECT_ALL', 'RUN_COMMAND',
             'CLEAR_LOGS', 'CLEAR_STATS', 'SET_CONFIG', 'SET_USERDB', 'SHELL')     # SHELL: the mode Linux shell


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
        self.rowconfigure(1, weight=1)
        self._history = []
        self._hist_idx = 0
        self._mode = tk.StringVar(self, value='req')
        modes = ttk.Frame(self)
        modes.grid(row=0, column=0, sticky='w', pady=(0, 8))
        ttk.Radiobutton(modes, text=tr('prpa_sh_mode_req'), value='req', variable=self._mode,
                        command=self._mode_changed).grid(row=0, column=0, padx=(0, 12))
        self._sh_radio = ttk.Radiobutton(modes, text=tr('prpa_sh_mode_sh'), value='sh', variable=self._mode,
                                         command=self._mode_changed)
        self._sh_radio.grid(row=0, column=1)
        self._req_f = ttk.Frame(self)
        self._req_f.grid(row=1, column=0, sticky='nsew')
        self._req_f.columnconfigure(0, weight=1)
        self._req_f.rowconfigure(0, weight=1)
        self._sh = ShellPane(self, self)
        self._sh.grid(row=1, column=0, sticky='nsew')
        self._sh.grid_remove()
        self._build_requests(self._req_f)

    def _mode_changed(self):
        if self._mode.get() == 'sh':
            self._req_f.grid_remove()
            self._sh.grid()
            self._sh.refresh()
        else:
            self._sh.grid_remove()
            self._req_f.grid()
        self.focus_input()

    def tick(self, now):
        if self._mode.get() == 'sh':
            self._sh.tick(now)

    def _build_requests(self, frame):
        out_f = ttk.Frame(frame)
        out_f.grid(row=0, column=0, sticky='nsew')
        out_f.columnconfigure(0, weight=1)
        out_f.rowconfigure(0, weight=1)
        self._out = tk.Text(out_f, wrap='word', font=self.fonts.mono, relief='flat', borderwidth=0,
                            state='disabled', padx=6, pady=4)
        self._out.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(out_f, orient=tk.VERTICAL, command=self._out.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self._out.configure(yscrollcommand=sb.set)

        in_f = ttk.Frame(frame)
        in_f.grid(row=1, column=0, sticky='ew', pady=(8, 0))
        in_f.columnconfigure(0, weight=1)
        self._var = tk.StringVar(self)
        self._entry = ttk.Entry(in_f, textvariable=self._var, font=self.fonts.mono)
        self._entry.grid(row=0, column=0, sticky='ew')
        ttk.Button(in_f, text=tr('prpa_con_send'), command=self._send).grid(row=0, column=1, padx=(8, 0))
        ttk.Label(frame, text=tr('prpa_con_hint'), style='PRPQuiet.TLabel').grid(row=2, column=0, sticky='w',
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
        self._sh.on_station()

    def focus_input(self):
        if self._mode.get() == 'sh':
            self._sh.focus_input()
        else:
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
        names = sorted(n for n in ADMIN_SUB_OP if n.startswith(prefix) and n not in DANGEROUS and n != 'SHELL')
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


class ShellPane(ttk.Frame):
    """ K6: the Linux shell of the station (spec D.12); tab: the ConsoleTab (prp, fonts, win) """

    def __init__(self, master, tab):
        super().__init__(master)
        self._tab = tab
        self._link = None
        self._since = 0
        self._rows = {}
        self._next_read = 0.0
        self._history = []
        self._hist_idx = 0
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        fonts = tab.fonts
        ttk.Label(self, text=tr('prpa_sh_head'), style='PRPQuiet.TLabel').grid(row=0, column=0, sticky='w')
        key_f = ttk.Frame(self)
        key_f.grid(row=1, column=0, sticky='ew', pady=(6, 6))
        key_f.columnconfigure(1, weight=1)
        self._key_lbl = ttk.Label(key_f, text='')
        self._key_lbl.grid(row=0, column=0, sticky='w', padx=(0, 10))
        self._key_var = tk.StringVar(self)
        self._key_entry = ttk.Entry(key_f, textvariable=self._key_var, show='*', width=34, font=fonts.mono)
        self._key_entry.grid(row=0, column=1, sticky='w')
        self._key_btn = ttk.Button(key_f, text=tr('prpa_sh_key_set'), command=self.set_key)
        self._key_btn.grid(row=0, column=2, padx=(8, 0))
        out_f = ttk.Frame(self)
        out_f.grid(row=2, column=0, sticky='nsew')
        out_f.columnconfigure(0, weight=1)
        out_f.rowconfigure(0, weight=1)
        self._out = tk.Text(out_f, wrap='char', font=fonts.mono, relief='flat', borderwidth=0, state='disabled',
                            padx=6, pady=4)
        self._out.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(out_f, orient=tk.VERTICAL, command=self._out.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self._out.configure(yscrollcommand=sb.set)
        in_f = ttk.Frame(self)
        in_f.grid(row=3, column=0, sticky='ew', pady=(8, 0))
        in_f.columnconfigure(0, weight=1)
        self._var = tk.StringVar(self)
        self._entry = ttk.Entry(in_f, textvariable=self._var, font=fonts.mono)
        self._entry.grid(row=0, column=0, sticky='ew')
        self._buttons = {}
        for col, (op, key) in enumerate((('open', 'prpa_sh_open'), ('intr', 'prpa_sh_intr'),
                                         ('close', 'prpa_sh_close')), start=1):
            btn = ttk.Button(in_f, text=tr(key), command=lambda o=op: self.send(o))
            btn.grid(row=0, column=col, padx=(8, 0))
            self._buttons[op] = btn
        self._state_lbl = ttk.Label(self, text='', style='PRPQuiet.TLabel')
        self._state_lbl.grid(row=4, column=0, sticky='w', pady=(4, 0))
        self._entry.bind('<Return>', lambda e: self.send_line())
        self._entry.bind('<Up>', lambda e: self._hist(-1))
        self._entry.bind('<Down>', lambda e: self._hist(1))
        self._entry.bind('<Control-c>', lambda e: (self.send('intr'), 'break')[1])

    # ------------------------------------------------------------------
    def on_station(self):
        prp = self._tab.prp
        self._link = ShellLink(prp) if prp is not None and hasattr(prp, 'ch_id') else None
        self._since, self._rows = 0, {}
        self._out.configure(state='normal')
        self._out.delete('1.0', tk.END)
        self._out.configure(state='disabled')
        pal = palette(self)
        style_text(self._out)
        self._out.tag_configure('cmd', font=self._tab.fonts.mono_bold)
        self._out.tag_configure('err', foreground=pal['danger'])
        self._out.tag_configure('meta', foreground=pal['quiet'])
        self._show_state()

    def focus_input(self):
        self._entry.focus_set()

    def tick(self, now):
        if now >= self._next_read:
            self.refresh(now)

    def refresh(self, now=0.0):
        import time
        self._next_read = (now or time.monotonic()) + SHELL_POLL_S
        if self._link is None:
            self._rows = {}
            self._show_state()
            return
        rows = self._link.rows(self._since)
        if not isinstance(rows, dict):
            if self._link.remote():         # R73 (gap audit R2): say why instead of a silent grey
                self._rows = {}
                self._show_state()
                self._state_lbl.configure(text=tr('prp_sh_core_only'))
            return
        self._rows = rows
        for n, kind, text in rows.get('entries') or ():
            self._since = max(self._since, int(n))
            self._show_entry(kind, text)
        self._show_state()

    def _show_entry(self, kind, text):
        if kind == 'in':
            text = f'$ {text}'
        elif kind == 'drop':
            text = tr('prpa_sh_dropped')
        elif kind == 'unsigned':
            text = tr('prpa_sh_unsigned')
        elif kind == 'end':
            text = tr('prpa_sh_ended').format(text)
        elif kind == 'intr':
            text = tr('prpa_sh_intr_n').format(text)
        elif kind == 'dropped':
            text = tr('prpa_sh_drop_n').format(text)
        elif kind == 'open':
            parts = (str(text).split('|') + ['?', '?', '?'])[:3]
            text = tr('prpa_sh_opened').format(*parts)
        elif kind == 'err' and text == 'the peer has no console':
            text = tr('prpa_sh_no_console')
        if text:
            self._write(str(text), SH_KINDS.get(kind, 'meta'), newline=kind != 'out')

    def _write(self, text, tag='', newline=True):
        self._out.configure(state='normal')
        self._out.insert(tk.END, text + ('\n' if newline and not text.endswith('\n') else ''), tag)
        lines = int(self._out.index('end-1c').split('.')[0])
        if lines > SHELL_LINES_MAX:
            self._out.delete('1.0', f'{lines - SHELL_LINES_MAX + 1}.0')
        self._out.see(tk.END)
        self._out.configure(state='disabled')

    def _show_state(self):
        rows = self._rows or {}
        own, peer = rows.get('own') or '', rows.get('peer') or ''
        self._key_lbl.configure(text=tr('prpa_sh_key').format(own or '?', peer or '?', tr(
            'prpa_sh_key_on' if rows.get('key_set') else 'prpa_sh_key_off')))
        state = rows.get('state', '')
        usable = bool(rows) and not rows.get('too_old')
        is_open = state == 'open'
        self._buttons['open'].state(['!disabled'] if usable and state in ('idle', 'ended') else ['disabled'])
        for op in ('intr', 'close'):
            self._buttons[op].state(['!disabled'] if usable and is_open else ['disabled'])
        self._entry.state(['!disabled'] if usable and is_open else ['disabled'])
        for w in (self._key_entry, self._key_btn):
            w.state(['!disabled'] if own and peer else ['disabled'])
        if rows.get('too_old'):
            text = tr('prpa_sh_no_console')
        elif is_open:
            text = tr('prpa_sh_rate').format(rows.get('rate') or '?')
            if rows.get('warn'):
                text += ' · ' + tr('prpa_sh_warn').format(rows.get('warn'))
        else:
            text = tr('prpa_sh_ended').format(rows.get('end')) if rows.get('end') else ''
        self._state_lbl.configure(text=text)
        try:
            self._tab._sh_radio.state(['disabled'] if rows.get('too_old') and self._tab._mode.get() != 'sh'
                                      else ['!disabled'])
        except (AttributeError, tk.TclError):
            pass        # the tab is being built or closed: the radio follows with the next refresh

    # ------------------------------------------------------------------ ops
    def send(self, op, line=''):
        if self._link is None:
            return False

        def done(ok, error):
            if not ok:
                self._write(tr('prpa_sh_not_sent').format(error), 'err')
            self.refresh()
        return self._link.send(op, done, line=line)

    def send_line(self):
        line = self._var.get()
        if not line.strip():
            return 'break'
        if not self._history or self._history[-1] != line:
            self._history.append(line)
            del self._history[:-HISTORY_MAX]
        self._hist_idx = len(self._history)
        self._var.set('')
        self.send('line', line)
        return 'break'

    def _hist(self, step):
        if not self._history:
            return 'break'
        self._hist_idx = max(0, min(len(self._history), self._hist_idx + step))
        self._var.set(self._history[self._hist_idx] if self._hist_idx < len(self._history) else '')
        self._entry.icursor(tk.END)
        return 'break'

    def set_key(self):
        rows = self._rows or {}
        own, peer, text = rows.get('own'), rows.get('peer'), self._key_var.get()
        if self._link is None or not own or not peer:
            return False
        try:
            parse_pasted(text)              # checked here too: a typo never leaves the window
        except ValueError as ex:
            self._write(tr('prpa_sh_not_sent').format(ex), 'err')
            return False
        self._key_var.set('')

        def done(ok, error, _result):
            self._write(tr('prpa_sh_key_saved') if ok else tr('prpa_sh_not_sent').format(error), '' if ok else 'err')
            self.refresh()
        return self._link.set_key(own, peer, text.strip(), done)
