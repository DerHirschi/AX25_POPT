"""
Settings tab "Digipeater" (K7): digipeater per station callsign.

Values and checks in the Tk-free model gui/settings/digi_model.py; writes only through
POPT_CFG.set_digi_CFG and only when something changed. The digipeater reads its settings per
frame, so a saved change applies at once. Class names and import path stay.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings.cfg_write import cfg_tx, mirror_of
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import digi_model as model
from gui.settings.port_settings.common import state_color
from gui.settings.settings_base import SettingsTab
from gui.gui_classes.guiCL_wrap import set_wrap


HINT_WRAP_MIN = 240           # px, start width of the group hints
HINT_WRAP_PAD = 26            # px, LabelFrame padding (10 each side) and border


class DIGI_cfg_Tab(ttk.Frame):
    """ Settings of one station call. """
    def __init__(self, root_win, digi_settings: dict, get_str=None):
        # GUI-2-101: less padding in the nested notebooks - 'Basic' was 21 px too tall (FR, awdark/awlight, ws)
        ttk.Frame.__init__(self, root_win, padding=(10, 2))
        self._get = get_str or (lambda key: key)
        form = model.form_from_cfg(digi_settings)
        self._vars = {}
        for key in model.BOOL_KEYS:
            self._vars[key] = tk.BooleanVar(self, value=form[key])
        self._vars['tx_port'] = tk.StringVar(self, value=form['tx_port'])
        self._vars['downlink_path'] = tk.StringVar(self, value=form['downlink_path'])
        for key in model.LIMITS:
            self._vars[key] = tk.StringVar(self, value=form[key])
        for key in model.TEXT_KEYS + model.LIST_KEYS:
            self._vars[key] = tk.StringVar(self, value=form[key])
        self._managed_widgets = []
        self._all_widgets = []
        # R43 gap audit: six groups do not fit one page without a scroll bar (user 22.12. 'Einstellungen ohne
        # Scrollbalken': inner tabs instead) - the four groups as before, the D3-D5 fields on a second tab
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._pages = ttk.Notebook(self)
        self._pages.grid(row=0, column=0, sticky='nsew')
        # R47 (DEV-NetRom): the TNN options on a third tab
        basic, more, tnn = (ttk.Frame(self._pages, padding=(0, 4, 0, 0)) for _ in range(3))
        self._pages.add(basic, text=self._get('cfg_digi_page_basic'))
        self._pages.add(more, text=self._get('cfg_digi_page_more'))
        self._pages.add(tnn, text=self._get('cfg_digi_page_tnn'))
        for page in (basic, more, tnn):
            page.columnconfigure(0, weight=1, uniform='col')
            page.columnconfigure(1, weight=1, uniform='col')
        self._build_mode(basic, 0, 0)
        self._build_tx_port(basic, 0, 1)
        self._build_via(basic, 1, 0)
        self._build_limits(basic, 1, 1)
        self._build_more(more, 0, 0)
        self._build_ui(more, 0, 1)
        self._build_tnn(tnn, 0, 0)
        self._set_states()

    def _group(self, parent, row, col, key):
        frame = ttk.LabelFrame(parent, text=self._get(key), padding=(10, 4))
        frame.grid(row=row, column=col, sticky='nsew', padx=(0 if col == 0 else 6, 0 if col else 6), pady=(0, 4))
        frame.columnconfigure(1, weight=1)
        return frame

    def _hint(self, frame, row, key):
        # Mac fit F1 (R82): a fixed 440 px wrap made the two columns 52-97 px too wide on aqua - start narrow so
        # the hint does not set the width, then wrap at the width the group really has
        hint = ttk.Label(frame, text=self._get(key), wraplength=HINT_WRAP_MIN, justify='left',
                         foreground=state_color(self, 'off'))
        hint.grid(row=row, column=0, columnspan=3, sticky='w', pady=(2, 0))
        frame.bind('<Configure>', lambda e, h=hint: self._wrap_hint(h, e.width), add='+')

    @staticmethod
    def _wrap_hint(hint, width):
        # GUI-2-200 (Mac, NL 'Stroomregeling'): the new wrap resized the group and swung for minutes - set_wrap
        set_wrap(hint, max(HINT_WRAP_MIN, width - HINT_WRAP_PAD), width)

    def _check(self, frame, row, key, text_key, managed=True):
        widget = ttk.Checkbutton(frame, text=self._get(text_key), variable=self._vars[key], command=self._set_states)
        widget.grid(row=row, column=0, columnspan=3, sticky='w', pady=1)
        (self._managed_widgets if managed else self._all_widgets).append(widget)
        return widget

    def _build_mode(self, parent, row, col):
        frame = self._group(parent, row, col, 'cfg_digi_mode')
        ttk.Checkbutton(frame, text=self._get('cfg_digi_enabled'), variable=self._vars['digi_enabled'],
                        command=self._set_states).grid(row=0, column=0, columnspan=3, sticky='w', pady=1)
        self._check(frame, 1, 'managed_digi', 'cfg_digi_managed', managed=False)
        self._hint(frame, 2, 'cfg_digi_mode_hint')

    def _build_tx_port(self, parent, row, col):
        frame = self._group(parent, row, col, 'cfg_digi_tx_port')
        for i, (mode, key) in enumerate((('ssid', 'cfg_digi_tx_ssid'), ('mh', 'cfg_digi_tx_mh'),
                                         ('rx', 'cfg_digi_tx_rx'))):
            widget = ttk.Radiobutton(frame, text=self._get(key), value=mode, variable=self._vars['tx_port'])
            widget.grid(row=i, column=0, columnspan=3, sticky='w', pady=1)
            self._managed_widgets.append(widget)

    def _build_via(self, parent, row, col):
        frame = self._group(parent, row, col, 'cfg_digi_via')
        # R46 S4 (DEV-AX25): the switch for links is gone (never had an effect, BEFUND_DIGI_L2_R46 B4)
        self._check(frame, 0, 'UI_short_via', 'cfg_digi_ui_short_via')
        self._hint(frame, 1, 'cfg_digi_via_hint')

    def _build_limits(self, parent, row, col):
        frame = self._group(parent, row, col, 'cfg_digi_limits')
        frame.columnconfigure(1, weight=0)
        frame.columnconfigure(2, weight=1)
        rows = (('rnr_frames_factor', '× MaxFrame'), ('max_buff', 'Bytes'), ('max_n2', ''), ('last_rx_fail_sec', 's'))
        for i, (key, unit) in enumerate(rows):
            self._number(frame, i, key, unit)
        self._hint(frame, len(rows), 'cfg_digi_limits_hint')

    def _number(self, frame, row, key, unit, managed=True):
        low, high = model.LIMITS[key]
        ttk.Label(frame, text=self._get(model.FIELD_LABELS[key])).grid(row=row, column=0, sticky='w', padx=(0, 10),
                                                                       pady=2)
        widget = ttk.Spinbox(frame, from_=low, to=high, width=8, textvariable=self._vars[key],
                             increment=10 if key in ('max_buff', 'last_rx_fail_sec', 'ui_dupe_sec') else 1)
        widget.grid(row=row, column=1, sticky='w', pady=2)
        ttk.Label(frame, text=unit).grid(row=row, column=2, sticky='w', padx=(4, 0))
        (self._managed_widgets if managed else self._all_widgets).append(widget)

    def _build_more(self, parent, row, col):
        """ R43 gap audit: onward link and the extra call (L3 digi; the alias also for the simple digi) """
        frame = self._group(parent, row, col, 'cfg_digi_more')
        frame.columnconfigure(1, weight=0)
        frame.columnconfigure(2, weight=1)
        self._check(frame, 0, 'digi_dm_on_fail', 'cfg_digi_dm_on_fail')
        ttk.Label(frame, text=self._get(model.FIELD_LABELS['digi_alias'])).grid(row=1, column=0, sticky='w',
                                                                                padx=(0, 10), pady=2)
        widget = ttk.Entry(frame, width=10, textvariable=self._vars['digi_alias'])
        widget.grid(row=1, column=1, sticky='w', pady=2)
        self._all_widgets.append(widget)
        self._number(frame, 2, 'max_vias', '', managed=False)
        # R46 S1: SSIDs of a station call without SSID the digi also works for (empty: SSID = existing port)
        label = ttk.Label(frame, text=self._get(model.FIELD_LABELS['digi_ssids']))
        label.grid(row=3, column=0, sticky='w', padx=(0, 10), pady=2)
        widget = ttk.Entry(frame, width=16, textvariable=self._vars['digi_ssids'])
        widget.grid(row=3, column=1, columnspan=2, sticky='w', pady=2)
        for item in (label, widget):
            Tooltip(item, self._get('cfg_digi_ssids_tip'))
        self._all_widgets.append(widget)
        # R46 S2 (DEV-AX25 140d76ea8): both digi kinds; here beside the SSIDs (basic page: no room in clam +10 %)
        Tooltip(self._check(frame, 4, 'station_ports_only', 'cfg_digi_station_ports', managed=False),
                self._get('cfg_digi_station_ports_tip'))
        self._hint(frame, 5, 'cfg_digi_more_hint')

    def _build_ui(self, parent, row, col):
        """ R43 gap audit: UI frames (repeated by both digi kinds) """
        frame = self._group(parent, row, col, 'cfg_digi_ui')
        frame.columnconfigure(1, weight=0)
        frame.columnconfigure(2, weight=1)
        self._number(frame, 0, 'ui_dupe_sec', 's', managed=False)
        self._check(frame, 1, 'ui_mh_rx_port', 'cfg_digi_ui_mh_rx')     # L3 digi, send port rule 'MH' only
        self._hint(frame, 2, 'cfg_digi_ui_hint')

    def _build_tnn(self, parent, row, col):
        """ R47 (DEV-NetRom, BEFUND_DIGI_L2_R46 6.4): TNN behaviour as options, all off by default """
        frame = self._group(parent, row, col, 'cfg_digi_tnn')
        frame.grid_configure(columnspan=2, padx=0)
        downlink_tip = self._get('cfg_digi_downlink_tip')       # R47 (GUI-2): the choice explained in short
        label = ttk.Label(frame, text=self._get('cfg_digi_downlink'))
        label.grid(row=0, column=0, columnspan=3, sticky='w', pady=1)
        Tooltip(label, downlink_tip)
        for i, (path, key) in enumerate((('full', 'cfg_digi_downlink_full'), ('entry', 'cfg_digi_downlink_entry'))):
            widget = ttk.Radiobutton(frame, text=self._get(key), value=path, variable=self._vars['downlink_path'])
            widget.grid(row=1 + i, column=0, columnspan=3, sticky='w', padx=(16, 0), pady=1)
            Tooltip(widget, downlink_tip)
            self._managed_widgets.append(widget)
        for i, (key, text_key, tip_key, managed) in enumerate((
                ('collision_ssid', 'cfg_digi_collision_ssid', 'cfg_digi_collision_ssid_tip', True),
                ('ssid_port_ui_only', 'cfg_digi_ssid_ui_only', 'cfg_digi_ssid_ui_only_tip', False),
                ('ui_port_ssid', 'cfg_digi_ui_port_ssid', 'cfg_digi_ui_port_ssid_tip', True),
                ('alias_any_ssid', 'cfg_digi_alias_any_ssid', 'cfg_digi_alias_any_ssid_tip', False))):
            Tooltip(self._check(frame, 3 + i, key, text_key, managed=managed), self._get(tip_key))
        self._hint(frame, 7, 'cfg_digi_tnn_hint')

    def _set_states(self):
        enabled = self._vars['digi_enabled'].get()
        managed = enabled and self._vars['managed_digi'].get()
        for widget in self._all_widgets:
            widget.configure(state='normal' if enabled else 'disabled')
        for widget in self._managed_widgets:
            widget.configure(state='normal' if managed else 'disabled')

    def get_form(self) -> dict:
        return {key: var.get() for key, var in self._vars.items()}

    def get_cfg_fm_vars(self, old_cfg: dict = None):
        """ -> (cfg, errors) """
        return model.collect(self.get_form(), old_cfg)


class DIGI_SettingsWin(SettingsTab):
    SECTION = 'digi_cfg'      # P1b: config section of the remote form

    def __init__(self, tabctl, root_win=None, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source, padding=(10, 8))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        ttk.Label(self, text=self._get('cfg_digi_hint'), wraplength=1000, justify='left').grid(
            row=0, column=0, sticky='w', pady=(0, 6))
        self._tab_list = {}
        all_digis = self._all_digis()
        if not all_digis:
            ttk.Label(self, text=self._get('cfg_digi_none')).grid(row=1, column=0, sticky='nw')
        else:
            self._notebook = ttk.Notebook(self)
            self._notebook.grid(row=1, column=0, sticky='nsew')
            for digi_call, digi_cfg in all_digis.items():
                tab = DIGI_cfg_Tab(self._notebook, digi_cfg, self._get)
                self._tab_list[digi_call] = tab
                self._notebook.add(tab, text=str(digi_call))
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=2, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._start_forms = self._forms()
        # P1b: collected start values per call (collect() fills in defaults: those are no change)
        self._remote_base = self._collect_all()[0] if self._remote else None

    def _all_digis(self) -> dict:
        if self._remote:
            return dict(self._src.section(self.SECTION) or {})
        return mirror_of(self).get_digi_CFG()

    def _collect_all(self):
        """ -> ({call: cfg}, errors) without writing """
        all_digis = self._all_digis()
        result, errors = {}, []
        for call, tab in self._tab_list.items():
            cfg, errs = tab.get_cfg_fm_vars(all_digis.get(call))
            errors += errs
            result[call] = cfg
        return result, errors

    def remote_changes(self) -> tuple:
        """ P1b: {digi_cfg.<call>.<key>: value} the user changed in this remote form """
        from gui.settings.port_settings.model import mask_changes
        if not self._remote:
            return {}, []
        new, self.errors = self._collect_all()
        self.show_errors()
        if self.errors:
            return {}, self.errors
        paths = {}
        for call, cfg in new.items():
            for key, value in mask_changes((self._remote_base or {}).get(call, {}), cfg).items():
                paths[f'{self.SECTION}.{call}.{key}'] = value
        return paths, []

    def _forms(self) -> dict:
        return {call: tab.get_form() for call, tab in self._tab_list.items()}

    def has_changes(self) -> bool:
        return self._forms() != self._start_forms

    def save_config(self) -> bool:
        if self._remote:
            return False            # P1b: a remote form never writes the local config
        all_digis = mirror_of(self).get_digi_CFG()
        new_cfg, self.errors, changed = dict(all_digis), [], False
        for call, tab in self._tab_list.items():
            cfg, errors = tab.get_cfg_fm_vars(all_digis.get(call))
            if errors:
                if not self.errors:
                    self._notebook.select(tab)
                self.errors += [(field, key, args) for field, key, args in errors]
                continue
            if model.is_changed(cfg, all_digis.get(call)):
                new_cfg[call] = cfg
                changed = True
        self.show_errors()
        if self.errors:
            return False
        if changed:
            with cfg_tx(self) as tx:
                tx.set_digi_CFG(new_cfg)
        self._start_forms = self._forms()
        return changed
