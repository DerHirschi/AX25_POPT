import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from gui.aprs import aprs_ui
from fnc.ax25_fnc import get_list_fm_viaStr
from fnc.str_fnc import get_strTab



def int_or_zero(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0

class APRStracerSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self.style          = root_win.style
        self.style_name     = root_win.style_name
        self._root_win      = root_win
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        #self._aprs_icon_tab = root_win.guiIcon.get_aprs_icon_tab_32()
        # ====================================
        ais_cfg            = aprs_ui.cfg(self).get_CFG_aprs_ais()     # the mirror's copy (Fern-GUI S2 order 5)
        # ====================================
        self._be_port_var = tk.StringVar(self, value=str(ais_cfg.get('be_tracer_port', 0)))
        self._be_wide_var = tk.StringVar(self, value=str(ais_cfg.get('be_tracer_wide', 1)))
        self._be_stat_var = tk.StringVar(self, value=ais_cfg.get('be_tracer_station', 'NOCALL'))
        path = ' '.join(ais_cfg.get('be_tracer_via', []))
        self._be_via_var         = tk.StringVar(self,  value=path)
        self._be_interval_var    = tk.StringVar(self,  value=str(ais_cfg.get('be_tracer_interval', 5)))
        self._be_active_var      = tk.BooleanVar(self, value=ais_cfg.get('be_tracer_active', False))
        self._alarm_active_var   = tk.BooleanVar(self, value=ais_cfg.get('be_tracer_alarm_active', False))
        self._alarm_distance_var = tk.StringVar(self,  value=str(ais_cfg.get('be_tracer_alarm_range', 50)))
        # ====================================
        l_frame = ttk.Frame(self)
        r_frame = ttk.LabelFrame(self, text=f"Beacon {self._getTabStr('settings')}")
        l_frame.pack(side='left', padx=10, pady=10, fill='x', anchor='n')
        r_frame.pack(side='left', padx=10, pady=10, fill='x', anchor='n')
        # ====================================
        # l_frame
        # == Port
        port_f = ttk.Frame(l_frame)
        port_f.pack(padx=5, pady=5, anchor='w')
        options = aprs_ui.radio_port_ids(self)        # snapshot 'ports'
        if not options:
            options = [0]
        ttk.Label(port_f, text='Port ').pack(side='left', padx=5)
        options = [self._be_port_var.get()] + options
        ttk.OptionMenu(port_f, self._be_port_var, *options,).pack(side='left')

        # == Call
        call_f = ttk.Frame(l_frame)
        call_f.pack(padx=5, pady=5, anchor='w')
        options = self._station_options(int_or_zero(ais_cfg.get('be_tracer_port', 0)))

        ttk.Label(call_f, text='Station ').pack(side='left', padx=5)
        self._be_stat_opt = ttk.Combobox(call_f,
                                         width=10,
                                         textvariable=self._be_stat_var,
                                         values=options)
        self._be_stat_opt.pack(side='left')

        # == via
        via_f = ttk.Frame(l_frame)
        via_f.pack(padx=5, pady=5, anchor='w')
        ttk.Label(via_f, text='via ').pack(side='left', padx=5)
        ttk.Entry(via_f, textvariable=self._be_via_var, width=25).pack(side='left')

        # ====================================
        # r_frame
        # == WIDE
        wide_f = ttk.Frame(r_frame)
        wide_f.pack(padx=5, pady=5, anchor='w')
        ttk.Label(wide_f, text='via WIDE ').pack(side='left', padx=5)
        ttk.Spinbox(wide_f,
                    from_=1,
                    to=7,
                    increment=1,
                    width=3,
                    textvariable=self._be_wide_var,
                    # command=self.change_settings
                    ).pack(side='left')

        # == Interval
        interval_f = ttk.Frame(r_frame)
        interval_f.pack(padx=5, pady=5, anchor='w')
        ttk.Label(interval_f, text='Interval ').pack(side='left', padx=5)
        ttk.Spinbox(interval_f,
                    from_=1,
                    to=60,
                    increment=1,
                    width=3,
                    textvariable=self._be_interval_var,
                    # command=self.change_settings
                    ).pack(side='left')

        # == Active
        activ_f = ttk.Frame(r_frame)
        activ_f.pack(padx=5, pady=5, anchor='w')
        ttk.Label(activ_f, text='Activate ').pack(side='left', padx=5)
        ttk.Checkbutton(activ_f,
                        variable=self._be_active_var,
                        command=self._chk_active
                        ).pack(side='left', )

    def _station_options(self, port_id: int) -> list:
        """ query port_calls (R68: the last answer at once, the list follows when it changed) """
        redraw = self.__dict__.setdefault('_redraw_of_port', {}).setdefault(
            port_id, lambda: self._new_station_options(port_id))       # one callback per port (review N3)
        return list(aprs_ui.kept(self, 'port_calls', None, redraw, port_id=port_id) or [])

    def _new_station_options(self, port_id):
        opt = getattr(self, '_be_stat_opt', None)
        if opt is not None and opt.winfo_exists():
            opt.configure(values=self._station_options(port_id))

    def _chk_active(self, event=None):
        """ the switch acts at once (as before): the tracer settings over cfg.set, then aprs.tracer_active - only
        when the core took the settings (a stale copy is refused, nothing is switched with old settings) """
        on = bool(self._be_active_var.get())
        values = self._values()
        self._root_win.get_aprs_cfg().update(values)
        ais_cfg = dict(aprs_ui.cfg(self).get_CFG_aprs_ais())        # the mirror's copy is shared: never in place
        ais_cfg.update(values)

        def done(ok, error=''):
            if ok:
                aprs_ui.call(self, 'aprs.tracer_active', on=on)
            else:
                logger.warning(f"APRS tracer settings: not taken ({error}), tracer not switched - please try again")
        aprs_ui.cfg_set_then(self, 'aprs_ais', ais_cfg, done)
        # self._root_win.set_tracer_icon()

    def _values(self) -> dict:
        path = get_list_fm_viaStr(self._be_via_var.get())
        return {
            'be_tracer_port':           int(self._be_port_var.get()),
            'be_tracer_station':        self._be_stat_var.get(),
            'be_tracer_wide':           int(self._be_wide_var.get()),     # GCV-8: a number, as stored
            'be_tracer_via':            list(path),
            'be_tracer_interval':       int(self._be_interval_var.get()),
            'be_tracer_active':         self._be_active_var.get(),
            'be_tracer_alarm_active':   bool(self._alarm_active_var.get()),
            'be_tracer_alarm_range':    int(self._alarm_distance_var.get()),
        }

    def save_config(self):
        """ into the main window's aprs_ais copy, written with the other tabs by aprs.settings_save (before, this
        tab wrote the config itself and the main window wrote its older copy over it right after) """
        self._root_win.get_aprs_cfg().update(self._values())
