import tkinter as tk
from tkinter import ttk
from tkinter.messagebox import askyesno, showwarning

from ax25aprs.aprs_beacon_limits import beacon_problems, enforce_new_beacon
from ax25aprs.aprs_beacon_pos import beacon_position_info, locator_accuracy_km
from ax25aprs.aprs_checks import beacon_text_one_line
from ax25aprs.aprs_constant import APRS_INET_PORT_ID, APRS_POS_BEACON_COMMENT_MAX
from ax25aprs.aprs_port_id import beacon_ports, port_id_of
from cfg.default_config import getNew_APRS_beacon_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.aprs import aprs_ui
from gui.aprs.aprs_cfg_same import same_cfg
from gui.settings.port_settings.radio_ports import radio_cfg_ids
from fnc.ax25_fnc import validate_ax25Call
from fnc.str_fnc import get_strTab
from gui.aprs.guiAPRS_symbol_tab import APRSymbolTab
from gui.planner.schedule_dialog import PoPT_Set_Scheduler


# R69 L2/L3 (live report): a new beacon of this tab gets what the APRS wizard gives (core/wizard/aprs_wizard
# DEFAULT_INTERVAL, DEFAULT_SYMBOL) - before: interval 0 (never sent) and no symbol (never sent), without a word
NEW_BEACON_INTERVAL_MIN = 30
NEW_BEACON_SYMBOL = '/-'


def _new_beacon_cfg() -> dict:
    """ a new beacon: cfg.default_config with the wizard's interval and symbol; still off (be_enabled False) """
    cfg = getNew_APRS_beacon_cfg()
    cfg['be_scheduler_cfg'] = dict(cfg['be_scheduler_cfg'], repeat_min=NEW_BEACON_INTERVAL_MIN)
    cfg['be_symbol'] = NEW_BEACON_SYMBOL
    return cfg


def _default_schedule() -> dict:
    """ the scheduler default of a new beacon (cfg.default_config, not schedule.popt_sched: S2) """
    return dict(_new_beacon_cfg()['be_scheduler_cfg'])


def first_beacon_text(sched_cfg, lang) -> str:
    """ R69 L1: the scheduler sends the first beacon one interval after saving, not at once - say so """
    try:
        rep = int((sched_cfg or {}).get('repeat_min', 0) or 0)
    except (TypeError, ValueError, AttributeError):
        rep = 0
    if rep <= 0:
        return get_strTab('aprs_be_no_interval', lang)
    return get_strTab('aprs_be_first_in', lang).format(rep, rep)


def _km_text(km: float) -> str:
    if km >= 10:
        return f"{round(km)} km"
    if km >= 1:
        return f"{km:.1f} km"
    return f"{max(1, round(km * 1000))} m"


def beacon_position_text(ais_cfg, own_locator, lang) -> str:
    """ Security 432 KANN 2: what position the beacon sends - the coordinate, the middle of a locator (and how
    far off it may be) or none (not sent); same rule as schedule.tasks.APRSbeaconTask.beacon_position """
    lat, lon, loc = beacon_position_info(ais_cfg if isinstance(ais_cfg, dict) else {}, own_locator)
    if lat is None:
        return get_strTab('aprs_be_pos_none', lang)
    if not loc:
        return get_strTab('aprs_be_pos_coord', lang).format(f"{lat:.4f}", f"{lon:.4f}")
    return get_strTab('aprs_be_pos_loc', lang).format(loc, _km_text(locator_accuracy_km(loc, lat)))


class APRSbeaconSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self.style          = root_win.style
        self.style_name     = root_win.style_name
        self._root_win      = root_win
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())

        icons = root_win.popt_main_gui.guiIcon.get_aprs_icon_tab_32()
        # a dict of PhotoImages (guiMain_Icons); anything else (stand-ins) gives no icon - a new beacon now has a symbol
        self._aprs_icon_tab = icons if isinstance(icons, dict) else {}
        ###################################
        # CFG
        ais_cfg:          dict  = self._root_win.get_aprs_cfg()
        self._beacon_cfg: dict  = ais_cfg.get('aprs_beacons', {})
        # B3: beacons stored when the window opened are never changed by the limits, new ones are
        self._stored_keys       = set(self._beacon_cfg)
        self.schedule_config    = _default_schedule()
        self.selected_icon      = ''
        ###################################
        self.symbol_win   = None
        self.schedule_win = None
        ###################################
        # VAR's
        self._tab_vars    = {}
        ###################################
        fram_1 = ttk.Frame(self)
        fram_2 = ttk.Frame(self)
        fram_1.pack(fill='x',    expand=False,  padx=15, pady=15)
        fram_2.pack(fill='both', expand=False, padx=15, pady=15)
        ###################################
        ttk.Button(fram_1,
                   text=self._getTabStr('new'),
                   command=self._add_new_tab
                   ).pack(side='left', fill='x', expand=False)

        ttk.Button(fram_1,
                   text=self._getTabStr('delete'),
                   command=self._del_tab
                   ).pack(side='right', expand=False)
        ##
        self._tabctl = ttk.Notebook(fram_2)
        self._tabctl.pack(side='top', fill='both', expand=True)
        #self._tabctl.bind("<<NotebookTabChanged>>", self._select_hBBS_tab)
        ###################################

        if not self._beacon_cfg:
            self._add_new_tab()
        else:
            self._get_vars_fm_cfg()

    #############################################
    def _get_vars_fm_cfg(self):
        for k, cfg in self._beacon_cfg.items():
            if not cfg:
                logger.warning(f"Empty APRS-Beacon CFG for {k}")
                cfg = _new_beacon_cfg()
            self._add_new_tab(cfg)


    def _add_new_tab(self, cfg=None):
        if not cfg:
            cfg = _new_beacon_cfg()
            if cfg.get('be_from', '') in self._beacon_cfg:
                return {}
        ###########################################
        # VARs
        be_text_var           = tk.StringVar( self, value=cfg.get('be_text',            ''))
        be_from_var           = tk.StringVar( self, value=cfg.get('be_from',            'NOCALL'))
        be_via_var            = tk.StringVar( self, value=cfg.get('be_via',             ''))
        be_wide_var           = tk.StringVar( self, value=str(cfg.get('be_wide',        0)))
        be_enabled_var        = tk.BooleanVar(self, value=cfg.get('be_enabled',         False))

        port_opt  = radio_cfg_ids(aprs_ui.cfg(self).get_port_CFGs()) + [APRS_INET_PORT_ID]
        # R69 F2: the stored ports are int (wizard, migrated configs); the boxes are keyed by text
        port_cfg  = [str(p) for p in beacon_ports(cfg.get('be_ports', []))]
        # N178/3: a stored port that is not configured any more stays (shown, OK keeps it) with a hint
        gone_ports = [p for p in port_cfg if p not in [str(o) for o in port_opt]]
        port_opt  = list(port_opt) + gone_ports
        port_vars = {}
        for port_id in port_opt:
            if str(port_id) in port_cfg:
                port_vars[str(port_id)] = tk.BooleanVar(self, value=True)
            else:
                port_vars[str(port_id)] = tk.BooleanVar(self, value=False)
        #
        ###########################################
        # Root Frame
        tab_frame   = ttk.Frame(self._tabctl)
        self._tabctl.add(tab_frame, text=be_from_var.get())
        ###########################################
        # Frames
        frame_1      = ttk.Frame(tab_frame)
        frame_1.pack(expand=True,  fill='both')
        #################################################################
        # R Frame
        addr_f       = ttk.Frame(frame_1)
        ports_f      = ttk.Frame(frame_1)
        symbol_btn_f = ttk.Frame(frame_1)
        text_f       = ttk.Frame(frame_1)
        sched_btn_f  = ttk.Frame(frame_1)

        # Pack it
        addr_f.pack(            side='top',  expand=False, fill='x', padx=15, pady=10)
        ports_f.pack(           side='top',  expand=False, fill='x', padx=15, pady=10)
        symbol_btn_f.pack(      side='top',  expand=False, fill='x', padx=15, pady=10)
        text_f.pack(            side='top',  expand=False, fill='x', padx=15, pady=10)
        sched_btn_f.pack(       side='top',  expand=False, fill='x', padx=15, pady=10)

        #################
        # from_f
        my_call_f = ttk.Frame(addr_f)
        my_call_f.pack(side='left')
        opt = aprs_ui.cfg(self).get_stat_CFG_keys()
        if opt:
            opt = [cfg.get('be_from', opt[0])] + opt

        ttk.Label(my_call_f, text=f"{self._getTabStr('from')}: ").pack(side='left', anchor='w')
        ttk.OptionMenu(my_call_f,
                       be_from_var, *opt,
                       command=lambda e :self._set_tab_key()).pack(side='left', anchor='w', padx=10)
        #################
        # via_f
        via_f = ttk.Frame(addr_f)
        via_f.pack(side='left')
        ttk.Label(via_f, text="VIA: ").pack(side='left', anchor='w')
        ttk.Entry(via_f, textvariable=be_via_var, width=20).pack(side='left', anchor='w', padx=10)
        #################
        # wide_f
        wide_f = ttk.Frame(addr_f)
        wide_f.pack(side='left')
        wide_opt = [str(cfg.get('be_wide', 0))] + [str(x) for x in range(0, 8)]
        ttk.Label(wide_f, text="WIDE: ").pack(side='left', anchor='w')
        ttk.OptionMenu(wide_f, be_wide_var, *wide_opt).pack(side='left', anchor='w', padx=10)
        ########-----------#########
        # ports_f
        ttk.Label(ports_f, text="Ports").pack(anchor='w')
        p_frame = ttk.Frame(ports_f)
        p_frame.pack(fill='x')
        for port_id, var in port_vars.items():
            ttk.Checkbutton(p_frame, variable=var,
                            text=f'{port_id} (?)' if port_id in gone_ports else port_id).pack(side='left', padx=10)
        gone_label = None
        if gone_ports:
            gone_label = ttk.Label(ports_f, text=self._getTabStr('aprs_be_port_gone').format(', '.join(gone_ports)))
            gone_label.pack(anchor='w')

        ########-----------#########
        # symbol_btn_f
        ttk.Button(symbol_btn_f,
                   text=f"Symbol/Icon",
                   command=self._open_IconWin
                   ).pack(side='left', anchor='w', padx=20)

        symbol_cfg = cfg.get('be_symbol', '')
        if not symbol_cfg:
            img = None
        else:
            sym1, sym2 = symbol_cfg
            img = self._aprs_icon_tab.get((sym1, sym2), None)
        if img is not None:
            icon_label       = ttk.Label(symbol_btn_f,image=img)
            icon_label.image = img
        else:
            icon_label = ttk.Label(symbol_btn_f)
        icon_label.pack(side='left',padx=10)
        ########-----------#########
        # text_f
        ttk.Label(text_f, text=f"{self._getTabStr('comment')} :").pack(side='top', anchor='w', padx=10, pady=10)
        ttk.Entry(text_f, textvariable=be_text_var, width=45).pack(side='top', anchor='w', padx=10)

        ########-----------#########
        # sched_btn_f
        ttk.Button(sched_btn_f,
                   text=f"{self._getTabStr('scheduler')}",
                   command=self._open_schedWin
                   ).pack(side='left', anchor='w', padx=20)
        ttk.Checkbutton(sched_btn_f,
                        text=self._getTabStr('active'),
                        variable=be_enabled_var).pack(side='right', anchor='e', padx=20)
        first_label = ttk.Label(frame_1, text=first_beacon_text(cfg.get('be_scheduler_cfg'),
                                                                POPT_CFG.get_guiCFG_language()))
        first_label.pack(side='top', anchor='w', padx=35)
        pos_label = ttk.Label(frame_1, text=self._position_text())
        pos_label.pack(side='top', anchor='w', padx=35)

        ret = {
            'be_text_var'           : be_text_var,
            'be_from_var'           : be_from_var,
            'be_via_var'            : be_via_var,
            'be_wide_var'           : be_wide_var,
            'be_enabled_var'        : be_enabled_var,
            'port_vars'             : port_vars,
            'icon_label'            : icon_label,
            'first_label'           : first_label,
            'pos_label'             : pos_label,
            'gone_label'            : gone_label,
        }
        self._tab_vars[cfg.get('be_from', 'NOCALL')] = ret
        if cfg.get('be_from', '') not in self._beacon_cfg:
            self._beacon_cfg[cfg.get('be_from', 'NOCALL')] = cfg
        return ret

    def _del_tab(self):
        ret = askyesno(
            self._getTabStr('delete'),
            f"{self._getTabStr('delete')} ?",
            parent=self._root_win
        )
        if not ret:
            return
        cfg_key = self._get_sel_tabKey()
        if cfg_key:
            self._del_beacon_cfg(cfg_key)
            self._del_tab_vars(cfg_key)
            self._tabctl.forget(self._tabctl.select())

    def _del_tab_vars(self, cfg_key: str):
        if cfg_key in self._tab_vars.keys():
            del self._tab_vars[cfg_key]

    def _del_beacon_cfg(self, cfg_key: str):
        if cfg_key in self._beacon_cfg:
            del self._beacon_cfg[cfg_key]

    def _set_tab_key(self):
        ind = self._get_sel_tabKey()
        if not ind:
            return
        #if ind == 'NOCALL':
        #    self._set_NOCALL_tab()
        #    return
        tab_vars = self._tab_vars.get(ind, {})
        if not tab_vars:
            return
        try:
            from_call = tab_vars.get('be_from_var').get()
        except Exception as ex:
            logger.error(ex)
            return
        if not from_call:
            return
        if from_call in self._tab_vars:
            tab_vars.get('be_from_var').set(ind)
            return
        self._tab_vars[from_call] = dict(tab_vars)
        if ind in self._tab_vars:
            del self._tab_vars[ind]
        if ind in self._stored_keys:            # B3: a stored beacon under a new call stays a stored one
            self._stored_keys.add(from_call)

        if ind not in self._beacon_cfg:
            self._beacon_cfg[from_call] = _new_beacon_cfg()
        else:
            self._beacon_cfg[from_call] = dict(self._beacon_cfg[ind])
            del self._beacon_cfg[ind]
        self._beacon_cfg[from_call]['be_from'] = from_call
        self._set_tab_name(from_call)

    def _set_NOCALL_tab(self):
        nocall_vars = self._tab_vars.get('NOCALL', {})
        if nocall_vars:
            try:
                from_call: str = nocall_vars['be_from_var'].get()
            except Exception as ex:
                logger.error(ex)
                return
            if any((
                    from_call in self._tab_vars,
                    from_call in self._beacon_cfg
            )):
                nocall_vars.get('be_from_var').set('NOCALL')
                return

            self._tab_vars[from_call] = dict(nocall_vars)
            del self._tab_vars['NOCALL']
            self._set_tab_name(from_call)
            if 'NOCALL' not in self._beacon_cfg:
                self._beacon_cfg[from_call] = _new_beacon_cfg()
            else:
                self._beacon_cfg[from_call] = dict(self._beacon_cfg['NOCALL'])
                del self._beacon_cfg['NOCALL']
            self._beacon_cfg[from_call] = _new_beacon_cfg()
            self._beacon_cfg[from_call]['be_from'] = from_call

    #############################################
    def _select_tab(self, event=None):
        ind = self._get_sel_tabKey()
        if ind:
            self._select_scheCfg(ind)
            self._select_symbolCfg(ind)

    def _get_sel_tabKey(self):
        try:
            return self._tabctl.tab(self._tabctl.select(), "text")
        except tk.TclError:
            return ''

    def _set_tab_name(self, name):
        self._tabctl.tab(self._tabctl.select(), text=name)

    #############################################
    def _select_scheCfg(self, cfg_k: str):
        cfg = self._beacon_cfg.get(cfg_k, _new_beacon_cfg())
        self.schedule_config = dict(cfg.get('be_scheduler_cfg', _default_schedule()))

    def _position_text(self) -> str:
        mirror = aprs_ui.cfg(self)
        try:
            ais_cfg, own_loc = mirror.get_CFG_aprs_ais() or {}, mirror.get_guiCFG_locator() or ''
        except Exception as ex:      # noqa: BLE001 - a hint only: the window opens without it
            logger.warning(f"APRS beacon settings: position hint: {ex!r}")
            ais_cfg, own_loc = {}, ''
        return beacon_position_text(ais_cfg, own_loc, POPT_CFG.get_guiCFG_language())

    def _save_scheCfg(self, cfg_k: str):
        cfg = self._beacon_cfg.get(cfg_k, _new_beacon_cfg())
        cfg['be_scheduler_cfg'] = dict(self.schedule_config)
        self._beacon_cfg[cfg_k] = dict(cfg)
        label = self._tab_vars.get(cfg_k, {}).get('first_label')
        if label is not None:
            try:
                label.configure(text=first_beacon_text(cfg['be_scheduler_cfg'], POPT_CFG.get_guiCFG_language()))
            except tk.TclError:     # the window is closing: no label to set
                pass

    #############################################
    def _select_symbolCfg(self, cfg_k: str):
        cfg = self._beacon_cfg.get(cfg_k, _new_beacon_cfg())
        self.selected_icon = str(cfg.get('be_symbol', ''))

    def _save_symbolCfg(self, cfg_k: str):
        cfg = self._beacon_cfg.get(cfg_k, _new_beacon_cfg())
        cfg['be_symbol'] = str(self.selected_icon)
        self._beacon_cfg[cfg_k] = cfg
        # self._set_symbol(cfg_k)

    def _set_symbol(self, cfg_k: str):
        symbol     = self._beacon_cfg.get(cfg_k, _new_beacon_cfg()).get('be_symbol', '')
        if not symbol:
            return
        sym1, sym2 = symbol
        img = self._aprs_icon_tab.get((sym1, sym2), None)
        if img is None:
            logger.debug(f'APRS beacon: no icon for symbol {symbol!r}')
            return
        icon_label = self._tab_vars.get(cfg_k, {}).get('icon_label')
        icon_label: ttk.Label
        icon_label.configure(image=img)
        icon_label.image = img
        #self.update_idletasks()

    #############################################
    def _open_schedWin(self):
        """
        try:
            self.schedule_config['repeat_min'] = int(float(self.intervall_var.get()))
        except ValueError:
            pass
        try:
            self.schedule_config['move'] = int(float(self.move_var.get()))
        except ValueError:
            pass
        """
        if hasattr(self.schedule_win, 'lift'):
            self.schedule_win.lift()
            return
        ind = self._get_sel_tabKey()
        if not ind:
            return
        self._select_scheCfg(ind)
        PoPT_Set_Scheduler(self)

    def scheduler_config_save_task(self):
        """ Task fm PoPT-Scheduler_win"""
        ind = self._get_sel_tabKey()
        if ind:
            self._save_scheCfg(ind)

    #############################################
    def _open_IconWin(self):
        if hasattr(self.symbol_win, 'lift'):
            self.symbol_win.lift()
            return
        ind = self._get_sel_tabKey()
        if not ind:
            return
        self._select_symbolCfg(ind)
        APRSymbolTab(self)

    def icon_config_save_task(self):
        """ Task fm PoPT-Scheduler_win"""
        ind = self._get_sel_tabKey()
        if ind:
            self._save_symbolCfg(ind)
            self._set_symbol(ind)

    #############################################
    def _get_data_fm_vars(self):
        notes = []
        for k, tab_vars in dict(self._tab_vars).items():
            if k == 'NOCALL':
                continue
            tab_vars: dict
            selected_ports = []
            for port_id, port_var in tab_vars.get('port_vars', {}).items():
                if port_var.get():
                    selected_ports.append(port_id_of(port_id))
            selected_ports = beacon_ports(selected_ports)       # R69 F2: stored as int (I-NET stays I-NET)

            from_call       = str(self._tab_vars[k]['be_from_var'].get()).upper()
            via_calls       = str(self._tab_vars[k]['be_via_var'].get() ).upper()

            temp = via_calls.split(' ')
            for call in temp:
                if not validate_ax25Call(call):
                    via_calls = ''
                    break
            try:
                wide = int(self._tab_vars[k]['be_wide_var'].get())
            except ValueError:
                wide = 0

            text = beacon_text_one_line(self._tab_vars[k]['be_text_var'].get())[:APRS_POS_BEACON_COMMENT_MAX]

            cfg = self._beacon_cfg.get(k, _new_beacon_cfg())
            cfg['be_text']      = text
            cfg['be_from']      = from_call
            cfg['be_via']       = via_calls
            cfg['be_wide']      = wide
            cfg['be_ports']     = selected_ports
            cfg['be_enabled']   = bool(self._tab_vars[k]['be_enabled_var'].get())
            notes += self._beacon_limits(k, from_call, cfg)
            if k != from_call:
                self._tab_vars[from_call] = dict(self._tab_vars[k])
                self._set_tab_name(from_call)
                del self._tab_vars[k]
            self._set_beacon_cfg(from_call, cfg)
        self._cleanup_cfg()
        if notes:
            showwarning(self._getTabStr('aprs_be_lim_title'), '\n\n'.join(notes), parent=self)

    def _beacon_limits(self, k: str, call: str, cfg: dict) -> list:
        """ B3 (audit N8/10): a new beacon is brought into >= 10 min / <= WIDE2-2, a stored one only warned """
        if k in self._stored_keys:
            return [self._getTabStr('aprs_be_lim_old').format(call)] if beacon_problems(cfg) else []
        done = enforce_new_beacon(cfg)
        if not done:
            return []
        tab_vars = self._tab_vars[k]
        tab_vars['be_wide_var'].set(str(cfg['be_wide']))
        tab_vars['be_enabled_var'].set(bool(cfg['be_enabled']))
        off = any(kind == 'off' for kind, _ in done)
        return [self._getTabStr('aprs_be_lim_off' if off else 'aprs_be_lim_new').format(call)]

    def _set_beacon_cfg(self, cfg_k: str, cfg: dict):
        #if cfg_k == 'NOCALL':
        #    return
        self._beacon_cfg[cfg_k] = cfg


    def _cleanup_cfg(self):
        if self._beacon_cfg:
            #if self._beacon_cfg.get('NOCALL', None):
            #    #del self._ais_cfg['aprs_beacons']['NOCALL']
            #    self._del_beacon_cfg('NOCALL')
            for k in list(self._beacon_cfg.keys()):
                if k not in self._tab_vars.keys():
                    self._del_beacon_cfg(k)

    #############################################

    def save_config(self):
        """ the beacons into the window's aprs_ais copy; True (the station restarts its beacons) only when they
        differ from the last saved ones (GCV-8: an unchanged 'Save' writes nothing) """
        # self._set_NOCALL_tab()
        self._get_data_fm_vars()
        self._root_win.set_beacon_cfg(dict(self._beacon_cfg))
        saved = self._root_win.get_aprs_base().get('aprs_beacons', {})     # as the core holds them
        return not same_cfg(self._root_win.get_aprs_cfg().get('aprs_beacons', {}), saved)

    #############################################
    def get_icon_tab(self):
        return self._aprs_icon_tab

    #############################################
    def destroy_win(self):
        if hasattr(self.symbol_win, 'destroy_win'):
            self.symbol_win.destroy_win()
        if hasattr(self.schedule_win, 'destroy_win'):
            self.schedule_win.destroy_win()
        self.destroy()