"""Quick filter bar above the text monitor (GUI-71, plan GUI-Ausbau §1).

One row: filter on/off, calls (show, or hide with a leading '-'), frame type preset, the full dialog and a short
line of what is filtered. It edits the same filter as the dialog (gui/guiMain/mon_filter_model.py, stored as
``gui_cfg_mon_filter``) through ``gui_root.set_mon_filter()``; the rules for the bar's input are Tk-free in the
model (``quick_config``, ``quick_calls_text``, ``quick_preset``).
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain.mon_filter_model import (QUICK_ORDER, QUICK_CUSTOM, describe, quick_config, quick_calls_text,
                                          quick_preset)
from gui.routing.common import Tooltip

INFO_MAX = 60       # characters of the info line; the tooltip has the full text


class MonFilterBar(ttk.Frame):
    def __init__(self, parent, gui_root):
        super().__init__(parent)
        self._gui_root = gui_root
        self._getTabStr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._on_var = tk.BooleanVar(self, value=False)
        self._calls_var = tk.StringVar(self, value='')
        self._preset_var = tk.StringVar(self, value='')
        self._info_var = tk.StringVar(self, value='')
        self._labels = {name: self._getTabStr('monf_q_' + name) for name in QUICK_ORDER + (QUICK_CUSTOM,)}
        self._shown_calls = ''

        ttk.Checkbutton(self, text=self._getTabStr('monf_q_filter'), variable=self._on_var,
                        command=self._on_toggle).pack(side='left', padx=(2, 6))
        # kept narrow: the monitor column is often only ~400 px wide (the info line is cut first).
        # The dialog button is packed first (right): it stays visible however narrow the column is.
        dlg_btn = ttk.Button(self, text='\u2026', width=2, command=self._open_dialog)
        dlg_btn.pack(side='right')
        Tooltip(dlg_btn, self._getTabStr('monf_title'))
        ttk.Label(self, text=self._getTabStr('monf_q_call')).pack(side='left')
        self._calls_ent = ttk.Entry(self, textvariable=self._calls_var, width=12)
        self._calls_ent.pack(side='left', padx=(2, 6))
        self._calls_ent.bind('<Return>', self._on_calls)
        self._calls_ent.bind('<KP_Enter>', self._on_calls)
        self._calls_ent.bind('<FocusOut>', self._on_calls)
        self._calls_ent.bind('<Escape>', lambda e: self._calls_var.set(self._shown_calls))
        Tooltip(self._calls_ent, self._getTabStr('monf_q_calls_tip'))
        self._preset_box = ttk.Combobox(self, textvariable=self._preset_var, state='readonly', width=11,
                                        values=[self._labels[n] for n in QUICK_ORDER])
        self._preset_box.pack(side='left', padx=(0, 6))
        self._preset_box.bind('<<ComboboxSelected>>', self._on_preset)
        info = ttk.Label(self, textvariable=self._info_var, anchor='w')
        info.pack(side='left', fill='x', expand=True, padx=6)
        info.bind('<ButtonRelease-1>', lambda e: self._open_dialog())     # ButtonPress belongs to the tooltip
        self._info_tip = Tooltip(info, '')
        self.update_view()

    # ---- state -> widgets
    def update_view(self):
        flt = getattr(self._gui_root, 'mon_filter', None)
        if flt is None:
            return
        cfg = flt.to_config()
        self._on_var.set(bool(cfg['enabled']))
        self._shown_calls = quick_calls_text(cfg)
        if self.focus_get() is not self._calls_ent:       # never overwrite what the user is typing
            self._calls_var.set(self._shown_calls)
        self._preset_var.set(self._labels[quick_preset(cfg)])
        text = describe(flt, self._getTabStr)
        self._info_var.set(text if len(text) <= INFO_MAX else text[:INFO_MAX - 1] + '…')
        self._info_tip.set_text(text)

    # ---- widgets -> filter
    def _apply(self, cfg: dict):
        self._gui_root.set_mon_filter(cfg)      # redraws table, side bar and this bar

    def _current(self) -> dict:
        return self._gui_root.mon_filter.to_config()

    def _on_toggle(self):
        cfg = self._current()
        cfg['enabled'] = bool(self._on_var.get())
        self._apply(cfg)

    def _on_calls(self, event=None):
        text = self._calls_var.get()
        if text.strip() == self._shown_calls:
            return
        self._apply(quick_config(self._current(), calls_text=text))
        self._calls_var.set(self._shown_calls)     # normalized text (upper case, valid patterns only)

    def _on_preset(self, event=None):
        label = self._preset_var.get()
        for name in QUICK_ORDER:
            if self._labels[name] == label:
                self._apply(quick_config(self._current(), preset=name))
                return

    def _open_dialog(self):
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if manager is not None:
            manager.open_window('mon_filter')
