"""
    PoPT - APRS settings, tab "Messages" (gap audit R42 U6): the keys that could only be set by import.

    - path of own messages and acks on radio ('aprs_msg_path'), per port ('aprs_msg_port_paths', {port: path};
      a port without an entry uses 'aprs_msg_path', an entry '' sends direct)
    - reply-acks ('aprs_msg_reply_ack')
    - bulletin alarm ('aprs_bln_alarm', '_realarm_min', '_alarm_is') and groups ('aprs_bln_groups')

    All of them are read at every message / received line (ax25aprs/aprs_msg_store): no APRSmain.reinit(),
    which would also restart the beacon timer. Factory values stay as they are: a key is only written when the
    value differs from what is used now. Invalid input: warning, the old value stays.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from ax25aprs.aprs_msg_store import (BLN_ALARM_DEFAULT, BLN_ALARM_IS_DEFAULT, BLN_GROUP_MAX,
                                     BLN_REALARM_MIN_DEFAULT, MSG_PATH_DEFAULT, MSG_PATH_MAX_HOPS,
                                     bln_alarm_params, bln_groups_from_text, msg_path_check,
                                     reply_ack_on)
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.aprs import aprs_ui
from cfg.schema.aprs import GROUPS_MAX, REALARM_MAX_MIN
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.port_settings.radio_ports import radio_cfg_ids


def _port_name(port_id, port_cfgs) -> str:
    cfg = dict(port_cfgs or {}).get(port_id) or {}
    name = cfg.get('parm_PortName', '') if isinstance(cfg, dict) else ''
    return f'{port_id} {name}'.strip()


class APRSmsgSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._lang = POPT_CFG.get_guiCFG_language()
        aprs_cfg = self._root_win.get_aprs_cfg()

        # --- own messages and acks ---
        self.path_var = tk.StringVar(self, value=str(aprs_cfg.get('aprs_msg_path', MSG_PATH_DEFAULT) or ''))
        self.reply_ack_var = tk.BooleanVar(self, value=reply_ack_on(aprs_cfg))
        port_cfgs = aprs_ui.cfg(self).get_port_CFGs()
        self._ports = [str(p) for p in radio_cfg_ids(port_cfgs)]
        self._port_names = {str(p): _port_name(p, port_cfgs) for p in radio_cfg_ids(port_cfgs)}
        # str(port) -> path; entries of ports that are gone stay untouched (saved as they were)
        self.port_paths = {str(k): str(v or '') for k, v in dict(aprs_cfg.get('aprs_msg_port_paths', {}) or {}).items()}

        send = ttk.LabelFrame(self, text=self._s('aprs_ms_send'))
        send.pack(fill='x', padx=10, pady=(10, 5))
        label = ttk.Label(send, text=self._s('aprs_ms_path'))
        label.grid(row=0, column=0, sticky='w', padx=5, pady=4)
        entry = ttk.Entry(send, textvariable=self.path_var, width=32)
        entry.grid(row=0, column=1, columnspan=3, sticky='w', padx=5, pady=4)
        tip = self._s('aprs_ms_path_tip').format(MSG_PATH_MAX_HOPS, MSG_PATH_DEFAULT)
        for widget in (label, entry):
            Tooltip(widget, text=tip)
        check = ttk.Checkbutton(send, text=self._s('aprs_ms_reply_ack'), variable=self.reply_ack_var)
        check.grid(row=1, column=0, columnspan=4, sticky='w', padx=5, pady=4)
        Tooltip(check, text=self._s('aprs_ms_reply_ack_tip'))

        ttk.Label(send, text=self._s('aprs_ms_ports')).grid(row=2, column=0, columnspan=4, sticky='w',
                                                              padx=5, pady=(8, 2))
        self.tree = ttk.Treeview(send, columns=('port', 'path'), show='headings', height=5, selectmode='browse')
        self.tree.heading('port', text=self._s('aprs_ms_col_port'))
        self.tree.heading('path', text=self._s('aprs_ms_col_path'))
        self.tree.column('port', width=180, stretch=False)
        self.tree.column('path', width=300)
        self.tree.grid(row=3, column=0, columnspan=3, sticky='we', padx=5, pady=2)
        bar = ttk.Scrollbar(send, orient='vertical', command=self.tree.yview)
        bar.grid(row=3, column=3, sticky='nsw', pady=2)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind('<<TreeviewSelect>>', self._on_select)

        self.own_var = tk.BooleanVar(self, value=False)
        self.port_path_var = tk.StringVar(self, value='')
        edit = ttk.Frame(send)
        edit.grid(row=4, column=0, columnspan=4, sticky='w', padx=5, pady=(2, 6))
        self._own_cb = ttk.Checkbutton(edit, text=self._s('aprs_ms_own'), variable=self.own_var)
        self._own_cb.grid(row=0, column=0, columnspan=2, sticky='w')
        self._port_entry = ttk.Entry(edit, textvariable=self.port_path_var, width=32)
        self._port_entry.grid(row=1, column=0, sticky='w', padx=(20, 5), pady=(2, 0))
        Tooltip(self._port_entry, text=tip)
        self._apply_btn = ttk.Button(edit, text=self._s('aprs_ms_apply'), command=self.apply_port)
        self._apply_btn.grid(row=1, column=1, sticky='w', pady=(2, 0))
        self._fill_tree()

        # --- bulletins ---
        on, realarm_s, on_is = bln_alarm_params(aprs_cfg)
        groups = aprs_cfg.get('aprs_bln_groups', []) or []
        self.bln_alarm_var = tk.BooleanVar(self, value=on)
        self.realarm_var = tk.StringVar(self, value=str(realarm_s // 60))
        self.bln_is_var = tk.BooleanVar(self, value=on_is)
        self.groups_var = tk.StringVar(self, value=', '.join(str(g) for g in groups)
                                       if isinstance(groups, (list, tuple)) else str(groups))
        bln = ttk.LabelFrame(self, text=self._s('aprs_ms_bln'))
        bln.pack(fill='x', padx=10, pady=(5, 10))
        ttk.Checkbutton(bln, text=self._s('aprs_ms_bln_alarm'), variable=self.bln_alarm_var).grid(
            row=0, column=0, columnspan=3, sticky='w', padx=5, pady=4)
        ttk.Label(bln, text=self._s('aprs_ms_bln_realarm')).grid(row=1, column=0, sticky='w', padx=5, pady=4)
        ttk.Spinbox(bln, from_=0, to=REALARM_MAX_MIN, increment=5, width=6, textvariable=self.realarm_var).grid(
            row=1, column=1, sticky='w', padx=5, pady=4)
        ttk.Label(bln, text=f'0 - {REALARM_MAX_MIN}').grid(row=1, column=2, sticky='w', padx=5)
        ttk.Checkbutton(bln, text=self._s('aprs_ms_bln_alarm_is'), variable=self.bln_is_var).grid(
            row=2, column=0, columnspan=3, sticky='w', padx=5, pady=4)
        label = ttk.Label(bln, text=self._s('aprs_ms_bln_groups'))
        label.grid(row=3, column=0, columnspan=3, sticky='w', padx=5, pady=(4, 0))
        entry = ttk.Entry(bln, textvariable=self.groups_var, width=32)
        entry.grid(row=4, column=0, columnspan=3, sticky='w', padx=(20, 5), pady=(2, 6))
        tip = self._s('aprs_ms_bln_groups_tip').format(BLN_GROUP_MAX)
        for widget in (label, entry):
            Tooltip(widget, text=tip)

    def _s(self, key: str) -> str:
        return get_strTab(key, self._lang)

    # ------------------------------------------------------------------
    # path per port
    def _shown_path(self, port: str) -> str:
        if port not in self.port_paths:
            return self._s('aprs_ms_general')
        return self.port_paths[port] or self._s('aprs_ms_direct')

    def _fill_tree(self):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for port in self._ports:
            self.tree.insert('', 'end', iid=port, values=(self._port_names.get(port, port), self._shown_path(port)))
        if selected and self.tree.exists(selected[0]):
            self.tree.selection_set(selected[0])

    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        port = sel[0]
        self.own_var.set(port in self.port_paths)
        self.port_path_var.set(self.port_paths.get(port, ''))

    def apply_port(self) -> bool:
        """ takes the edit row into the table of the selected port; invalid path: warning, nothing changes """
        sel = self.tree.selection()
        if not sel:
            return False
        port = sel[0]
        if not self.own_var.get():
            self.port_paths.pop(port, None)
        else:
            hops, bad = msg_path_check(self.port_path_var.get())
            if bad:
                self._warn('aprs_ms_err_path', ', '.join(bad))
                return False
            self.port_paths[port] = ','.join(hops)
            self.port_path_var.set(self.port_paths[port])
        self._fill_tree()
        return True

    def _apply_pending(self):
        """ an edit row that was not taken with 'Apply' is taken on saving (else it would be lost silently) """
        sel = self.tree.selection()
        if not sel:
            return
        port = sel[0]
        own = bool(self.own_var.get())
        if own != (port in self.port_paths) or (own and self.port_path_var.get() != self.port_paths.get(port)):
            self.apply_port()

    # ------------------------------------------------------------------
    def _warn(self, key: str, value):
        logger.warning(f"APRS settings messages: {key}: {value!r}")
        messagebox.showwarning(get_strTab('aprs_set_err_title', self._lang), self._s(key).format(value), parent=self)

    def save_config(self) -> bool:
        """ always False: no reinit (see above); the main window writes the config when it changed """
        aprs_cfg = self._root_win.get_aprs_cfg()
        self._apply_pending()
        new = {}
        hops, bad = msg_path_check(self.path_var.get())
        if bad:
            self._warn('aprs_ms_err_path', ', '.join(bad))
        else:
            new['aprs_msg_path'] = ','.join(hops)
            self.path_var.set(new['aprs_msg_path'])
        new['aprs_msg_reply_ack'] = bool(self.reply_ack_var.get())
        new['aprs_msg_port_paths'] = dict(self.port_paths)

        new['aprs_bln_alarm'] = bool(self.bln_alarm_var.get())
        new['aprs_bln_alarm_is'] = bool(self.bln_is_var.get())
        text = self.realarm_var.get().strip()
        if text.isdigit() and 0 <= int(text) <= REALARM_MAX_MIN:
            new['aprs_bln_realarm_min'] = int(text)
        else:
            self._warn('aprs_ms_err_number', text)
            self.realarm_var.set(str(bln_alarm_params(aprs_cfg)[1] // 60))
        names, bad = bln_groups_from_text(self.groups_var.get(), GROUPS_MAX)
        if bad:
            self._warn('aprs_ms_err_groups', ', '.join(bad))
        new['aprs_bln_groups'] = names
        self.groups_var.set(', '.join(names))

        # write only what differs from the value used now: an old config keeps its missing keys (factory values)
        used = {
            'aprs_msg_path': aprs_cfg.get('aprs_msg_path', MSG_PATH_DEFAULT),
            'aprs_msg_reply_ack': reply_ack_on(aprs_cfg),
            'aprs_msg_port_paths': {str(k): v for k, v in dict(aprs_cfg.get('aprs_msg_port_paths', {}) or {}).items()},
            'aprs_bln_alarm': aprs_cfg.get('aprs_bln_alarm', BLN_ALARM_DEFAULT),
            'aprs_bln_alarm_is': aprs_cfg.get('aprs_bln_alarm_is', BLN_ALARM_IS_DEFAULT),
            'aprs_bln_realarm_min': aprs_cfg.get('aprs_bln_realarm_min', BLN_REALARM_MIN_DEFAULT),
            'aprs_bln_groups': list(aprs_cfg.get('aprs_bln_groups', []) or []),
        }
        if not used['aprs_msg_port_paths'] and not new['aprs_msg_port_paths']:
            new.pop('aprs_msg_port_paths')
        for key, value in new.items():
            if used.get(key) != value:
                aprs_cfg[key] = value
        return False

