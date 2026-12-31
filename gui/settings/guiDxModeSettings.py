"""
Settings page "DX mode" (R43, KOORDINATION>GUI-121; config gap L1 of PRIO 53). Logic: gui/settings/dx_mode_model.py.

Two inner tabs so the page never scrolls: 'General' (tail, maximum time, NODES factor, what pauses, text variant)
and 'Port values' (PACLEN/MAXFRAME/EAX MAXFRAME while the mode is on; one radio port at a time from a choice, so
20 ports fit as well as 2). The ports and the automatic start stay in the DX mode window. Saved through the core
(DxMode.set_cfg, by='GUI', logged and normalized there); without a core straight into POPT_CFG. Local only.
"""
import tkinter as tk
from tkinter import ttk

from cfg.dx_mode_cfg import LIMITS, PORT_PARAM_LIMITS
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings.cfg_write import cfg_tx
from gui.settings import dx_mode_model as dm
from gui.settings.settings_base import SettingsTab

WRAP = 560


class DxModeSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg0 = self.cfg_view().get_dx_mode_cfg()
        self._form = dm.form_from_cfg(self._cfg0)
        self._vars = {}
        self._port_vars = {key: tk.StringVar(self) for key in dm.PORT_KEYS}
        self._ports = self._radio_ports()            # [(port_id, text)]
        self._port_shown = None
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=10, pady=(10, 4))
        nb.add(self._build_general(nb), text=f" {self._get('dxs_tab_general')} ")
        nb.add(self._build_ports(nb), text=f" {self._get('dxs_tab_ports')} ")
        foot = ttk.Frame(self)
        foot.pack(fill='x', padx=10, pady=(0, 6))
        ttk.Label(foot, text=self._get('dxs_hint'), wraplength=WRAP, justify='left').pack(anchor='w')
        error_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        error_label.pack(anchor='w', fill='x')
        self.set_error_label(error_label)

    # ------------------------------------------------------------------ build
    def _build_general(self, parent):
        page = ttk.Frame(parent, padding=(10, 8))
        row = 0
        for key in dm.NUMBERS:
            low, high = LIMITS[key]
            ttk.Label(page, text=self._get(f'dxs_{key}') + ':').grid(row=row, column=0, sticky='w', pady=2)
            var = tk.StringVar(self, value=self._form[key])
            cell = ttk.Frame(page)
            cell.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
            ttk.Spinbox(cell, textvariable=var, from_=low, to=high, width=6).pack(side='left')
            ttk.Label(cell, text=f'({low}–{high})').pack(side='left', padx=(4, 0))
            self._vars[key] = var
            row += 1
        for key in dm.SWITCHES:
            var = tk.BooleanVar(self, value=self._form[key])
            ttk.Checkbutton(page, text=self._get(f'dxs_{key}'), variable=var).grid(
                row=row, column=0, columnspan=2, sticky='w', pady=2)
            self._vars[key] = var
            row += 1
        ttk.Label(page, text=self._get('dxs_text_variant') + ':').grid(row=row, column=0, sticky='w', pady=(6, 2))
        none_text = self._get('dxs_variant_none')
        names = dm.variant_names({call: self.cfg_view().get_station_text_cfg(call)
                                  for call in self.cfg_view().get_stat_CFG_keys()})
        current = self._form['text_variant']
        if current and current not in names:
            names.append(current)                   # kept: a station may get it later (like the core)
        self._variant_none = none_text
        var = tk.StringVar(self, value=current or none_text)
        ttk.Combobox(page, textvariable=var, values=[none_text] + names, width=18).grid(
            row=row, column=1, sticky='w', padx=(6, 0), pady=(6, 2))
        self._vars['text_variant'] = var
        return page

    def _build_ports(self, parent):
        page = ttk.Frame(parent, padding=(10, 8))
        if not self._ports:
            ttk.Label(page, text=self._get('dxs_no_radio')).grid(row=0, column=0, sticky='w')
            return page
        ttk.Label(page, text=self._get('dxs_port') + ':').grid(row=0, column=0, sticky='w', pady=2)
        self._port_pick = ttk.Combobox(page, values=[text for _p, text in self._ports], state='readonly', width=30)
        self._port_pick.grid(row=0, column=1, columnspan=2, sticky='w', padx=(6, 0), pady=2)
        self._port_pick.bind('<<ComboboxSelected>>', lambda _e=None: self._show_port(self._port_pick.current()))
        for row, key in enumerate(dm.PORT_KEYS, start=1):
            low, high = PORT_PARAM_LIMITS[key]
            ttk.Label(page, text=key.upper().replace('_', ' ') + ':').grid(row=row, column=0, sticky='w', pady=2)
            ttk.Spinbox(page, textvariable=self._port_vars[key], from_=low, to=high, width=6).grid(
                row=row, column=1, sticky='w', padx=(6, 0), pady=2)
            ttk.Label(page, text=f'({low}–{high})').grid(row=row, column=2, sticky='w', padx=(4, 0))
        ttk.Label(page, text=self._get('dxs_port_hint'), wraplength=WRAP, justify='left').grid(
            row=4, column=0, columnspan=3, sticky='w', pady=(8, 0))
        self._own_label = ttk.Label(page, wraplength=WRAP, justify='left')
        self._own_label.grid(row=5, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self._port_pick.current(0)
        self._show_port(0)
        self._show_own()
        return page

    def _radio_ports(self) -> list:
        from automation.dx_mode_view import radio_ports
        cfgs = self.cfg_view().get_port_CFGs()
        return [(port, f'{port} · {name}' if name else str(port))
                for port, name, radio in radio_ports(list(cfgs), lambda p: cfgs.get(p)) if radio]

    # ------------------------------------------------------------------ port choice
    def _keep_port(self):
        """ the values of the shown port into the form """
        if self._port_shown is None:
            return
        values = {key: self._port_vars[key].get().strip() for key in dm.PORT_KEYS}
        values = {key: text for key, text in values.items() if text}
        if values:
            self._form['port_params'][self._port_shown] = values
        else:
            self._form['port_params'].pop(self._port_shown, None)
        self._show_own()

    def _show_port(self, index):
        if not 0 <= index < len(self._ports):
            return
        self._keep_port()
        self._port_shown = self._ports[index][0]
        values = self._form['port_params'].get(self._port_shown, {})
        for key in dm.PORT_KEYS:
            self._port_vars[key].set(values.get(key, ''))

    def _show_own(self):
        own = sorted(self._form['port_params'])
        self._own_label.configure(text=self._get('dxs_ports_own').format(', '.join(map(str, own)) if own else '–'))

    # ------------------------------------------------------------------ form
    def _form_now(self) -> dict:
        self._keep_port()
        form = dict(self._form)
        for key in dm.NUMBERS:
            form[key] = self._vars[key].get()
        for key in dm.SWITCHES:
            form[key] = bool(self._vars[key].get())
        variant = self._vars['text_variant'].get().strip()
        form['text_variant'] = '' if variant == self._variant_none else variant
        return form

    def error_lines(self) -> list:
        """ like the base, the field names (dxs_...) translated too """
        return [self._get(key).format(*[self._get(arg) if isinstance(arg, str) and arg.startswith('dxs_') else arg
                                         for arg in args])
                for _field, key, args in self.errors]

    def has_changes(self) -> bool:
        return dm.changed(self._cfg0, self._form_now())

    def save_config(self) -> bool:
        changes, self.errors = dm.collect(self._form_now())
        self.show_errors()
        if self.errors:
            return False
        if not dm.changed(self._cfg0, self._form_now()):
            return False
        dx = self._dx()
        if dx is not None and callable(getattr(dx, 'set_cfg', None)):
            dx.set_cfg(changes, by='GUI', save=False)      # the settings window saves the main config
            self._cfg0 = self.cfg_view().get_dx_mode_cfg()
        else:
            with cfg_tx(self) as tx:
                tx.set_dx_mode_cfg(dict(tx.get_dx_mode_cfg(), **changes))
                self._cfg0 = tx.get_dx_mode_cfg()
        return True

    def _dx(self):
        from automation.dx_mode_view import get_dx
        get_ph = getattr(self._settings_win, 'get_PH', None)
        try:
            return get_dx(get_ph()) if callable(get_ph) else None
        except Exception as ex:          # a closing main window: the config is written directly
            logger.debug(f"DX mode settings: core not reachable: {ex!r}")
            return None
