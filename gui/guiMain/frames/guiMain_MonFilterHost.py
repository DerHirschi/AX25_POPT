"""Placement of the monitor quick filter bar, variant B: floating over the text (GUI-78/79).

The bar itself (MonFilterBar) holds the filter logic and knows nothing about where it is shown. This host:

* closed (default): only a small symbol top right in the text (place, no row of its own). Grey without a filter,
  coloured while a filter is active; the tooltip names the filter. Click or Ctrl+Shift+F opens.
* open: a framed field with the bar and a close button, placed over the first text line. New lines come in at the
  bottom, so nothing important is covered. Close with the button, Esc or Ctrl+Shift+F.

The text widget is never resized. Variant A (pane with sash) would be a second host with the same interface:
open(), close(), toggle(), is_open, update_view(), save(gui_cfg). See gui/guiMain/mon_filter_host_model.py.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain.frames.guiMain_MonFilterBar import MonFilterBar
from gui.guiMain.mon_filter_host_model import FbarState, OPENER_TEXT, opener_state, MODE_FLOAT
from gui.guiMain.mon_filter_model import describe
from gui.routing.common import Tooltip
from gui.settings.port_settings.common import show_state


class FloatFilterHost:
    mode = MODE_FLOAT

    def __init__(self, parent, text_widget, gui_root, gui_cfg=None):
        self._text = text_widget
        self._gui_root = gui_root
        self._getTabStr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._state = FbarState.from_cfg(gui_cfg if gui_cfg is not None else POPT_CFG.load_guiPARM_main())

        self.field = ttk.Frame(parent, relief='raised', borderwidth=1, padding=(2, 2))
        close_btn = ttk.Button(self.field, text='\u2715', width=2, command=self.close)
        close_btn.pack(side='right', padx=(2, 0))      # packed first: stays visible in a narrow column
        self.bar = MonFilterBar(self.field, gui_root)
        self.bar.pack(side='left', fill='x', expand=True)
        Tooltip(close_btn, self._getTabStr('monf_fbar_close'))
        self.field.bind('<Escape>', lambda _e: self.close(), add='+')
        for child in self.bar.winfo_children():
            child.bind('<Escape>', lambda _e: self.close(), add='+')

        self.opener = ttk.Label(parent, text=OPENER_TEXT, cursor='hand2', padding=(3, 0))
        self.opener.bind('<ButtonRelease-1>', lambda _e: self.open())     # ButtonPress belongs to the tooltip
        self._opener_tip = Tooltip(self.opener, '')
        self._apply()
        self.update_view()

    # ------------------------------------------------------------------ state
    @property
    def is_open(self) -> bool:
        return self._state.is_open

    def open(self):
        self._state.is_open = True
        self._apply()

    def close(self):
        self._state.is_open = False
        self._apply()
        try:
            self._text.focus_set()
        except tk.TclError:
            pass

    def toggle(self, _event=None):
        self.close() if self.is_open else self.open()
        return 'break'

    def save(self, gui_cfg: dict):
        self._state.save(gui_cfg)

    # ------------------------------------------------------------------ view
    def _apply(self):
        """ place() over the text widget: the text keeps its size in both states. """
        try:
            if self._state.is_open:
                self.opener.place_forget()
                self.field.place(in_=self._text, x=0, y=0, relwidth=1.0)
                self.field.lift()
            else:
                self.field.place_forget()
                self.opener.place(in_=self._text, relx=1.0, x=-2, y=2, anchor='ne')
                self.opener.lift()
        except tk.TclError:
            pass

    def update_view(self):
        """ Filter changed (bar, dialog, side bar): bar fields, symbol colour and tooltip. """
        self.bar.update_view()
        flt = getattr(self._gui_root, 'mon_filter', None)
        active = bool(getattr(flt, 'active', False))
        text = describe(flt, self._getTabStr) if flt is not None else ''
        show_state(self.opener, opener_state(active), OPENER_TEXT)
        self.opener.configure(text=OPENER_TEXT)         # state_text adds a symbol; the opener shows only its own
        self._opener_tip.set_text(f"{self._getTabStr('monf_fbar_open')}\n{text}".strip())
