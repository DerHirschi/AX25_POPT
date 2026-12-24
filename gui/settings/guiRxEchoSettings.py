"""
Settings tab "RX-Echo" (K7): which radio port sends again what another radio port received.

The rules are runtime state of the port manager (PortManager.rx_echo, not saved in the
config file, as before). New: changes apply on "Save"/"OK" (before: at once on every
click); the list shows one line per direction instead of two checkboxes per pair.
Values and checks in the Tk-free model gui/settings/rx_echo_model.py.
Class name and import path stay (gui/settings/guiSettingsMain.py).
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx
from gui.settings import rx_echo_model as model
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.port_settings.radio_ports import radio_ports
from gui.settings.settings_base import SettingsTab


class RxEchoSettings(SettingsTab):
    def __init__(self, tabctl, root_win=None):
        SettingsTab.__init__(self, tabctl, root_win, padding=(14, 8))
        self._popt_handler = root_win.get_popt_handler() if root_win is not None else None
        port_manager = getattr(self._popt_handler, 'port_manager', None)
        self._rx_echo = getattr(port_manager, 'rx_echo', {}) or {}
        ports = radio_ports(self._popt_handler.get_all_ports()) if self._popt_handler is not None else {}
        self._port_ids = [port_id for port_id in ports if port_id in self._rx_echo]
        self._port_texts = {port_id: self._port_text(port_id) for port_id in self._port_ids}
        self._links = model.links_from_runtime(self._rx_echo)
        self._links = [link for link in self._links if link[0] in self._port_ids and link[1] in self._port_ids]
        self._start_links = list(self._links)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        warn = ttk.Label(self, anchor='w')
        warn.grid(row=0, column=0, sticky='w')
        show_state(warn, 'wait', self._get('echo_warning'))
        ttk.Label(self, text=self._get('cfg_echo_hint'), wraplength=900, justify='left',
                  foreground=state_color(self, 'off')).grid(row=1, column=0, sticky='w', pady=(2, 8))
        if len(self._port_ids) < 2:
            ttk.Label(self, text=self._get('cfg_echo_no_ports')).grid(row=2, column=0, sticky='w')
            self._tree = None
            return
        self._build_editor()
        self._build_list()
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=4, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._fill_list()

    def _port_text(self, port_id) -> str:
        name = POPT_CFG.get_port_CFG_fm_id(port_id).get('parm_PortName', '')
        return 'Port {}: {}'.format(port_id, name) if name else 'Port {}'.format(port_id)

    # ------------------------------------------------------------------ widgets
    def _build_editor(self):
        frame = ttk.LabelFrame(self, text=self._get('cfg_echo_rule'), padding=(10, 4))
        frame.grid(row=2, column=0, sticky='we')
        texts = [self._port_texts[p] for p in self._port_ids]
        width = max(len(t) for t in texts) + 1
        ttk.Label(frame, text=self._get('cfg_echo_src')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        self._src_var = tk.StringVar(self, texts[0])
        ttk.Combobox(frame, textvariable=self._src_var, values=texts, state='readonly', width=width).grid(
            row=0, column=1, sticky='w', padx=(0, 14))
        ttk.Label(frame, text=self._get('cfg_echo_dst')).grid(row=0, column=2, sticky='w', padx=(0, 6))
        self._dst_var = tk.StringVar(self, texts[1])
        ttk.Combobox(frame, textvariable=self._dst_var, values=texts, state='readonly', width=width).grid(
            row=0, column=3, sticky='w', padx=(0, 14))
        ttk.Label(frame, text=self._get('cfg_echo_calls')).grid(row=1, column=0, sticky='w', padx=(0, 6), pady=(6, 0))
        self._calls_var = tk.StringVar(self, '')
        ttk.Entry(frame, textvariable=self._calls_var, width=44).grid(
            row=1, column=1, columnspan=3, sticky='we', pady=(6, 0))
        ttk.Label(frame, text=self._get('cfg_echo_calls_hint'), foreground=state_color(self, 'off')).grid(
            row=2, column=1, columnspan=3, sticky='w')
        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=4, sticky='w', pady=(6, 0))
        ttk.Button(buttons, text=self._get('cfg_echo_set'), command=self.set_from_editor).grid(row=0, column=0)
        ttk.Button(buttons, text=self._get('cfg_echo_remove'), command=self.remove_selected).grid(
            row=0, column=1, padx=(6, 0))

    def _build_list(self):
        frame = ttk.Frame(self)
        frame.grid(row=3, column=0, sticky='nsew', pady=(8, 0))
        frame.rowconfigure(0, weight=1)
        columns = ('src', 'dst', 'calls')
        self._tree = ttk.Treeview(frame, columns=columns, show='headings', height=8, selectmode='browse')
        for col, key, width in (('src', 'cfg_echo_src', 220), ('dst', 'cfg_echo_dst', 220),
                                ('calls', 'cfg_echo_calls', 420)):
            self._tree.heading(col, text=self._get(key))
            self._tree.column(col, width=width, stretch=col == 'calls', anchor='w')
        self._tree.grid(row=0, column=0, sticky='ns')
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self._tree.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=scroll.set)
        self._tree.bind('<<TreeviewSelect>>', lambda _e: self._load_selected())
        self._empty = ttk.Label(frame, text=self._get('cfg_echo_empty'), foreground=state_color(self, 'off'))

    def _fill_list(self):
        self._tree.delete(*self._tree.get_children())
        for src, dst, calls in self._links:
            self._tree.insert('', 'end', iid='{}>{}'.format(src, dst), values=(
                self._port_texts[src], self._port_texts[dst],
                ' '.join(calls) if calls else self._get('cfg_echo_all')))
        if self._links:
            self._empty.grid_forget()
        else:
            self._empty.grid(row=1, column=0, sticky='w', pady=(4, 0))

    # ------------------------------------------------------------------ actions
    def _port_id(self, text: str):
        for port_id, port_text in self._port_texts.items():
            if port_text == text:
                return port_id
        return None

    def _load_selected(self):
        sel = self._tree.selection()
        if not sel:
            return
        src, dst = (int(x) for x in sel[0].split('>'))
        calls = dict(((s, d), c) for s, d, c in self._links).get((src, dst), ())
        self._src_var.set(self._port_texts[src])
        self._dst_var.set(self._port_texts[dst])
        self._calls_var.set(' '.join(calls))

    def set_from_editor(self):
        """ Add the rule or change the calls of an existing direction. """
        src, dst = self._port_id(self._src_var.get()), self._port_id(self._dst_var.get())
        self._links, self.errors = model.set_link(self._links, src, dst, self._calls_var.get(), self._port_ids)
        self.show_errors()
        if not self.errors:
            self._fill_list()
            self._tree.selection_set('{}>{}'.format(src, dst))

    def remove_selected(self):
        sel = self._tree.selection()
        if not sel:
            return
        src, dst = (int(x) for x in sel[0].split('>'))
        self._links = model.remove_link(self._links, src, dst)
        self._fill_list()

    # ------------------------------------------------------------------ settings window
    def has_changes(self) -> bool:
        return self._links != self._start_links

    def save_config(self) -> bool:
        self.errors = []
        self.show_errors()
        if self._tree is None or not self.has_changes():
            return False
        model.apply_links(self._rx_echo, self._links)
        # saved too (question 22); rules with a port that is not running now stay in the config
        with cfg_tx(self) as tx:
            tx.set_rx_echo_links(model.merge_links(POPT_CFG.get_rx_echo_links(), self._links, self._port_ids))
        self._start_links = list(self._links)
        return True
