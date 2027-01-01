"""
R83 N2 (P182 A, user decision): the dialog "TX lock ..." - the rules of the TX lock between Dire Wolf ports
(core/ext_process/tx_lock), opened by a button on the Dire Wolf status tab of the port settings. No new tab, no new
page. The model is txlock_model (Tk-free). The core is asked without waiting (core_link.query_async: ext.txlock), the
rules go back with ext.txlock_set (core_link.call_then: admin, audited). Factory: no rule, the lock is off.

Left the list of rules (new / delete), right the selected rule: on, its ports (the ports with a Dire Wolf of PoPT),
what locks, the direction and the port with right of way, hold and longest lock. Below the state of the lock as
text and OK / Cancel. One dialog per settings window (open() lifts an open one).
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings import core_link
from gui.settings.port_settings import txlock_model as tm
from gui.settings.port_settings.common import show_state

LIST_ROWS = 8
PORT_COLS = 5               # 20 ports in 4 rows: 4 columns were 157 px too high, 7 were 19 px too wide (+10 %)
WRAP = 820
_OPEN_ATTR = '_dw_txlock_dialog'        # on the settings window: the open dialog


def open_dialog(parent, get, win):
    """ the dialog for the settings window win (an open one is lifted); -> TxLockDialog """
    top = parent.winfo_toplevel()
    old = getattr(top, _OPEN_ATTR, None)
    if old is not None and old.alive():
        old.top.lift()
        return old
    dialog = TxLockDialog(parent, get, win)
    setattr(top, _OPEN_ATTR, dialog)
    return dialog


class TxLockDialog:
    def __init__(self, parent, get, win):
        self._get, self._win = get, win
        self._form = tm.form_of({})
        self._sel = None                    # index of the rule shown on the right
        self._again = AskAgain()            # the read of ext.txlock, again after a timeout (R73)
        self._loading = True
        self.top = top = tk.Toplevel(parent)
        top.title(get('dw_tl_title'))
        top.transient(parent.winfo_toplevel())
        top.protocol('WM_DELETE_WINDOW', self.close)
        top.busy = lambda: self._loading     # GUI-300: P176 takes the window once the answer is in
        top.bind('<Escape>', lambda _e=None: self.close())
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text=get('dw_tl_intro'), wraplength=WRAP, justify='left').grid(
            row=0, column=0, columnspan=2, sticky='w', padx=12, pady=(10, 6))
        self._build_list(top)
        self._build_rule(top)
        self._state = ttk.Label(top, wraplength=WRAP, justify='left')
        self._state.grid(row=2, column=0, columnspan=2, sticky='w', padx=12, pady=(6, 0))
        self._msg = ttk.Label(top, wraplength=WRAP, justify='left')
        self._msg.grid(row=3, column=0, columnspan=2, sticky='w', padx=12)
        buttons = ttk.Frame(top)
        buttons.grid(row=4, column=0, columnspan=2, sticky='e', padx=12, pady=(6, 10))
        self._ok = ttk.Button(buttons, text='OK', command=self._save)
        self._ok.grid(row=0, column=0, padx=(0, 6))
        ttk.Button(buttons, text=get('cancel'), command=self.close).grid(row=0, column=1)
        self._show()
        self._load()

    # ------------------------------------------------------------------ build
    def _build_list(self, top):
        frame = ttk.LabelFrame(top, text=self._get('dw_tl_rules'), padding=(8, 4))
        frame.grid(row=1, column=0, sticky='nsw', padx=(12, 6))
        self._list = tk.Listbox(frame, height=LIST_ROWS, width=30, exportselection=False, activestyle='none')
        self._list.grid(row=0, column=0, columnspan=2, sticky='nsew')
        self._list.bind('<<ListboxSelect>>', self._on_select)
        self._new = ttk.Button(frame, text=self._get('dw_tl_new'), command=self._add)
        self._new.grid(row=1, column=0, sticky='w', pady=(4, 0))
        self._del = ttk.Button(frame, text=self._get('dw_tl_delete'), command=self._remove)
        self._del.grid(row=1, column=1, sticky='e', pady=(4, 0))

    def _build_rule(self, top):
        get = self._get
        frame = self._rule_frame = ttk.LabelFrame(top, text=get('dw_tl_rule'), padding=(10, 4))
        frame.grid(row=1, column=1, sticky='nsew', padx=(6, 12))
        frame.columnconfigure(1, weight=1)
        self._on = tk.BooleanVar(frame, value=True)
        ttk.Checkbutton(frame, text=get('dw_tl_on'), variable=self._on, command=self._take).grid(
            row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(frame, text=get('dw_tl_ports')).grid(row=1, column=0, sticky='nw', pady=(4, 0))
        self._ports_frame = ttk.Frame(frame)
        self._ports_frame.grid(row=1, column=1, sticky='w', pady=(4, 0))
        self._port_vars = {}
        self._events = self._combo(frame, 2, 'dw_tl_events', tm.EVENTS, tm.EVENT_KEYS)
        self._direction = self._combo(frame, 3, 'dw_tl_direction', tm.DIRECTIONS, tm.DIRECTION_KEYS)
        ttk.Label(frame, text=get('dw_tl_first')).grid(row=4, column=0, sticky='w', pady=2)
        first = ttk.Frame(frame)
        first.grid(row=4, column=1, sticky='w')
        self._first_var = tk.StringVar(frame)
        self._first = ttk.Combobox(first, textvariable=self._first_var, state='readonly', width=16)
        self._first.grid(row=0, column=0, sticky='w')
        self._first.bind('<<ComboboxSelected>>', lambda _e=None: self._take())
        self._first_note = ttk.Label(first, text=get('dw_tl_first_off'))      # grey as text too (GUI-2 rule)
        self._first_note.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._hold = self._entry(frame, 5, 'dw_tl_hold')
        self._max = self._entry(frame, 6, 'dw_tl_max')

    def _combo(self, frame, row, label, values, keys):
        ttk.Label(frame, text=self._get(label)).grid(row=row, column=0, sticky='w', pady=2)
        texts = [self._get(keys[v]) for v in values]
        var = tk.StringVar(frame, value=texts[0])
        box = ttk.Combobox(frame, textvariable=var, state='readonly', values=texts,
                           width=max(len(t) for t in texts) + 2)
        box.grid(row=row, column=1, sticky='w', pady=2)
        box.bind('<<ComboboxSelected>>', lambda _e=None: self._take())
        box.choices = dict(zip(texts, values))
        box.texts = dict(zip(values, texts))
        return box

    def _entry(self, frame, row, label):
        ttk.Label(frame, text=self._get(label)).grid(row=row, column=0, sticky='w', pady=2)
        var = tk.StringVar(frame)
        entry = ttk.Entry(frame, textvariable=var, width=8)
        entry.grid(row=row, column=1, sticky='w', pady=2)
        entry.bind('<FocusOut>', lambda _e=None: self._take())
        entry.bind('<KeyRelease>', lambda _e=None: self._take())
        entry.var = var
        return entry

    # ------------------------------------------------------------------ core
    def _load(self):
        if not core_link.query_async(self._win, 'ext.txlock', self._loaded):
            self._loading = False
            show_state(self._msg, 'down', self._get('dw_tl_no_core'))
            self._ok.state(['disabled'])
            self._show()

    def _loaded(self, ok, error, answer):
        if not self.alive():
            return
        self._loading = False
        if not ok or not isinstance(answer, dict):
            show_state(self._msg, 'down', self._get('dw_tl_refused').format(error or self._get('dw_tl_no_core')))
            self._ok.state(['disabled'])
            self._show()
            after_again(self.top, self._again, self._load)  # no answer is 'unknown': asked again (NETMAP-LEER)
            return
        self._again.answered()
        self.set_form(tm.form_of(answer))

    def set_form(self, form: dict):
        """ the form (tests; after the core's answer) """
        self._form = form
        self._sel = 0 if form['rules'] else None
        self._ok.state(['!disabled'])
        self._show()

    def _save(self):
        self._take()
        errors = tm.errors(self._form)
        if errors:
            key, args = errors[0]
            show_state(self._msg, 'down', self._get(key).format(*args))
            return
        rules = tm.rules_of_form(self._form)
        if not core_link.call_then(self._win, 'ext.txlock_set', self._saved, rules=rules):
            show_state(self._msg, 'down', self._get('dw_tl_no_core'))
            return
        self._ok.state(['disabled'])

    def _saved(self, ok, error):
        if not self.alive():
            return
        self._ok.state(['!disabled'])
        if ok:
            self.close()
            return
        show_state(self._msg, 'down', self._get('dw_tl_refused').format(error or ''))

    # ------------------------------------------------------------------ form <-> widgets
    def _add(self):
        rules = self._form['rules']
        if len(rules) >= tm.RULES_MAX:
            show_state(self._msg, 'wait', self._get('dw_tl_max_rules').format(tm.RULES_MAX))
            return
        self._take()
        rules.append(tm.new_rule_form([pid for pid, _l in self._form['ports']]))
        self._sel = len(rules) - 1
        self._show()

    def _remove(self):
        if self._sel is None:
            return
        del self._form['rules'][self._sel]
        self._sel = min(self._sel, len(self._form['rules']) - 1) if self._form['rules'] else None
        self._show()

    def _on_select(self, _event=None):
        picked = self._list.curselection()
        if not picked or picked[0] == self._sel:
            return
        self._take()
        self._sel = picked[0]
        self._show()

    def _rule(self):
        rules = self._form['rules']
        return rules[self._sel] if self._sel is not None and self._sel < len(rules) else None

    def _take(self):
        """ the widgets of the rule on the right -> its form """
        rule = self._rule()
        if rule is None:
            return
        rule['on'] = bool(self._on.get())
        rule['ports'] = [pid for pid, var in self._port_vars.items() if var.get()]
        rule['events'] = self._events.choices.get(self._events.get(), 'tx')
        rule['direction'] = self._direction.choices.get(self._direction.get(), 'mutual')
        labels = dict((label, pid) for pid, label in self._form['ports'])
        rule['first'] = labels.get(self._first_var.get(), rule['ports'][0] if rule['ports'] else None)
        rule['hold_ms'] = self._hold.var.get()
        rule['max_ms'] = self._max.var.get()
        self._show_list()
        self._show_first(rule)

    def _show(self):
        self._show_list()
        self._show_ports()
        rule = self._rule()
        has = rule is not None
        for child in self._rule_frame.winfo_children():
            self._enable(child, has)
        self._del.state(['!disabled'] if has else ['disabled'])
        can_add = bool(self._form['ports']) and not self._loading and len(self._form['rules']) < tm.RULES_MAX
        self._new.state(['!disabled'] if can_add else ['disabled'])
        if has:
            self._on.set(rule['on'])
            for pid, var in self._port_vars.items():
                var.set(pid in rule['ports'])
            self._events.set(self._events.texts.get(rule['events'], ''))
            self._direction.set(self._direction.texts.get(rule['direction'], ''))
            self._hold.var.set(rule['hold_ms'])
            self._max.var.set(rule['max_ms'])
            self._show_first(rule)
        self._show_state()

    def _enable(self, widget, on):
        try:
            widget.state(['!disabled'] if on else ['disabled'])
        except (AttributeError, tk.TclError):
            pass                    # a frame: its children
        for child in widget.winfo_children():
            self._enable(child, on)

    def _show_list(self):
        self._list.delete(0, 'end')
        for n, rule in enumerate(self._form['rules'], 1):
            self._list.insert('end', tm.summary(self._get, rule, n))
        if self._sel is not None:
            self._list.selection_clear(0, 'end')
            self._list.selection_set(self._sel)
            self._list.see(self._sel)

    def _show_ports(self):
        for child in self._ports_frame.winfo_children():
            child.destroy()
        self._port_vars = {}
        if not self._form['ports']:
            text = self._get('dw_tl_loading') if self._loading else self._get('dw_tl_noports')
            ttk.Label(self._ports_frame, text=text, wraplength=300, justify='left').grid(row=0, column=0, sticky='w')
            return
        for n, (pid, label) in enumerate(self._form['ports']):
            var = tk.BooleanVar(self._ports_frame, value=False)
            ttk.Checkbutton(self._ports_frame, text=label, variable=var, command=self._take).grid(
                row=n // PORT_COLS, column=n % PORT_COLS, sticky='w', padx=(0, 10))
            self._port_vars[pid] = var

    def _show_first(self, rule):
        labels = dict(self._form['ports'])
        choices = [labels.get(p, str(p)) for p in rule['ports']]
        self._first.configure(values=choices)
        self._first_var.set(labels.get(rule.get('first'), str(rule.get('first') or '')) if choices else '')
        one_way = rule['direction'] == 'one_way' and bool(choices)
        self._first.state(['!disabled', 'readonly'] if one_way else ['disabled'])
        if one_way:
            self._first_note.grid_remove()
        else:
            self._first_note.grid()

    def _show_state(self):
        if self._loading:
            show_state(self._state, 'wait', self._get('dw_tl_loading'))
            return
        if not self._form['rules']:
            show_state(self._state, 'off', self._get('dw_tl_none'))
            return
        tag, text = tm.state_text(self._get, self._form)
        show_state(self._state, tag, ' · '.join(t for t in (text, tm.locked_text(self._get, self._form)) if t))

    # ------------------------------------------------------------------ window
    def alive(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass                    # closed by the window manager already
