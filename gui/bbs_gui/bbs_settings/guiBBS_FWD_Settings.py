import tkinter as tk
from tkinter import ttk
from tkinter.messagebox import askyesno

from cfg.default_config import getNew_BBS_FWD_cfg
from cli.cli_main.login_pw import PW_TYPES, PW_TYPE_OFF, norm_pw_type
from bbs.bbs_fwd_w0rli import FWD_MODES, norm_fwd_mode
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.ax25_fnc import get_list_fm_viaStr, validate_ax25Call
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings.guiBBS_ConnScript_add import BBSaddConnScript
from schedule.guiPoPT_Scheduler import PoPT_Set_Scheduler
from schedule.popt_sched import getNew_schedule_config


class BBS_FWD_Settings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self.style         = root_win.style
        self._logTag       = 'guiBBS_FWD_Settings: '
        self._root_win     = root_win
        self._popt_handler = root_win.get_popt_handler()
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ###################################
        # CFG
        self._pms_cfg: dict = self._root_win.get_root_pms_cfg()
        ###################################
        # Vars
        self._bbs_vars = {}
        self._save_notes: list  = []    # BS0 F3: what a save did not take, said in the monitor
        self.save_note: str     = ''
        # self._reverseFWD_var    = tk.BooleanVar(self, value=bool(self._pms_cfg.get('reverseFWD', True)))
        self.schedule_config    = dict(getNew_schedule_config())
        self.schedule_win       = None
        ###################################
        # GUI Stuff
        ttk.Label(self, text='BBS-FWD').pack(side=tk.TOP, expand=False)
        r_btn_fr        = ttk.Frame(self, borderwidth=10)
        r_tab_frame     = ttk.Frame(self, borderwidth=10)

        r_btn_fr.pack(side=tk.TOP, fill=tk.X, expand=False)
        r_tab_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # r2
        ttk.Button(r_btn_fr,
                  text=self._getTabStr('new'),
                  command=self._add_new_homeBBS_tab
                  ).pack(side=tk.LEFT, fill=tk.X, expand=False)

        ttk.Button(r_btn_fr,
                  text=self._getTabStr('delete'),
                  command=self._del_homeBBS_tab
                  ).pack(side=tk.RIGHT, expand=False)

        # r3 NoteBOOK Tab Stuff HomeBBS CFG
        self._tabctl = ttk.Notebook(r_tab_frame)
        self._tabctl.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._tabctl.bind("<<NotebookTabChanged>>", self._select_hBBS_tab)
        # r4
        ttk.Button(r_tab_frame,
                  text=self._getTabStr('save'),
                  command=self._save_hBBS_tab
                  ).pack(side=tk.TOP, expand=True, pady=10)

        #################
        # Var Init
        # self._get_user_data_fm_cfg()
        if not self._pms_cfg.get('fwd_bbs_cfg', {}):
            self._add_new_homeBBS_tab()
        else:
            self._get_hBBS_vars_fm_cfg()

    def _open_conn_sc_win(self):
        if hasattr(self._root_win.add_win, 'lift'):
            self._root_win.add_win.lift()
            return
        if self._root_win.add_win is not None:
            return
        ind = self._get_sel_tabKey()
        if ind:
            BBSaddConnScript(self._root_win, ind)

    def _add_new_homeBBS_tab(self):
        if 'NOCALL' in self._pms_cfg.get('fwd_bbs_cfg', {}).keys():
            return
        self._bbs_vars['NOCALL'] = self._add_fwdBBS_tab()
        self._select_new_tab()

    def _add_fwdBBS_tab(self, cfg=None):
        if not cfg:
            if 'NOCALL' in self._bbs_vars.keys():
                logger.debug("BBS FWD settings: NOCALL entry in config")
            cfg = getNew_BBS_FWD_cfg()
        ###########################################
        # VARs
        port_id_var           = tk.StringVar(self, value=cfg.get('port_id',               '0'))
        dest_call_var         = tk.StringVar(self, value=cfg.get('dest_call',             'NOCALL'))
        regio_var             = tk.StringVar(self, value=cfg.get('regio',                 ''))
        rev_fwd_var           = tk.BooleanVar(self, value=cfg.get('reverseFWD',           True))
        noConnect_var         = tk.BooleanVar(self, value=cfg.get('noConnect',            False))
        bin_mode_var          = tk.BooleanVar(self, value=cfg.get('bin_mode',             False))
        conn_timeout_var      = tk.StringVar(self, value=cfg.get('t_o_next_conn',        '5'))
        dead_conn_timeout_var = tk.StringVar(self, value=cfg.get('t_o_dead_conn',        '5'))
        fwd_in_l4_var         = tk.BooleanVar(self, value=bool(cfg.get('fwd_in_l4',     False)))
        fwd_on_beacon_var     = tk.BooleanVar(self, value=bool(cfg.get('fwd_on_beacon', False)))
        sf_pw_type_var        = tk.StringVar(self, value=norm_pw_type(cfg.get('sf_pw_type', PW_TYPE_OFF)))
        fwd_mode_var          = tk.StringVar(self, value=norm_fwd_mode(cfg.get('fwd_mode')))

        #pn_fwd_var            = tk.BooleanVar(self, value=cfg.get('pn_fwd',               True))
        #bl_fwd_var            = tk.BooleanVar(self, value=cfg.get('bl_fwd',               True))
        #pn_fwd_auto_path_var  = tk.BooleanVar(self, value=cfg.get('pn_fwd_auto_path',     True))
        pn_fwd_alter_path_var = tk.BooleanVar(self, value=cfg.get('pn_fwd_alter_path',    True))

        viacalls            = ' '.join(cfg.get('via_calls',                             []))
        via_calls_var       = tk.StringVar(self, value=viacalls)
        axip = cfg.get('axip_add', None)
        if not axip:
            axip = ('', 0)
        axip_var            = tk.StringVar(self, value=axip[0])
        axip_port_var       = tk.StringVar(self, value=axip[1])
        ###########################################
        # Root Frame
        tab_frame   = ttk.Frame(self._tabctl)
        self._tabctl.add(tab_frame, text=dest_call_var.get())
        ###########################################
        # L/R Frames
        l_frame      = ttk.Frame(tab_frame, borderwidth=10)
        r_frame      = ttk.Frame(tab_frame, borderwidth=10)

        l_frame.pack(side=tk.LEFT, expand=False, fill=tk.Y)
        ttk.Separator(tab_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, expand=False)
        r_frame.pack(side=tk.LEFT, expand=False, fill=tk.Y)
        ###########################################
        # L Frame
        hbbs_call_f     = ttk.Frame(l_frame, borderwidth=10)
        hbbs_regio_f    = ttk.Frame(l_frame, borderwidth=10)
        p_id_f          = ttk.Frame(l_frame, borderwidth=10)
        via_f           = ttk.Frame(l_frame, borderwidth=10)
        axip_f          = ttk.Frame(l_frame, borderwidth=10)
        axip_port_f     = ttk.Frame(l_frame, borderwidth=10)
        # Pack it
        hbbs_call_f.pack(side=tk.TOP, expand=True, fill=tk.X)
        hbbs_regio_f.pack(side=tk.TOP, expand=True, fill=tk.X)
        p_id_f.pack(side=tk.TOP, expand=True, fill=tk.X)
        via_f.pack(side=tk.TOP, expand=True, fill=tk.X)
        axip_f.pack(side=tk.TOP, expand=True, fill=tk.X)
        axip_port_f.pack(side=tk.TOP, expand=True, fill=tk.X)

        ##################################
        ttk.Label(hbbs_call_f, text='BBS Call: ').pack(side=tk.LEFT, expand=False)
        ttk.Entry(hbbs_call_f,
                 textvariable=dest_call_var,
                 width=10).pack(side=tk.LEFT, expand=False)

        ttk.Label(hbbs_regio_f, text=f"{self._getTabStr('region')}: ").pack(side=tk.LEFT, expand=False)
        ttk.Entry(hbbs_regio_f,
                 textvariable=regio_var,
                 width=20).pack(side=tk.LEFT, expand=False)

        ttk.Label(p_id_f, text='Port ID: ').pack(side=tk.LEFT, expand=False)
        options = list(self._popt_handler.get_all_ports().keys())
        if not options:
            options = ['-']
            port_id_var.set(options[0])
        options =[port_id_var.get()] + options
        ttk.OptionMenu(p_id_f,
                      port_id_var,
                      *options
                      ).pack(side=tk.LEFT, expand=False)
        port_id_var.set(cfg.get('port_id', '0'))

        ttk.Label(via_f, text='VIA: ').pack(side=tk.LEFT, expand=False)
        ttk.Entry(via_f,
                 textvariable=via_calls_var,
                 width=40).pack(side=tk.LEFT, expand=False)


        ttk.Label(axip_f, text='AXIP: ').pack(side=tk.LEFT, expand=False)
        ttk.Entry(axip_f,
                 textvariable=axip_var,
                 width=25).pack(side=tk.LEFT, expand=False)


        ttk.Label(axip_port_f, text='AXIP-Port: ').pack(side=tk.LEFT, expand=False)
        ttk.Entry(axip_port_f,
                 textvariable=axip_port_var,
                 width=5).pack(side=tk.LEFT, expand=False)

        #################################################################
        # R Frame
        rev_fwd_frame       = ttk.Frame(r_frame, borderwidth=10)
        noConnect           = ttk.Frame(r_frame, borderwidth=10)
        binMode_f           = ttk.Frame(r_frame, borderwidth=10)
        allow_pn_auto_path  = ttk.Frame(r_frame, borderwidth=10)
        allow_pn_alt_path   = ttk.Frame(r_frame, borderwidth=10)
        conn_timeout_f      = ttk.Frame(r_frame, borderwidth=10)
        dead_conn_tout_f    = ttk.Frame(r_frame, borderwidth=10)
        conn_script_f       = ttk.Frame(r_frame, borderwidth=10)
        fwd_in_l4_f         = ttk.Frame(r_frame, borderwidth=10)
        sf_pw_f             = ttk.Frame(r_frame, borderwidth=10)
        fwd_mode_f          = ttk.Frame(r_frame, borderwidth=10)
        # Pack it
        rev_fwd_frame.pack(     side=tk.TOP, expand=False, fill=tk.X)
        noConnect.pack(         side=tk.TOP, expand=False, fill=tk.X)
        binMode_f.pack(         side=tk.TOP, expand=False, fill=tk.X)
        allow_pn_auto_path.pack(side=tk.TOP, expand=False, fill=tk.X)
        allow_pn_alt_path.pack( side=tk.TOP, expand=False, fill=tk.X)
        conn_timeout_f.pack(    side=tk.TOP, expand=False, fill=tk.X)
        dead_conn_tout_f.pack(  side=tk.TOP, expand=False, fill=tk.X)
        conn_script_f.pack(     side=tk.TOP, expand=False, fill=tk.X)
        fwd_in_l4_f.pack(       side=tk.TOP, expand=False, fill=tk.X)
        sf_pw_f.pack(           side=tk.TOP, expand=False, fill=tk.X)
        fwd_mode_f.pack(        side=tk.TOP, expand=False, fill=tk.X)
        #################
        # rev_fwd_frame
        ttk.Checkbutton(rev_fwd_frame,
                       variable=rev_fwd_var,
                       text='Reverse-FWD').pack(side=tk.LEFT, expand=False)

        ttk.Button(rev_fwd_frame,
                  text='Schedule',
                  command=self._open_schedWin
                  ).pack(side=tk.LEFT, expand=False, padx=120)

        #################
        # allow_rev_fwd
        ttk.Checkbutton(noConnect,
                       variable=noConnect_var,
                       state='Normal',
                       text=self._getTabStr('noConnect')).pack(side=tk.LEFT, expand=False)
        #################
        #################
        # allow_rev_fwd
        ttk.Checkbutton(binMode_f,
                        variable=bin_mode_var,
                        state="Normal",
                        text="BIN-MODE (don't use with Open-BCM Stations)").pack(side=tk.LEFT, expand=False)
        #################
        #################
        # allow_pn_alt_path
        ttk.Checkbutton(allow_pn_alt_path,
                       variable=pn_fwd_alter_path_var,
                       state='disabled',    # TODO
                       text=self._getTabStr('allowPN_AlterPath')).pack(side=tk.LEFT, expand=False)

        #################
        # conn_timeout_f
        ttk.Label(conn_timeout_f, text=self._getTabStr('conn_intervall')).pack(side=tk.LEFT, expand=False)
        ttk.Spinbox(conn_timeout_f,
                   textvariable=conn_timeout_var,
                   from_=1,
                   to=240,
                   increment=1,
                   width=3
                   ).pack(side=tk.LEFT, expand=False)

        #################
        # dead_conn_tout_f
        ttk.Label(dead_conn_tout_f, text=self._getTabStr('conn_timeout')).pack(side=tk.LEFT, expand=False)
        ttk.Spinbox(dead_conn_tout_f,
                    textvariable=dead_conn_timeout_var,
                    from_=1,
                    to=30,
                    increment=1,
                    width=3
                    ).pack(side=tk.LEFT, expand=False)

        #################
        # conn_script_f
        ttk.Button(conn_script_f,
                   text="Connect Script",
                   command=self._open_conn_sc_win
                   ).pack(side="left", expand=False)

        #################
        # fwd_in_l4_f (rights review L7: off by default)
        ttk.Checkbutton(fwd_in_l4_f,
                        variable=fwd_in_l4_var,
                        text=self._getTabStr('bbs_fwd_in_l4')).pack(side=tk.LEFT, expand=False)
        ttk.Checkbutton(fwd_in_l4_f,
                        variable=fwd_on_beacon_var,
                        text=self._getTabStr('bbs_fwd_on_beacon')).pack(side=tk.TOP, anchor=tk.W, expand=False)
        ttk.Label(fwd_in_l4_f, text=self._getTabStr('bbs_fwd_way_hint'),
                  wraplength=420, justify=tk.LEFT).pack(side=tk.TOP, anchor=tk.W, expand=False)

        #################
        # sf_pw_f: password protected S&F (OpenBCM SFPWTYPE, PRIO 19)
        ttk.Label(sf_pw_f, text=self._getTabStr('bbs_fwd_sf_pw')).pack(side=tk.LEFT, expand=False)
        ttk.Combobox(sf_pw_f,
                     textvariable=sf_pw_type_var,
                     values=list(PW_TYPES),
                     state='readonly',
                     width=8).pack(side=tk.LEFT, expand=False, padx=5)
        ttk.Label(sf_pw_f, text=self._getTabStr('bbs_fwd_sf_pw_hint')).pack(side=tk.LEFT, expand=False)
        #################
        # fwd_mode_f: FBB batch or W0RLI/MBL (one mail per exchange), AUTO from the SID (KOORDINATION>BBS-39)
        ttk.Label(fwd_mode_f, text=self._getTabStr('bbs_fwd_mode')).pack(side=tk.LEFT, expand=False)
        ttk.Combobox(fwd_mode_f,
                     textvariable=fwd_mode_var,
                     values=list(FWD_MODES),
                     state='readonly',
                     width=8).pack(side=tk.LEFT, expand=False, padx=5)
        ttk.Label(fwd_mode_f, text=self._getTabStr('bbs_fwd_mode_hint')).pack(side=tk.LEFT, expand=False)


        return {
            'port_id_var'           : port_id_var,
            'dest_call_var'         : dest_call_var,
            'regio_var'             : regio_var,
            'via_calls_var'         : via_calls_var,
            'axip_var'              : axip_var,
            'axip_port_var'         : axip_port_var,
            'rev_fwd_var'           : rev_fwd_var,
            'noConnect_var'         : noConnect_var,
            'bin_mode_var'          : bin_mode_var,

            #'bl_fwd'                : bl_fwd_var,
            #'pn_fwd'                : pn_fwd_var,
            #'pn_fwd_auto_path'      : pn_fwd_auto_path_var,
            'pn_fwd_alter_path'     : pn_fwd_alter_path_var,
            'conn_timeout_var'      : conn_timeout_var,
            'dead_conn_timeout_var' : dead_conn_timeout_var,
            'fwd_in_l4_var'         : fwd_in_l4_var,
            'fwd_on_beacon_var'     : fwd_on_beacon_var,
            'sf_pw_type_var'        : sf_pw_type_var,
            'fwd_mode_var'          : fwd_mode_var,
        }

    def _del_homeBBS_tab(self):
        ret = askyesno(
            self._getTabStr('delete'),
            f"{self._getTabStr('delete')} ?",
            parent=self._root_win
        )
        if not ret:
            return
        cfg_key = self._get_sel_tabKey()
        if cfg_key:
            self._del_homeBBS_cfg(cfg_key)
            self._del_homeBBS_vars(cfg_key)
            self._tabctl.forget(self._tabctl.select())

    def _get_hBBS_vars_fm_cfg(self):
        for k, fwd_cfg in self._pms_cfg.get('fwd_bbs_cfg', {}).items():
            if not fwd_cfg:
                logger.warning(self._logTag + f"Empty FWD-CFG for {k}")
                fwd_cfg = getNew_BBS_FWD_cfg()
            self._bbs_vars[fwd_cfg.get('dest_call', 'NOCALL')] = self._add_fwdBBS_tab(fwd_cfg)

    def _set_NOCALL_tab(self):
        nocall_vars = self._bbs_vars.get('NOCALL', {})
        if nocall_vars:
            dest_call = str(nocall_vars['dest_call_var'].get()).upper()
            if dest_call == 'NOCALL' or not validate_ax25Call(dest_call):
                # BS0 F3: a new partner without a valid call is never saved (also not as 'NOCALL'), but said
                self._save_notes.append(f"BBS Call '{dest_call}' ?")
                return

            if dest_call in self._bbs_vars:     # BS0 F3: never overwrite a partner that is there already
                self._save_notes.append(f"{dest_call}: {self._getTabStr('already_exists')}")
                return
            self._bbs_vars[dest_call]   = dict(self._bbs_vars['NOCALL'])
            self._set_tab_name(dest_call, 'NOCALL')
            self._bbs_vars['NOCALL']    = {}

    def _set_tab_name(self, name, old_name=None):
        """ Renames the tab of the partner old_name (BS0 F3: before, always the selected tab) """
        tab = self._tabctl.select()
        if old_name is not None:
            for tab_id in self._tabctl.tabs():
                if self._tabctl.tab(tab_id, 'text') == old_name:
                    tab = tab_id
                    break
        self._tabctl.tab(tab, text=name)

    def _get_hBBS_data_fm_vars(self):
        """ BS0 F3: a partner whose fields are not valid keeps its saved values, and this is said (save_note);
            before, it was skipped silently. A changed call renames the partner (saved under the new call). """
        for k in list(self._bbs_vars.keys()):
            if k == 'NOCALL' or not self._bbs_vars.get(k):
                continue
            try:
                port_id     = int(self._bbs_vars[k]['port_id_var'].get())
            except ValueError:
                self._save_notes.append(f"{k}: Port ID ?")
                continue
            dest_call       = str(self._bbs_vars[k]['dest_call_var'].get()).upper()
            if not validate_ax25Call(dest_call):
                self._save_notes.append(f"{k}: BBS Call '{dest_call}' ?")
                continue
            if dest_call != k and dest_call in self._bbs_vars:
                self._save_notes.append(f"{k}: {dest_call} - {self._getTabStr('already_exists')}")
                continue
            axip_port_str   = str(self._bbs_vars[k]['axip_port_var'].get()).strip()
            try:
                axip_port   = int(axip_port_str) if axip_port_str else 0
            except ValueError:
                self._save_notes.append(f"{k}: AXIP Port ?")
                continue
            if not 0 <= axip_port <= 65535:
                self._save_notes.append(f"{k}: AXIP Port ?")
                continue
            regio               = str(self._bbs_vars[k]['regio_var'].get())
            via_calls           = str(self._bbs_vars[k]['via_calls_var'].get())
            axip_ip             = str(self._bbs_vars[k]['axip_var'].get())
            rev_fwd             = bool(self._bbs_vars[k]['rev_fwd_var'].get())
            noConnect           = bool(self._bbs_vars[k]['noConnect_var'].get())
            bin_mode            = bool(self._bbs_vars[k]['bin_mode_var'].get())

            pn_fwd_alter_path   = bool(self._bbs_vars[k]['pn_fwd_alter_path'].get())
            try:
                conn_timeout        = int(self._bbs_vars[k]['conn_timeout_var'].get())
            except ValueError:
                conn_timeout        = 5

            try:
                dead_conn_timeout        = int(self._bbs_vars[k]['dead_conn_timeout_var'].get())
            except ValueError:
                dead_conn_timeout        = 5
            fwd_bbs_cfg = self._get_fwdBBS_cfg(k)
            fwd_bbs_cfg['port_id']     = port_id
            fwd_bbs_cfg['regio']       = regio.upper()
            fwd_bbs_cfg['dest_call']   = dest_call  # # # #
            fwd_bbs_cfg['via_calls']   = get_list_fm_viaStr(via_calls.upper())
            fwd_bbs_cfg['axip_add']    = axip_ip, axip_port
            fwd_bbs_cfg['reverseFWD']  = rev_fwd
            fwd_bbs_cfg['noConnect']   = noConnect
            fwd_bbs_cfg['bin_mode']    = bin_mode

            #fwd_bbs_cfg['bl_fwd']              = allow_bl_fwd
            #fwd_bbs_cfg['pn_fwd']              = allow_pn_fwd
            # fwd_bbs_cfg['pn_fwd_auto_path']    = pn_fwd_auto_path
            fwd_bbs_cfg['pn_fwd_alter_path']   = pn_fwd_alter_path
            fwd_bbs_cfg['t_o_next_conn']       = conn_timeout
            fwd_bbs_cfg['t_o_dead_conn']       = dead_conn_timeout
            fwd_bbs_cfg['fwd_in_l4']           = bool(self._bbs_vars[k]['fwd_in_l4_var'].get())
            fwd_bbs_cfg['fwd_on_beacon']       = bool(self._bbs_vars[k]['fwd_on_beacon_var'].get())
            fwd_bbs_cfg['sf_pw_type']          = norm_pw_type(self._bbs_vars[k]['sf_pw_type_var'].get())
            fwd_bbs_cfg['fwd_mode']            = norm_fwd_mode(self._bbs_vars[k]['fwd_mode_var'].get())
            if k != dest_call:
                # BS0 F3: saved under the NEW call (before: under the old one, which the cleanup below then
                # deleted - the partner was gone); the old key goes in _cleanup_hBBS_cfg
                self._bbs_vars[dest_call] = dict(self._bbs_vars[k])
                self._set_tab_name(dest_call, k)
                del self._bbs_vars[k]
            self._set_homeBBS_cfg(dest_call, fwd_bbs_cfg)
        self._cleanup_hBBS_cfg()


    def _del_homeBBS_vars(self, cfg_key):
        if cfg_key in self._bbs_vars.keys():
            self._bbs_vars[cfg_key] = None
            del self._bbs_vars[cfg_key]

    def _select_new_tab(self):
        # self._tabctl.select(len(self._bbs_vars.keys()) - 1)
        last_tab_index = self._tabctl.index('end') - 1
        if last_tab_index >= 0:  # Sicherstellen, dass mindestens ein Tab existiert
            self._tabctl.select(last_tab_index)

    def _open_schedWin(self):
        ind = self._get_sel_tabKey()
        if ind:
            self._select_scheCfg(ind)
            if not self.schedule_win:
                PoPT_Set_Scheduler(self)

    def _select_scheCfg(self, pms_cfg_k: str):
        bbs_cfg = self._get_fwdBBS_cfg(pms_cfg_k)
        self.schedule_config = dict(bbs_cfg.get('scheduler_cfg', dict(getNew_schedule_config())))

    def _save_scheCfg(self, pms_cfg_k: str):
        bbs_cfg = self._get_fwdBBS_cfg(pms_cfg_k)
        bbs_cfg['scheduler_cfg'] = dict(self.schedule_config)
        # self._pms_cfg['fwd_bbs_cfg'][pms_cfg_k] = bbs_cfg
        self._set_homeBBS_cfg(pms_cfg_k, bbs_cfg)

    def _get_fwdBBS_cfg(self, pms_cfg_k: str):
        all_bbs_cfgs = dict(self._pms_cfg.get('fwd_bbs_cfg', {}))
        return dict(all_bbs_cfgs.get(pms_cfg_k, getNew_BBS_FWD_cfg()))

    def _set_homeBBS_cfg(self, pms_cfg_k: str, bbs_cfg: dict):
        if pms_cfg_k == 'NOCALL':
            return
        self._root_win.set_fwdBBS_cfg(pms_cfg_k, bbs_cfg)
        # self._pms_cfg['fwd_bbs_cfg'][pms_cfg_k] = dict(bbs_cfg)

    """
    def _del_NOCALL_homeBBS_cfg(self):
        if 'NOCALL' in self._pms_cfg.get('fwd_bbs_cfg', {}).keys():
            del self._pms_cfg['fwd_bbs_cfg']['NOCALL']
    """

    def _del_homeBBS_cfg(self, pms_cfg_k: str):
        self._root_win.del_fwdBBS_cfg(pms_cfg_k)
        """
        if pms_cfg_k in self._pms_cfg['fwd_bbs_cfg'].keys():
            self._pms_cfg['fwd_bbs_cfg'][pms_cfg_k] = None
            del self._pms_cfg['fwd_bbs_cfg'][pms_cfg_k]
        """

    def scheduler_config_save_task(self):
        """ Task fm PoPT-Scheduler_win"""
        ind = self._get_sel_tabKey()
        if ind:
            self._save_scheCfg(ind)

    def _select_hBBS_tab(self, event=None):
        ind = self._get_sel_tabKey()
        if ind:
            self._select_scheCfg(ind)

    def _get_sel_tabKey(self):
        try:
            return self._tabctl.tab(self._tabctl.select(), "text")
        except tk.TclError:
            return ''

    def _save_hBBS_tab(self):
        ind = self._get_sel_tabKey()
        if ind:
            self._save_notes = []
            if ind == 'NOCALL':
                self._set_NOCALL_tab()
            self._get_hBBS_data_fm_vars()
            for note in self._save_notes:
                self._root_win.sysMsg_to_monitor(note)

    def save_config(self):
        """
        if self._pms_cfg:
            # self._cleanup_hBBS_cfg()
            self._set_homeBBS_list()
            if self._bbs_obj:
                self._bbs_obj.set_pms_cfg(self._pms_cfg)
        """
        # BS0 F3: a new partner (tab NOCALL) with a call is taken also by the main save, not only by the
        # tab's own save button - before, it was dropped silently
        self._save_notes = []
        self._set_NOCALL_tab()
        self._get_hBBS_data_fm_vars()
        self.save_note = '; '.join(self._save_notes)
        return not self._save_notes


    def _cleanup_hBBS_cfg(self):
        if self._pms_cfg:
            if self._pms_cfg.get('fwd_bbs_cfg', {}).get('NOCALL', None):
                del self._pms_cfg['fwd_bbs_cfg']['NOCALL']
            for k in list(self._pms_cfg.get('fwd_bbs_cfg', {}).keys()):
                if k not in self._bbs_vars.keys():
                    self._del_homeBBS_cfg(k)
                    # del self._pms_cfg['fwd_bbs_cfg'][k]

    def destroy_win(self):
        self.destroy()
    """
    def _set_homeBBS_list(self):
        self._pms_cfg['home_bbs'] = list(self._pms_cfg.get('home_bbs_cfg', {}).keys())
    """