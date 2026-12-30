"""
BBS settings, tab passive forward (PRIO 57, bbs/bbs_passive_fwd.py): main switch (off by default), the
listed stations (both ends of a session must be listed, empty by default; the forward partners can be
added with one button) and holding private mail (on by default). Only the minimum: the settings window
is reworked with PRIO 68.
"""
import tkinter as tk
from tkinter import ttk

import bbs.bbs_passive_const as pf           # constants, norm_calls (S2, R62)
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain import ui_access
from gui.guiMain.ask_again import AskAgain, after_again


class BBSPassiveFwdSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win  = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._pms_cfg: dict = self._root_win.get_root_pms_cfg()
        cfg = self._pms_cfg
        frame = ttk.Frame(self, borderwidth=10)
        frame.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(frame, text=self._getTabStr('bbs_pf_hint'), wraplength=700,
                  justify=tk.LEFT).pack(side=tk.TOP, anchor=tk.W, pady=(0, 6))
        self._on_var = tk.BooleanVar(self, value=bool(cfg.get(pf.CFG_ON, False)))
        self._calls_var = tk.StringVar(self, value=' '.join(pf.norm_calls(cfg.get(pf.CFG_CALLS, []))))
        self._hold_var = tk.BooleanVar(self, value=bool(cfg.get(pf.CFG_HOLD_P, True)))
        ttk.Checkbutton(frame, variable=self._on_var, text=self._getTabStr('bbs_pf_on')).pack(side=tk.TOP,
                                                                                            anchor=tk.W)
        ttk.Label(frame, text=self._getTabStr('bbs_pf_calls')).pack(side=tk.TOP, anchor=tk.W, pady=(6, 0))
        calls_f = ttk.Frame(frame)
        calls_f.pack(side=tk.TOP, anchor=tk.W, fill=tk.X)
        ttk.Entry(calls_f, textvariable=self._calls_var, width=60).pack(side=tk.LEFT)
        ttk.Button(calls_f, text=self._getTabStr('bbs_pf_suggest'),
                   command=self._add_partners).pack(side=tk.LEFT, padx=6)
        ttk.Checkbutton(frame, variable=self._hold_var, text=self._getTabStr('bbs_pf_hold')).pack(side=tk.TOP,
                                                                                                anchor=tk.W,
                                                                                                pady=(6, 0))
        self._stats_label = ttk.Label(frame, text=self._getTabStr('bbs_pf_stats').format('-', '-'))
        self._stats_label.pack(side=tk.TOP, anchor=tk.W, pady=(10, 0))
        self.load_stats()

    def load_stats(self):
        """ Wartestelle #8 (R68): the counters over query_async - the tab is built without waiting a round for
            them; the old way (wait) only without query_async """
        def done(ok, _error='', value=None):
            self._stats_pending = False
            if ok and isinstance(value, dict):
                self.show_stats(value)
                if getattr(self, '_stats_again', None) is not None:
                    self._stats_again.answered()
                return
            # NETMAP-LEER (R73): no answer is not 0/0 - the line stays '-', asked again later
            if getattr(self, '_stats_again', None) is None:
                self._stats_again = AskAgain()
            after_again(self, self._stats_again, self.load_stats)
        from gui.bbs_gui.bbs_settings.bbs_link import async_ok
        self._stats_pending = True
        if not (async_ok(self._root_win) and ui_access.core_query_async(self._root_win, 'bbs.passive_stats', done)):
            self._stats_pending = False
            self.show_stats(self.passive_stats())

    def busy(self) -> bool:
        """ BBS-271 (PRIO 176): the counters are asked (bbs.passive_stats out) """
        return bool(getattr(self, '_stats_pending', False))

    def show_stats(self, stats: dict):
        taken = sum(v for k, v in stats.items() if k.startswith('rx_'))
        dropped = sum(v for k, v in stats.items() if k.startswith('drop_'))
        try:
            self._stats_label.configure(text=self._getTabStr('bbs_pf_stats').format(taken, dropped))
        except tk.TclError:             # the window closed before the answer came
            pass

    def passive_stats(self) -> dict:
        """ counters of the passive forward over the facade (bbs.passive_stats, R62b); {} without an answer """
        stats = ui_access.core_query(self._root_win, 'bbs.passive_stats')
        return stats if isinstance(stats, dict) else {}

    def partner_calls(self) -> list:
        """ Base calls of the forward partners (suggestion only: the list is kept separately, P2) """
        return pf.norm_calls(list((self._pms_cfg.get('fwd_bbs_cfg', {}) or {}).keys()))

    def _add_partners(self):
        calls = pf.norm_calls(self._calls_var.get())
        self._calls_var.set(' '.join(pf.norm_calls(calls + self.partner_calls())))

    def collect(self) -> dict:
        """ The values of the tab (Tk vars -> plain data), written into the root config by save_config """
        return {
            pf.CFG_ON: bool(self._on_var.get()),
            pf.CFG_CALLS: pf.norm_calls(self._calls_var.get()),
            pf.CFG_HOLD_P: bool(self._hold_var.get()),
        }

    def update_win(self):
        pass

    def save_config(self):
        self._pms_cfg.update(self.collect())
        return True
