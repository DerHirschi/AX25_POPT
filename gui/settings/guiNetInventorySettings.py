"""
Settings page "Network inventory" (PRIO 63, owner DEV-UserDB; Lücken-Audit R42 B7): before, the network
inventory could never be switched on (no field; cfg/net_inventory_cfg.py defaults to off).

Master switch and the sources (cfg/net_inventory_cfg.SWITCHES). Saving writes the config and lets the core start,
stop or restart the inventory at once (PoPTCore.reload_net_inventory, in the background). Intervals, limits and
retention keep their values (no field here; the night job keeps the retention).
"""
import tkinter as tk
from tkinter import ttk

from cfg.net_inventory_cfg import SWITCHES
from cfg.popt_config import POPT_CFG
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.settings_base import SettingsTab

SOURCES = tuple(key for key in SWITCHES if key != 'enabled')


class NetInventorySettings(SettingsTab):
    def __init__(self, tabctl, root_win=None):
        SettingsTab.__init__(self, tabctl, root_win, padding=(14, 8))
        self._ph = self._handler(root_win)
        cfg = POPT_CFG.get_net_inventory_cfg()
        self._vars = {key: tk.BooleanVar(self, value=bool(cfg[key])) for key in SWITCHES}
        self.columnconfigure(0, weight=1)

        ttk.Checkbutton(self, text=self._get('ni_enabled'), variable=self._vars['enabled'],
                        command=self._update_state).grid(row=0, column=0, sticky='w')
        self._state = ttk.Label(self, anchor='w')
        self._state.grid(row=1, column=0, sticky='w', pady=(2, 6))
        ttk.Label(self, text=self._get('ni_hint'), wraplength=800, justify='left',
                  foreground=state_color(self, 'off')).grid(row=2, column=0, sticky='w', pady=(0, 8))
        src = ttk.LabelFrame(self, text=self._get('ni_sources'), padding=(10, 4))
        src.grid(row=3, column=0, sticky='w')
        self._src_buttons = []
        for row, key in enumerate(SOURCES):
            button = ttk.Checkbutton(src, text=self._get('ni_' + key), variable=self._vars[key])
            button.grid(row=row, column=0, sticky='w', pady=1)
            self._src_buttons.append(button)
        self._update_state()

    @staticmethod
    def _handler(settings_win):
        for name in ('get_popt_handler', 'get_PH'):
            fn = getattr(settings_win, name, None)
            if callable(fn):
                try:
                    return fn()
                except Exception:       # no core (tests, PRP admin): the page only edits the config
                    return None
        return None

    def _running(self) -> bool:
        fn = getattr(self._ph, 'net_inventory_running', None)
        return bool(fn()) if callable(fn) else False

    def _update_state(self):
        on = self._vars['enabled'].get()
        for button in self._src_buttons:
            button.configure(state='normal' if on else 'disabled')
        running = self._running()
        show_state(self._state, 'up' if running else 'off', self._get('ni_state_on' if running else 'ni_state_off'))

    def _form(self) -> dict:
        cfg = POPT_CFG.get_net_inventory_cfg()
        for key, var in self._vars.items():
            cfg[key] = bool(var.get())
        return cfg

    def has_changes(self) -> bool:
        return self._form() != POPT_CFG.get_net_inventory_cfg()

    def save_config(self) -> bool:
        if not self.has_changes():
            return False
        POPT_CFG.set_net_inventory_cfg(self._form())
        reload = getattr(self._ph, 'reload_net_inventory', None)
        if callable(reload):
            self._watch(reload())
        return True

    def _watch(self, thread):
        """ state shown again when the reload thread has ended (USERDB-38: not after a fixed time) """
        try:
            if thread is not None and thread.is_alive():
                self.after(300, self._watch, thread)
            else:
                self._update_state()
        except tk.TclError:             # page closed with the window (OK)
            pass
