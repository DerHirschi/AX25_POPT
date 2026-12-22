"""
    PoPT - APRS settings, tab "Monitor": limits of the telemetry store (PRIO 37 T4).
    Values are checked by ax25aprs.aprs_telemetry.limits_from_text (Tk-free) and handed straight to the
    telemetry store (oldest data goes first). No APRSmain.reinit(): that also restarts the beacon timer, and a
    telemetry limit must never change what is sent. Receive only.
"""
import tkinter as tk
from tkinter import ttk

from ax25aprs.aprs_telemetry import (MAX_REPORTS_DEFAULT, MAX_STATIONS_DEFAULT, REPORTS_RANGE, STATIONS_RANGE,
                                     limits_from_text, telem_limits)
from ax25aprs.aprs_runtime import (APRS_NODE_KEEP_DAYS_DEFAULT, APRS_NODE_MAX_DEFAULT, NODE_KEEP_DAYS_RANGE,
                                   NODE_MAX_RANGE, node_limits_from_text)
from ax25aprs.aprs_track import (AGE_MIN_RANGE, POINTS_RANGE, TRACK_KEYS, TRACK_MAX_RANGE, track_limits,
                                 track_limits_from_text)
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip


class APRSmonitorSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        reports, stations = telem_limits(self._root_win.get_aprs_cfg())
        self.reports_var = tk.StringVar(self, value=str(reports))
        self.stations_var = tk.StringVar(self, value=str(stations))

        frame = ttk.LabelFrame(self, text=self._getTabStr('aprs_set_telem'))
        frame.pack(fill='x', padx=10, pady=10)
        for row, (var, key, tip, (lo, hi), default) in enumerate((
                (self.reports_var, 'aprs_set_telem_reports', 'aprs_set_telem_reports_tip', REPORTS_RANGE,
                 MAX_REPORTS_DEFAULT),
                (self.stations_var, 'aprs_set_telem_stations', 'aprs_set_telem_stations_tip', STATIONS_RANGE,
                 MAX_STATIONS_DEFAULT))):
            label = ttk.Label(frame, text=self._getTabStr(key))
            label.grid(row=row, column=0, sticky='w', padx=5, pady=4)
            spin = ttk.Spinbox(frame, from_=lo, to=hi, increment=10, width=7, textvariable=var)
            spin.grid(row=row, column=1, sticky='w', padx=5, pady=4)
            text = self._getTabStr(tip).format(lo=lo, hi=hi, default=default)
            ttk.Label(frame, text=f'{lo} - {hi}').grid(row=row, column=2, sticky='w', padx=5)
            for widget in (label, spin):
                Tooltip(widget, text=text)
        ttk.Label(frame, text=self._getTabStr('aprs_set_telem_note'), wraplength=520,
                  justify='left').grid(row=2, column=0, columnspan=3, sticky='w', padx=5, pady=(8, 4))

        # CORE>APRS-4: station list limits (age and number)
        aprs_cfg = self._root_win.get_aprs_cfg()
        self.keep_var = tk.StringVar(self, value=str(aprs_cfg.get('aprs_node_keep_days', APRS_NODE_KEEP_DAYS_DEFAULT)))
        self.node_max_var = tk.StringVar(self, value=str(aprs_cfg.get('aprs_node_max', APRS_NODE_MAX_DEFAULT)))
        nodes = ttk.LabelFrame(self, text=self._getTabStr('aprs_set_nodes'))
        nodes.pack(fill='x', padx=10, pady=(0, 10))
        for row, (var, key, (lo, hi), step) in enumerate((
                (self.keep_var, 'aprs_set_nodes_keep', NODE_KEEP_DAYS_RANGE, 1),
                (self.node_max_var, 'aprs_set_nodes_max', NODE_MAX_RANGE, 1000))):
            ttk.Label(nodes, text=self._getTabStr(key)).grid(row=row, column=0, sticky='w', padx=5, pady=4)
            ttk.Spinbox(nodes, from_=lo, to=hi, increment=step, width=7, textvariable=var).grid(
                row=row, column=1, sticky='w', padx=5, pady=4)
            ttk.Label(nodes, text=f'{lo} - {hi}').grid(row=row, column=2, sticky='w', padx=5)
        ttk.Label(nodes, text=self._getTabStr('aprs_set_nodes_note'), wraplength=520,
                  justify='left').grid(row=2, column=0, columnspan=3, sticky='w', padx=5, pady=(8, 4))

        # APRS>WEB-3: tracks for the web map
        points, age_s, max_ids = track_limits(aprs_cfg)
        self.track_vars = [tk.StringVar(self, value=str(v)) for v in (points, age_s // 60, max_ids)]
        tracks = ttk.LabelFrame(self, text=self._getTabStr('aprs_set_tracks'))
        tracks.pack(fill='x', padx=10, pady=(0, 10))
        for col, (var, key, (lo, hi), step) in enumerate((
                (self.track_vars[0], 'aprs_set_tracks_points', POINTS_RANGE, 5),
                (self.track_vars[1], 'aprs_set_tracks_age', AGE_MIN_RANGE, 10),
                (self.track_vars[2], 'aprs_set_tracks_max', TRACK_MAX_RANGE, 500))):
            ttk.Label(tracks, text=self._getTabStr(key)).grid(row=0, column=2 * col, sticky='w', padx=5, pady=4)
            spin = ttk.Spinbox(tracks, from_=lo, to=hi, increment=step, width=6, textvariable=var)
            spin.grid(row=0, column=2 * col + 1, sticky='w', padx=(0, 10), pady=4)
            Tooltip(spin, text=f'{lo} - {hi}')
        ttk.Label(tracks, text=self._getTabStr('aprs_set_tracks_note'), wraplength=520,
                  justify='left').grid(row=1, column=0, columnspan=6, sticky='w', padx=5, pady=(4, 4))

    def save_config(self) -> bool:
        """ always False: no reinit (see above); the main window writes the config when it changed """
        self._save_node_limits()
        self._save_track_limits()
        values, _bad = limits_from_text(self.reports_var.get(), self.stations_var.get())
        self.reports_var.set(str(values['aprs_telem_max_reports']))       # show what is used (clamped)
        self.stations_var.set(str(values['aprs_telem_max_stations']))
        aprs_cfg = self._root_win.get_aprs_cfg()
        if tuple(values.values()) == telem_limits(aprs_cfg):
            return False
        aprs_cfg.update(values)
        store = getattr(self._root_win.popt_main_gui.get_AIS_mainGUI(), 'telemetry', None)
        if store is not None:
            store.set_limits(telem_limits(aprs_cfg))
        return False

    def _save_node_limits(self):
        """ station list: age and number (CORE>APRS-4); the table is trimmed at once, no reinit """
        values, _bad = node_limits_from_text(self.keep_var.get(), self.node_max_var.get())
        self.keep_var.set(str(values['aprs_node_keep_days']))
        self.node_max_var.set(str(values['aprs_node_max']))
        aprs_cfg = self._root_win.get_aprs_cfg()
        defaults = {'aprs_node_keep_days': APRS_NODE_KEEP_DAYS_DEFAULT, 'aprs_node_max': APRS_NODE_MAX_DEFAULT}
        if all(aprs_cfg.get(k, defaults[k]) == v for k, v in values.items()):
            return                      # unchanged: the config stays as it is
        aprs_cfg.update(values)
        ais = self._root_win.popt_main_gui.get_AIS_mainGUI()
        if hasattr(ais, 'set_node_limit'):
            ais.set_node_limit(values['aprs_node_max'])

    def _save_track_limits(self):
        """ tracks for the web map (APRS>WEB-3): applied at once, no reinit """
        values, _bad = track_limits_from_text(*(v.get() for v in self.track_vars))
        for var, key in zip(self.track_vars, TRACK_KEYS):
            var.set(str(values[key]))
        aprs_cfg = self._root_win.get_aprs_cfg()
        if track_limits(dict(aprs_cfg, **values)) == track_limits(aprs_cfg):
            return
        aprs_cfg.update(values)
        ais = self._root_win.popt_main_gui.get_AIS_mainGUI()
        if hasattr(ais, 'set_track_limits'):
            ais.set_track_limits(track_limits(aprs_cfg))
