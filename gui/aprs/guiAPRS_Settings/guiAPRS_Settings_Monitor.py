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

    def save_config(self) -> bool:
        """ always False: no reinit (see above); the main window writes the config when it changed """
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
