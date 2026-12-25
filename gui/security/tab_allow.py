"""
Security window, tab Calls, sub tab 'Allow list per port' (R39, core/security/port_allow.py).

Left: the ports (state, answer to others, entries, refused connects) and the entries of the selected
port with add/remove. Right: the settings of the selected port. Changes go through SecurityAdmin in the
window's runner thread (audit 'sec_port_allow', who = GUI). Only lists scroll, the frame does not (B-0400).
"""
import tkinter as tk
from tkinter import ttk

from gui.routing.common import SortableTree, Tooltip
from gui.security.model import tr
from gui.security.widgets import apply_tags
from core.security.port_allow import entry_problem, getNew_port_allow_entry, norm_entry, NO_ALLOW_TYPES
from core.security.incoming import MODE_ALLOW, norm_mode

ON_TAG = 'calls'                    # colour of a port that takes only its list (the text says it too)


class PortAllowPage(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=6)
        self._win = win
        self._cfg = {}                  # cfg['port_allow'] as last read
        self._states = {}               # port_id -> port_allow_state (None: not readable)
        self._gen = 0                   # +1 after each change: an answer asked before it does not fill the form
        self._form_for = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        ttk.Label(self, text=tr('sec_allow_intro'), wraplength=900, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 6))
        left = ttk.Frame(self)
        left.grid(row=1, column=0, sticky='nsew')
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)
        self._tree = SortableTree(left, [
            ('port', tr('sec_col_port'), 45, tk.CENTER), ('name', tr('sec_allow_col_name'), 110),
            ('type', tr('sec_allow_col_type'), 80), ('state', tr('sec_col_state'), 90),
            ('action', tr('sec_allow_col_action'), 90), ('calls', tr('sec_allow_col_calls'), 60, tk.E),
            ('refused', tr('sec_allow_col_refused'), 80, tk.E)], height=6, translate=False)
        apply_tags(self._tree.tree, left)
        self._tree.grid(row=0, column=0, sticky='nsew')
        self._tree.tree.bind('<<TreeviewSelect>>', lambda _e: self._fill_form())
        self._no_ports = ttk.Label(left, text=tr('sec_allow_no_ports'))
        self._entries_box = ttk.LabelFrame(left, text=tr('sec_allow_entries').format('-'), padding=6)
        self._entries_box.grid(row=2, column=0, sticky='nsew', pady=(8, 0))
        self._entries_box.columnconfigure(0, weight=1)
        self._entries_box.rowconfigure(0, weight=1)
        self._list = tk.Listbox(self._entries_box, height=6, font='TkFixedFont', exportselection=False)
        self._list.grid(row=0, column=0, columnspan=4, sticky='nsew')
        bar = ttk.Scrollbar(self._entries_box, orient=tk.VERTICAL, command=self._list.yview)
        bar.grid(row=0, column=4, sticky='ns')
        self._list.configure(yscrollcommand=bar.set)
        self._new = tk.StringVar(self)
        entry = ttk.Entry(self._entries_box, textvariable=self._new, font='TkFixedFont', width=14)
        entry.grid(row=1, column=0, sticky='w', pady=(6, 0))
        entry.bind('<Return>', lambda _e: self._add())
        Tooltip(entry, tr('sec_allow_hint_entry'))
        ttk.Button(self._entries_box, text=tr('sec_allow_btn_add'), command=self._add).grid(
            row=1, column=1, sticky='w', padx=(6, 0), pady=(6, 0))
        ttk.Button(self._entries_box, text=tr('sec_allow_btn_remove'), command=self._remove).grid(
            row=1, column=3, sticky='e', pady=(6, 0))
        ttk.Label(self._entries_box, text=tr('sec_allow_hint_entry'), justify=tk.LEFT, wraplength=520).grid(
            row=2, column=0, columnspan=4, sticky='w', pady=(4, 0))
        # settings of the selected port
        right = ttk.Frame(self, padding=(10, 0, 0, 0))
        right.grid(row=1, column=1, sticky='nsew')
        self._set_box = ttk.LabelFrame(right, text=tr('sec_allow_settings').format('-'), padding=6)
        self._set_box.pack(fill=tk.X)
        self._on = tk.BooleanVar(self)
        self._action = tk.StringVar(self, value='reject')
        self._digi = tk.BooleanVar(self, value=True)
        self._netrom = tk.BooleanVar(self)
        self._stations = tk.StringVar(self)
        self._on_btn = ttk.Checkbutton(self._set_box, text=tr('sec_allow_on'), variable=self._on)
        self._on_btn.pack(anchor='w')
        ttk.Radiobutton(self._set_box, text=tr('sec_allow_reject'), variable=self._action, value='reject').pack(
            anchor='w', padx=(18, 0))
        ttk.Radiobutton(self._set_box, text=tr('sec_allow_ignore'), variable=self._action, value='ignore').pack(
            anchor='w', padx=(18, 0))
        ttk.Checkbutton(self._set_box, text=tr('sec_allow_digi'), variable=self._digi).pack(anchor='w', pady=(4, 0))
        ttk.Checkbutton(self._set_box, text=tr('sec_allow_netrom'), variable=self._netrom).pack(anchor='w')
        ttk.Label(self._set_box, text=tr('sec_allow_stations'), wraplength=300, justify=tk.LEFT).pack(
            anchor='w', pady=(6, 0))
        ttk.Entry(self._set_box, textvariable=self._stations, font='TkFixedFont').pack(fill=tk.X)
        self._save_btn = ttk.Button(self._set_box, text=tr('sec_allow_btn_save'), command=self._save)
        self._save_btn.pack(anchor='e', pady=(8, 0))
        self._note = ttk.Label(right, text='', wraplength=300, justify=tk.LEFT)
        self._note.pack(anchor='w', pady=(8, 0))
        ttk.Label(right, text=tr('sec_allow_forge'), wraplength=300, justify=tk.LEFT).pack(anchor='w', pady=(8, 0))

    # ------------------------------------------------------------------ data
    def update_snapshot(self, _snap=None):
        """ R63: ports, allow lists and their states come from the core (query security.port_allow) """
        gen = self._gen
        self._win.query_then('security.port_allow', once=True,
                             on_done=lambda result, error: self._got(result, error, gen))

    def _got(self, result, error, gen=None):
        if error is not None or not isinstance(result, dict):
            return
        fresh = gen is None or gen == self._gen
        ports, self._cfg, self._states = [], {}, {}
        for row in result.get('ports') or []:
            pid = int(row.get('port_id'))
            ports.append((pid, str(row.get('name') or ''), str(row.get('typ') or '')))
            if row.get('entry') is not None:
                self._cfg[str(pid)] = row['entry']
            self._states[pid] = row.get('state') if result.get('active') else None
        rows = []
        for pid, name, typ in ports:
            ent = dict(getNew_port_allow_entry(), **(self._cfg.get(str(pid)) or {}))
            st = self._states.get(pid)
            on = bool((st or {}).get('on'))
            if st is None:
                state = '? ' + tr('sec_allow_state_unknown')    # never 'open' when the core did not say so
            else:
                state = ('● ' + tr('sec_allow_state_on')) if on else ('○ ' + tr('sec_allow_state_off'))
                glb = norm_mode(st.get('global'))
                if glb != MODE_ALLOW:
                    # R43: the global mode comes first - a port that takes nobody is never shown as 'open'
                    state = '■ ' + tr('sec_allow_state_global_' + glb)
            action = tr('sec_allow_reject_short') if ent['action'] == 'reject' else tr('sec_allow_ignore_short')
            rows.append((str(pid), (pid, name, typ, state, action, len(ent['calls']), (st or {}).get('refused', 0)),
                         (ON_TAG,) if on else ()))
        self._tree.set_rows(rows)
        if ports:
            self._no_ports.grid_forget()
        else:
            self._no_ports.grid(row=1, column=0, sticky='w', pady=4)
        self._typ = {pid: typ for pid, _n, typ in ports}
        self._fill_entries()
        if fresh and self._form_for != self._tree.selected():
            self._fill_form()

    def _port(self):
        iid = self._tree.selected()
        return int(iid) if iid else None

    def _entry(self, port_id) -> dict:
        return dict(self._cfg.get(str(port_id)) or getNew_port_allow_entry())

    def _fill_entries(self):
        port_id = self._port()
        calls = self._entry(port_id)['calls'] if port_id is not None else []
        if list(self._list.get(0, tk.END)) != calls:
            self._list.delete(0, tk.END)
            for call in calls:
                self._list.insert(tk.END, call)
        self._entries_box.configure(text=tr('sec_allow_entries').format('-' if port_id is None else port_id))

    def _fill_form(self):
        port_id = self._port()
        self._form_for = self._tree.selected()
        self._fill_entries()
        self._set_box.configure(text=tr('sec_allow_settings').format('-' if port_id is None else port_id))
        if port_id is None:
            self._note.configure(text=tr('sec_allow_select_port'))
            return
        ent = self._entry(port_id)
        self._on.set(ent['on'])
        self._action.set(ent['action'])
        self._digi.set(ent['digi'])
        self._netrom.set(ent['netrom'])
        self._stations.set(', '.join(ent['stations']))
        telnet = str(getattr(self, '_typ', {}).get(port_id, '')).upper() in NO_ALLOW_TYPES
        self._on_btn.configure(state=tk.DISABLED if telnet and not ent['on'] else tk.NORMAL)
        if telnet:
            self._note.configure(text=tr('sec_allow_telnet'))
        elif ent['on'] and not ent['calls']:
            self._note.configure(text=tr('sec_allow_empty_warn'))
        else:
            self._note.configure(text='')

    # ------------------------------------------------------------------ actions
    def _done(self, port_id):
        def done(result, error):
            if error is not None:
                return
            errors = list((result or {}).get('errors') or [])
            if errors:
                self._win.set_status(tr('sec_allow_err').format(
                    '; '.join(f'{p}: {m}' for p, m in errors[:2])), 'login')
            else:
                self._win.set_status(tr('sec_allow_done').format(port_id), 'ok')
                self._form_for = None           # read the stored values into the form again
                self._gen += 1                  # R63: from an answer asked after this change
                self.update_snapshot()
        return done

    def _save(self):
        port_id = self._port()
        if port_id is None:
            self._win.set_status(tr('sec_allow_select_port'), 'knock')
            return
        stations = [s.strip() for s in self._stations.get().replace(';', ',').split(',') if s.strip()]
        bad = [s for s in stations if entry_problem(s)]
        if bad:
            self._win.set_status(tr('sec_allow_err').format(f'{bad[0]}: {entry_problem(bad[0])}'), 'login')
            return
        if self._on.get() and not self._entry(port_id)['calls']:
            self._note.configure(text=tr('sec_allow_empty_warn'))
        self._win.do('security.port_allow_set', port_id=int(port_id),
                     fields={'on': bool(self._on.get()), 'action': self._action.get(), 'digi': bool(self._digi.get()),
                             'netrom': bool(self._netrom.get()), 'stations': stations},
                     on_done=self._done(port_id))

    def _add(self):
        port_id = self._port()
        if port_id is None:
            self._win.set_status(tr('sec_allow_select_port'), 'knock')
            return
        text = self._new.get().strip()
        problem = entry_problem(text)
        if problem:
            self._win.set_status(tr('sec_allow_err').format(f'{text or "-"}: {problem}'), 'login')
            return
        self._new.set('')
        self._win.do('security.port_allow_add', port_id=int(port_id), entry=norm_entry(text),
                     on_done=self._done(port_id))

    def _remove(self):
        port_id = self._port()
        sel = self._list.curselection()
        if port_id is None or not sel:
            self._win.set_status(tr('sec_allow_select_port'), 'knock')
            return
        call = self._list.get(sel[0])

        def done(result, error):
            if error is None:
                self._win.set_status(tr('sec_allow_done').format(port_id), 'ok')
        self._win.do('security.port_allow_remove', port_id=int(port_id), entry=call, on_done=done)
