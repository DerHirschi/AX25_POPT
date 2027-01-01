import tkinter as tk
from tkinter import messagebox, ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.loc_fnc import coordinates_to_locator, locator_to_coordinates
from fnc.str_fnc import get_strTab
from ax25aprs.aprs_checks import ais_config_problem
from gui.aprs import aprs_ui
from gui.gui_classes.guiCL_info import info_icon


def _is_float(text) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def _is_int(text) -> bool:
    try:
        int(text)
    except (TypeError, ValueError):
        return False
    return True

class APRSaisSettings(ttk.Frame):
    def _update_inv_hint(self):
        aprs_ui.ask(self, 'aprs.filter_limited', self._show_inv_hint, text=str(self._ais_filter_var.get()))

    def _show_inv_hint(self, ok):
        """ the answer of aprs.filter_limited (R68: without waiting) """
        if not self.winfo_exists():
            return
        if ok is None:          # no core, or a catalogue without the APRS-IS limits: say nothing
            self._inv_hint.configure(text='')
            return
        self._inv_hint.configure(text=self._getTabStr('aprs_ais_inv_ok' if ok else 'aprs_ais_inv_wide'))

    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self.style      = root_win.style
        self._root_win  = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ###################################
        # CFG
        self._ais_cfg: dict = self._root_win.get_aprs_cfg()
        ###################################
        # VAR's
        self._ais_call_var    = tk.StringVar(self,  value=    self._ais_cfg.get('ais_call', ''))
        self._ais_pass_var    = tk.StringVar(self,  value=    self._ais_cfg.get('ais_pass', ''))
        self._ais_filter_var  = tk.StringVar(self,  value=    self._ais_cfg.get('ais_filter', ''))
        self._ais_host_var    = tk.StringVar(self,  value=    self._ais_cfg.get('ais_host', ('', 14580))[0])
        self._ais_port_var    = tk.StringVar(self,  value=str(self._ais_cfg.get('ais_host', ('', 14580))[1]))
        self._ais_loc_var     = tk.StringVar(self,  value=    self._ais_cfg.get('ais_loc', ''))
        self._ais_lat_var     = tk.StringVar(self,  value=str(self._ais_cfg.get('ais_lat', 0.0)))
        self._ais_lon_var     = tk.StringVar(self,  value=str(self._ais_cfg.get('ais_lon', 0.0)))
        self._ais_run_var     = tk.BooleanVar(self, value=    self._ais_cfg.get('ais_active', False))
        # GCV-8 (Testwache 30.12.): the position as the page was built - locator and coordinates fill each other in
        # only when one of them was edited, an unchanged 'Save' writes neither
        self._pos_start = (self._ais_loc_var.get(), self._ais_lat_var.get(), self._ais_lon_var.get())
        ###################################
        fram_l = ttk.Frame(self)
        fram_r = ttk.Frame(self)
        fram_l.pack(side='left', fill='both', expand=True, padx=15, pady=15)
        fram_r.pack(side='left', fill='both', expand=True, padx=15, pady=15)
        ###################################
        # fram_l
        call_f = ttk.Frame(fram_l)
        call_f.pack(anchor='w', pady=5)
        call_f.grid_columnconfigure(0, minsize=120)
        call_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(call_f, text='Call: ').grid(row=0, column=0, sticky='w')
        ttk.Entry(call_f, textvariable=self._ais_call_var, width=10).grid(row=0, column=1, sticky='w')
        #######
        pass_f = ttk.Frame(fram_l)
        pass_f.pack(anchor='w', pady=5)
        pass_f.grid_columnconfigure(0, minsize=120)
        pass_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(pass_f, text=f"{self._getTabStr('password')}: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(pass_f, textvariable=self._ais_pass_var, width=10).grid(row=0, column=1, sticky='w')
        #######
        host_f = ttk.Frame(fram_l)
        host_f.pack(anchor='w', pady=5)
        host_f.grid_columnconfigure(0, minsize=120)
        host_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(host_f, text=f"Server-{self._getTabStr('address')}: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(host_f, textvariable=self._ais_host_var, width=25).grid(row=0, column=1, sticky='w')
        #######
        port_f = ttk.Frame(fram_l)
        port_f.pack(anchor='w', pady=5)
        port_f.grid_columnconfigure(0, minsize=120)
        port_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(port_f, text=f"Server-{self._getTabStr('port')}: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(port_f, textvariable=self._ais_port_var, width=10).grid(row=0, column=1, sticky='w')

        ##########
        filter_f = ttk.Frame(fram_l)
        filter_f.pack(anchor='w', pady=5)

        ttk.Label(filter_f, text='Filter Server').pack(side='left')
        ttk.Entry(filter_f, textvariable=self._ais_filter_var).pack(side='left', padx=5)
        # network inventory (R41 S4): does this filter let APRS-IS into the call audit? follows the typing
        inv_f = ttk.Frame(fram_l)
        inv_f.pack(anchor='w')
        self._inv_hint = ttk.Label(inv_f)
        self._inv_hint.pack(side='left')
        info_icon(inv_f, self._getTabStr('aprs_ais_inv_tip')).pack(side='left', padx=(4, 0))
        self._ais_filter_var.trace_add('write', lambda *_: self._update_inv_hint())
        self._update_inv_hint()
        #######
        connect_f = ttk.Frame(fram_l)
        connect_f.pack(anchor='w', pady=5)

        ttk.Checkbutton(connect_f,
                        text=self._getTabStr('conn_2_aprs_server'),
                        variable=self._ais_run_var).pack(anchor='w')


        ###################################
        # fram_r
        loc_f = ttk.Frame(fram_r)
        loc_f.pack(anchor='w', pady=5)
        loc_f.grid_columnconfigure(0, minsize=120)
        loc_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(loc_f, text="Locator: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(loc_f, textvariable=self._ais_loc_var, width=10).grid(row=0, column=1, sticky='w')
        #######
        lat_f = ttk.Frame(fram_r)
        lat_f.pack(anchor='w', pady=5)
        lat_f.grid_columnconfigure(0, minsize=120)
        lat_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(lat_f, text=f"Latitude: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(lat_f, textvariable=self._ais_lat_var, width=10).grid(row=0, column=1, sticky='w')
        #######
        lon_f = ttk.Frame(fram_r)
        lon_f.pack(anchor='w', pady=5)
        lon_f.grid_columnconfigure(0, minsize=120)
        lon_f.grid_columnconfigure(1, minsize=100)

        ttk.Label(lon_f, text=f"Longitude: ").grid(row=0, column=0, sticky='w')
        ttk.Entry(lon_f, textvariable=self._ais_lon_var, width=10).grid(row=0, column=1, sticky='w')
        #######

    def _warn(self, key: str, value):
        """ Fehlerjagd r42: an invalid entry is no longer taken silently; what is saved stays as before """
        lang = POPT_CFG.get_guiCFG_language()
        logger.warning(f"APRS settings APRS-IS: {key}: {value!r}")
        messagebox.showwarning(get_strTab('aprs_set_err_title', lang), get_strTab(key, lang).format(value),
                               parent=self)

    def save_config(self):
        bad_pos = [v for v in (self._ais_lat_var.get(), self._ais_lon_var.get()) if v.strip() and not _is_float(v)]
        if bad_pos:
            self._warn('aprs_set_err_pos', ', '.join(bad_pos))
        if not _is_int(self._ais_port_var.get()):
            self._warn('aprs_set_err_port', self._ais_port_var.get())
        elif self._ais_run_var.get():
            # L20: switched on, but it could never log in - say so now, not only in the log
            missing = ais_config_problem(self._ais_call_var.get(), self._ais_pass_var.get(),
                                         (self._ais_host_var.get(), int(self._ais_port_var.get())))
            if missing:
                self._warn('aprs_ais_cfg_err', get_strTab(f'aprs_ais_cfg_err_{missing}',
                                                          POPT_CFG.get_guiCFG_language()))
        try:
            lon = float(self._ais_lon_var.get())
        except ValueError:
            lon = 0
        try:
            lat = float(self._ais_lat_var.get())
        except ValueError:
            lat = 0
        loc = self._ais_loc_var.get()
        if (loc, self._ais_lat_var.get(), self._ais_lon_var.get()) == self._pos_start:
            lat = lon = loc = None      # GCV-8: not edited - nothing to fill in

        if loc is None:
            pass
        elif not loc:
            if lat and lon:
                loc = coordinates_to_locator(
                    latitude=lat,
                    longitude=lon,
                )
                self._ais_loc_var.set(loc)
        if loc is not None and (not lat or not lon):
            if loc:
                lat, lon = locator_to_coordinates(loc)
                self._ais_lat_var.set(str(lat))
                self._ais_lon_var.set(str(lon))

        aprs_cfg                = self._root_win.get_aprs_cfg()
        aprs_cfg['ais_call']    = self._ais_call_var.get()
        aprs_cfg['ais_pass']    = self._ais_pass_var.get()
        aprs_cfg['ais_filter']  = self._ais_filter_var.get()
        aprs_cfg['ais_loc']     = self._ais_loc_var.get()
        try:
            aprs_cfg['ais_lat'] = float(self._ais_lat_var.get())
        except ValueError:
            aprs_cfg['ais_lat'] = 0.0
        try:
            aprs_cfg['ais_lon'] = float(self._ais_lon_var.get())
        except ValueError:
            aprs_cfg['ais_lon'] = 0.0
        aprs_cfg['ais_active']  = self._ais_run_var.get()
        try:
            aprs_cfg['ais_host']    = self._ais_host_var.get(), int(self._ais_port_var.get())
        except ValueError:
            pass
