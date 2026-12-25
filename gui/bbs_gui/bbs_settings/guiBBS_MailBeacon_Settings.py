"""
BBS settings, tab MAIL beacon (PRIO 9, user decisions F1-F9): per port on/off (off by default) and the
beacon text in the FBB BEACONx.SYS format; receiving: notes for own calls, only from listed stations,
delay of a forward started by a partner beacon. The forward switch per partner is in the FWD tab.
"""
import tkinter as tk
from tkinter import ttk

import bbs.bbs_mail_beacon_const as mb     # constants only (S2, R62)
from cfg.popt_config import POPT_CFG
from gui.guiMain import ui_access
from fnc.str_fnc import get_strTab


def _int(text, default, lo, hi):
    try:
        return max(lo, min(hi, int(str(text).strip())))
    except (TypeError, ValueError):
        return default


class BBSMailBeaconSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win  = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._pms_cfg: dict = self._root_win.get_root_pms_cfg()
        self._port_vars = {}
        cfg = self._pms_cfg
        ###########################################
        top = ttk.Frame(self, borderwidth=10)
        top.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(top, text=self._getTabStr('bbs_mb_hint'), wraplength=700,
                  justify=tk.LEFT).pack(side=tk.TOP, anchor=tk.W)
        glob = ttk.Frame(top)
        glob.pack(side=tk.TOP, anchor=tk.W, pady=4)
        self._calls_var = tk.StringVar(self, value=str(cfg.get('mail_beacon_calls', mb.DEFAULT_MAX_CALLS)))
        self._days_var  = tk.StringVar(self, value=str(cfg.get('mail_beacon_days', mb.DEFAULT_MAX_AGE_DAYS)))
        ttk.Label(glob, text=self._getTabStr('bbs_mb_calls')).pack(side=tk.LEFT)
        ttk.Spinbox(glob, from_=mb.RANGES['mail_beacon_calls'][0], to=mb.RANGES['mail_beacon_calls'][1], width=4,
                    textvariable=self._calls_var).pack(side=tk.LEFT, padx=(2, 12))
        ttk.Label(glob, text=self._getTabStr('bbs_mb_days')).pack(side=tk.LEFT)
        ttk.Spinbox(glob, from_=mb.RANGES['mail_beacon_days'][0], to=mb.RANGES['mail_beacon_days'][1], width=4,
                    textvariable=self._days_var).pack(side=tk.LEFT, padx=2)
        ###########################################
        # Ports
        self._tabctl = ttk.Notebook(self)
        self._tabctl.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10)
        ports = (cfg.get('mail_beacon', {}) or {})
        for port_id in sorted(ui_access.mirror_of(self._root_win).get_port_CFGs().keys()):
            pcfg = ports.get(port_id) or ports.get(str(port_id)) or {}
            self._port_vars[port_id] = self._add_port_tab(port_id, pcfg)
        ###########################################
        # Receiving
        rx = ttk.Frame(self, borderwidth=10)
        rx.pack(side=tk.TOP, fill=tk.X)
        self._rx_var = tk.BooleanVar(self, value=bool(cfg.get('mail_beacon_rx', True)))
        self._known_var = tk.BooleanVar(self, value=bool(cfg.get('mail_beacon_rx_known_only', True)))
        self._rx_calls_var = tk.StringVar(self, value=' '.join(cfg.get('mail_beacon_rx_calls', []) or []))
        delay = list(cfg.get('mail_beacon_fwd_delay', [60, 600]) or [60, 600]) + [60, 600]
        self._dmin_var = tk.StringVar(self, value=str(delay[0]))
        self._dmax_var = tk.StringVar(self, value=str(delay[1]))
        ttk.Checkbutton(rx, variable=self._rx_var, text=self._getTabStr('bbs_mb_rx')).pack(side=tk.TOP, anchor=tk.W)
        known_f = ttk.Frame(rx)
        known_f.pack(side=tk.TOP, anchor=tk.W, fill=tk.X)
        ttk.Checkbutton(known_f, variable=self._known_var,
                        text=self._getTabStr('bbs_mb_rx_known')).pack(side=tk.LEFT)
        ttk.Entry(known_f, textvariable=self._rx_calls_var, width=40).pack(side=tk.LEFT, padx=4)
        delay_f = ttk.Frame(rx)
        delay_f.pack(side=tk.TOP, anchor=tk.W)
        ttk.Label(delay_f, text=self._getTabStr('bbs_mb_delay')).pack(side=tk.LEFT)
        ttk.Entry(delay_f, textvariable=self._dmin_var, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Entry(delay_f, textvariable=self._dmax_var, width=6).pack(side=tk.LEFT, padx=2)

    def _add_port_tab(self, port_id: int, pcfg: dict) -> dict:
        tab = ttk.Frame(self._tabctl, borderwidth=6)
        self._tabctl.add(tab, text=f'Port {port_id}')
        on_var = tk.BooleanVar(self, value=bool(pcfg.get('enabled', False)))
        empty_var = tk.BooleanVar(self, value=bool(pcfg.get('send_if_empty', False)))
        head = ttk.Frame(tab)
        head.pack(side=tk.TOP, fill=tk.X)
        ttk.Checkbutton(head, variable=on_var, text=self._getTabStr('bbs_mb_on')).pack(side=tk.LEFT)
        ttk.Checkbutton(head, variable=empty_var, text=self._getTabStr('bbs_mb_empty')).pack(side=tk.LEFT, padx=10)
        ttk.Label(tab, text=self._getTabStr('bbs_mb_text')).pack(side=tk.TOP, anchor=tk.W, pady=(6, 0))
        text = tk.Text(tab, height=6, width=80, wrap=tk.NONE)
        text.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        text.insert('1.0', pcfg.get('text') or mb.DEFAULT_TEMPLATE)
        ttk.Button(tab, text=self._getTabStr('bbs_mb_default'),
                   command=lambda t=text: (t.delete('1.0', tk.END), t.insert('1.0', mb.DEFAULT_TEMPLATE))
                   ).pack(side=tk.TOP, anchor=tk.W, pady=2)
        return {'enabled': on_var, 'send_if_empty': empty_var, 'text': text}

    def collect(self) -> dict:
        """ The values of the tab (Tk vars -> plain data), written into the root config by save_config """
        ports = dict(self._pms_cfg.get('mail_beacon', {}) or {})
        for port_id, var in self._port_vars.items():
            ports.pop(str(port_id), None)
            ports[port_id] = dict(ports.get(port_id, {}) or {},
                                  enabled=bool(var['enabled'].get()),
                                  send_if_empty=bool(var['send_if_empty'].get()),
                                  text=var['text'].get('1.0', 'end-1c').replace('\r', '')[:mb.TEXT_MAX])
        dmin = _int(self._dmin_var.get(), 60, *mb.RANGES['mail_beacon_fwd_delay'])
        dmax = _int(self._dmax_var.get(), 600, *mb.RANGES['mail_beacon_fwd_delay'])
        return {
            'mail_beacon': ports,
            'mail_beacon_calls': _int(self._calls_var.get(), mb.DEFAULT_MAX_CALLS, *mb.RANGES['mail_beacon_calls']),
            'mail_beacon_days': _int(self._days_var.get(), mb.DEFAULT_MAX_AGE_DAYS, *mb.RANGES['mail_beacon_days']),
            'mail_beacon_rx': bool(self._rx_var.get()),
            'mail_beacon_rx_known_only': bool(self._known_var.get()),
            'mail_beacon_rx_calls': sorted({mb.base_call(c) for c in
                                            self._rx_calls_var.get().replace(',', ' ').split() if c.strip()}),
            'mail_beacon_fwd_delay': sorted([dmin, dmax]),
        }

    def update_win(self):
        pass

    def save_config(self):
        self._pms_cfg.update(self.collect())
        return True
