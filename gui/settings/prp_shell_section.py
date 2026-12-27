"""
PRIO 104 K1b: the console dialog of PRP > Options (N189; spec prp.md D.2, D.3; KOORDINATION>PRP-71) - the local way
the Linux console over PRP admin on, with the warning first, and the shell keys.

Everything goes to the core at once through the facade (gui/prp/shell_proxy.py -> prp.shell_*), not with the tab:
the facade is local only and CORE_ONLY (a remote GUI sees 'only at the core's computer' and nothing to change).
A new key is made by the core and shown here ONCE for the other station; there is no field to make one up
(SECURITY>PRP-64 SOLL 3). At the other station it is pasted (32 hex / 26 Base32). The list shows pairs, never keys.

The PRP tab saves prp_cfg as a whole: keep_into() puts the core's admin_shell* values into it, so that saving the
tab never changes the console (a stale copy could switch it on again).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from fnc.ax25_fnc import validate_ax25Call
from gui.gui_classes.guiCL_tooltip import Tooltip
from prp.prp_shell_const import PASSWORD_MIN, parse_calls, parse_pasted     # noqa: F401  (no PRP runtime here)

WRAP = 900           # hint and warnings (GUI rule: the page fits 1280x720 in every language)
RED = '#b00020'
CORE_ONLY_TEXT = "only at the core's computer"          # core/ui_port/net_admin.CORE_ONLY_TEXT
SHELL_KEYS = ('admin_shell', 'admin_shell_calls', 'admin_shell_root_ok', 'admin_shell_transcript')


def warning_texts(get_str, state: dict) -> list:
    """ Tk-free: the warnings of the host (state['warnings']: [key, arg]) and of the settings as texts """
    out = []
    for item in state.get('warnings') or []:
        key, arg = (list(item) + ['', ''])[:2]
        text = get_str(str(key))
        out.append(text.format(f' {arg}' if arg and key != 'prp_sh_warn_groups' else arg) if '{}' in text
                   else text)
    if state.get('on') and not state.get('calls'):
        out.append(get_str('prp_sh_warn_nocalls'))
    return out


def brake_text(get_str, brake) -> str:
    """ Tk-free: [[base call or 'all', seconds]] -> 'Blocked ...: MD1ABC (29 min), all (pause) (14 min)' """
    items = []
    for item in brake:
        call, secs = (list(item) + ['', 0])[:2]
        name = get_str('prp_sh_brake_all') if call == 'all' else str(call)
        try:
            minutes = max(1, (int(secs) + 59) // 60)
        except (TypeError, ValueError):
            minutes = 1
        items.append(f'{name} ({minutes} min)')
    return get_str('prp_sh_brake').format(', '.join(items)) if items else get_str('prp_sh_brake_none')


def keep_console_values(proxy, cfg: dict):
    """ the PRP tab saves prp_cfg: the console values of the core, never the tab's copy. Without an answer
    (a remote GUI) the copy stays as it is - the net refuses any change of it anyway (CORE_ONLY) """
    try:
        state = proxy.state() if proxy is not None else None
    except Exception:       # noqa: no answer: the copy stays (see the docstring)
        state = None
    if state is None:
        return
    cfg['admin_shell'] = state.get('on') is True
    cfg['admin_shell_calls'] = list(state.get('calls') or [])
    cfg['admin_shell_root_ok'] = state.get('root_ok') is True
    cfg['admin_shell_transcript'] = state.get('transcript') is True


def on_question(get_str, state, calls) -> str:
    """ the question before switching on: the warning first, then the host's and the settings' warnings """
    text = get_str('prp_sh_ask_on') + '\n\n' + get_str('prp_sh_hint').format(PASSWORD_MIN)
    warns = warning_texts(get_str, dict(state or {}, on=True, calls=calls))
    return text + ('\n\n' + '\n'.join(warns) if warns else '')


class PRPShellSection(ttk.LabelFrame):
    def __init__(self, parent, get_str, own_calls=(), proxy=None, ask=None):
        """ proxy: gui/prp/shell_proxy.ShellProxy (tests: a fake); ask(title, text) -> bool, default a dialog """
        ttk.LabelFrame.__init__(self, parent, text=get_str('prp_sh_title'))
        self._get = get_str
        self._proxy = proxy
        self._ask = ask or (lambda title, text: messagebox.askyesno(title, text, parent=self, icon='warning'))
        self._own_calls = sorted({str(c).upper() for c in own_calls})
        self.state = None
        self.on_var = tk.BooleanVar(self)
        self.root_ok_var = tk.BooleanVar(self)
        self.transcript_var = tk.BooleanVar(self)
        self.calls_var = tk.StringVar(self)
        self.own_var = tk.StringVar(self)
        self.peer_var = tk.StringVar(self)
        self.shown_var = tk.StringVar(self)
        self.paste_var = tk.StringVar(self)
        self._inputs = []

        ttk.Label(self, text=get_str('prp_sh_hint').format(PASSWORD_MIN), wraplength=WRAP).grid(
            row=0, column=0, sticky='w', padx=15, pady=(6, 2))
        self.warn = ttk.Label(self, text='', wraplength=WRAP, foreground=RED)
        self.warn.grid(row=1, column=0, sticky='w', padx=15)
        for row, key, var in ((2, 'prp_sh_enabled', self.on_var), (3, 'prp_sh_root_ok', self.root_ok_var),
                              (4, 'prp_sh_transcript', self.transcript_var)):
            w = ttk.Checkbutton(self, text=get_str(key), variable=var)
            w.grid(row=row, column=0, sticky='w', padx=15)
            self._inputs.append(w)
        line = ttk.Frame(self)                  # calls and buttons in one row: the page fits 1280x720
        line.grid(row=5, column=0, sticky='w', padx=15, pady=2)
        ttk.Label(line, text=get_str('prp_sh_calls')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        w = ttk.Entry(line, textvariable=self.calls_var, width=30)
        w.grid(row=0, column=1, sticky='w', padx=(0, 6))
        self._inputs.append(w)
        for col, key, cmd in ((2, 'prp_sh_apply', self.apply), (3, 'prp_sh_check', self.check_sudo)):
            w = ttk.Button(line, text=get_str(key), command=cmd)
            w.grid(row=0, column=col, padx=(0, 6))
            self._inputs.append(w)
        self.msg = ttk.Label(self, text='', wraplength=WRAP)
        self.msg.grid(row=6, column=0, sticky='w', padx=15)
        brake = ttk.Frame(self)                 # D.8: the block is lifted only here (SECURITY>PRP-67 KANN 1: hint)
        brake.grid(row=7, column=0, sticky='w', padx=15, pady=2)
        self.brake_label = ttk.Label(brake, text='')
        self.brake_label.grid(row=0, column=0, sticky='w', padx=(0, 8))
        w = ttk.Button(brake, text=get_str('prp_sh_brake_lift'), command=self.lift_brake)
        w.grid(row=0, column=1, sticky='w')
        Tooltip(w, get_str('prp_sh_brake_tip'))
        self._inputs.append(w)
        self._build_keys(row=8)
        self.refresh()

    def _build_keys(self, row):
        box = ttk.LabelFrame(self, text=self._get('prp_sh_keys'))
        box.grid(row=row, column=0, sticky='we', padx=15, pady=(2, 6))
        self.tree = ttk.Treeview(box, columns=('a', 'b'), show='headings', height=2, selectmode='browse')
        self.tree.heading('a', text=self._get('prp_sh_call'))
        self.tree.heading('b', text=self._get('prp_sh_call'))
        for col in ('a', 'b'):
            self.tree.column(col, width=110, stretch=True)
        self.tree.grid(row=0, column=0, rowspan=2, sticky='nw', padx=6, pady=(2, 2))
        pair = ttk.Frame(box)
        pair.grid(row=0, column=1, sticky='w', padx=6, pady=2)
        ttk.Label(pair, text=self._get('prp_sh_own')).grid(row=0, column=0, sticky='w', padx=(0, 4))
        w = ttk.Combobox(pair, textvariable=self.own_var, values=self._own_calls, width=10)
        w.grid(row=0, column=1, sticky='w')
        self._inputs.append(w)
        ttk.Label(pair, text=self._get('prp_sh_admin')).grid(row=0, column=2, sticky='w', padx=(10, 4))
        w = ttk.Entry(pair, textvariable=self.peer_var, width=10)
        w.grid(row=0, column=3, sticky='w')
        self._inputs.append(w)
        buttons = ttk.Frame(box)
        buttons.grid(row=1, column=1, sticky='w', padx=6, pady=2)
        for col, key, cmd in ((0, 'prp_sh_key_new', self.new_key), (1, 'prp_sh_key_remove', self.remove_key)):
            w = ttk.Button(buttons, text=self._get(key), command=cmd)
            w.grid(row=0, column=col, padx=(0, 6))
            self._inputs.append(w)
        ttk.Entry(box, textvariable=self.shown_var, width=72, state='readonly').grid(
            row=2, column=0, columnspan=2, sticky='w', padx=6, pady=2)
        paste = ttk.Frame(box)
        paste.grid(row=3, column=0, columnspan=2, sticky='w', padx=6, pady=2)
        ttk.Label(paste, text=self._get('prp_sh_key_paste')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        w = ttk.Entry(paste, textvariable=self.paste_var, width=40, show='\u2022')
        w.grid(row=0, column=1, sticky='w', padx=(0, 6))
        self._inputs.append(w)
        w = ttk.Button(paste, text=self._get('prp_sh_key_set'), command=self.save_pasted)
        w.grid(row=0, column=2, sticky='w')
        self._inputs.append(w)
        self.key_msg = ttk.Label(box, text='', wraplength=WRAP)
        self.key_msg.grid(row=4, column=0, columnspan=2, sticky='w', padx=6, pady=(0, 2))

    # ------------------------------------------------------------------ state
    def _say(self, label, text, error=False):
        label.configure(text=text, foreground=RED if error else '')

    def _error(self, label, error: str):
        if CORE_ONLY_TEXT in str(error):
            self._say(label, self._get('prp_sh_core_only'), error=True)
        else:
            self._say(label, self._get('prp_sh_err').format(str(error)[:100]), error=True)

    def _enable(self, on: bool):
        for w in self._inputs:
            w.state(['!disabled'] if on else ['disabled'])

    def refresh(self):
        """ reads prp.shell_state; without it (no core, a remote GUI) nothing can be changed here """
        self.tree.delete(*self.tree.get_children())
        try:
            if self._proxy is None:
                raise LookupError(CORE_ONLY_TEXT)
            self.state = self._proxy.state()
        except Exception as ex:
            self.state = None
            self._enable(False)
            self._error(self.msg, str(ex))
            return
        self._enable(True)
        state = self.state
        self.on_var.set(state.get('on') is True)
        self.root_ok_var.set(state.get('root_ok') is True)
        self.transcript_var.set(state.get('transcript') is True)
        self.calls_var.set(', '.join(str(c) for c in state.get('calls') or []))
        self._show_warnings(state)
        self.brake_label.configure(text=brake_text(self._get, state.get('brake') or []))
        for a, b in state.get('pairs') or []:
            self.tree.insert('', 'end', values=(a, b))

    def _show_warnings(self, state):
        texts = warning_texts(self._get, state)
        self.warn.configure(text='\n'.join(texts) if texts else self._get('prp_sh_no_warn'),
                            foreground=RED if texts else '')

    def keep_into(self, cfg: dict):
        keep_console_values(self._proxy, cfg)

    # ------------------------------------------------------------------ switches
    def apply(self) -> bool:
        calls, bad = parse_calls(self.calls_var.get())
        if bad is not None:
            self._say(self.msg, self._get('prp_sh_err').format(bad), error=True)
            return False
        on = bool(self.on_var.get())
        was_on = bool(self.state and self.state.get('on') is True)
        if on and not was_on:
            if not self._ask(self._get('prp_sh_title'), on_question(self._get, self.state, calls)):
                self.on_var.set(False)
                return False

        def done(ok, error, result):
            if not ok:
                self._error(self.msg, error)
                return
            self._say(self.msg, self._get('prp_sh_saved'))
            self.refresh()
        self._proxy.send('prp.shell_set', done, on=on, calls=calls, root_ok=bool(self.root_ok_var.get()),
                         transcript=bool(self.transcript_var.get()))
        return True

    def lift_brake(self):
        def done(ok, error, result):
            if not ok:
                self._error(self.msg, error)
                return
            self._say(self.msg, self._get('prp_sh_saved'))
            self.refresh()
        self._proxy.send('prp.shell_brake_lift', done)

    def check_sudo(self):
        def done(ok, error, result):
            if not ok:
                self._error(self.msg, error)
                return
            self._show_warnings(dict(self.state or {}, warnings=result.get('warnings') or []))
        self._proxy.send('prp.shell_check', done)

    # ------------------------------------------------------------------ keys
    def _on_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        a, b = self.tree.item(sel[0], 'values')[:2]
        own = a if a in self._own_calls else b
        self.own_var.set(own)
        self.peer_var.set(b if own == a else a)
        self.shown_var.set('')

    def _pair(self):
        own, peer = self.own_var.get().strip().upper(), self.peer_var.get().strip().upper()
        if not validate_ax25Call(own) or not validate_ax25Call(peer) or own == peer:
            self._say(self.key_msg, self._get('prp_sh_err_call'), error=True)
            return None
        return own, peer

    def new_key(self) -> bool:
        pair = self._pair()
        if pair is None:
            return False
        self.shown_var.set('')

        def done(ok, error, result):
            if not ok:
                self._error(self.key_msg, error)
                return
            self.shown_var.set(f"{result.get('hex', '')}    {result.get('b32', '')}")
            self._say(self.key_msg, self._get('prp_sh_key_new_hint').format(' - '.join(pair)))
            self._refresh_pairs()
        self._proxy.send('prp.shell_key_new', done, own=pair[0], peer=pair[1])
        return True

    def save_pasted(self) -> bool:
        pair = self._pair()
        if pair is None:
            return False
        text = self.paste_var.get()
        try:
            parse_pasted(text)              # S29: checked here and again in the core
        except ValueError:
            self._say(self.key_msg, self._get('prp_sh_err_key'), error=True)
            return False
        self.paste_var.set('')              # sent: the field is cleared, set or not

        def done(ok, error, result):
            if not ok:
                self._error(self.key_msg, error)
                return
            self._say(self.key_msg, self._get('prp_sh_key_saved').format(' - '.join(pair)))
            self._refresh_pairs()
        self._proxy.send('prp.shell_key_set', done, own=pair[0], peer=pair[1], secret=text)
        return True

    def remove_key(self) -> bool:
        pair = self._pair()
        if pair is None:
            return False
        self.shown_var.set('')

        def done(ok, error, result):
            if not ok:
                self._error(self.key_msg, error)
                return
            self._say(self.key_msg, self._get('prp_sh_removed').format(' - '.join(pair)))
            self._refresh_pairs()
        self._proxy.send('prp.shell_key_remove', done, own=pair[0], peer=pair[1])
        return True

    def _refresh_pairs(self):
        shown = self.shown_var.get()
        self.refresh()
        self.shown_var.set(shown)           # the new key stays visible until the next selection
