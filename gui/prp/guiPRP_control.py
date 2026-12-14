import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_status_icons import StatusFrame, STATE_ICON_DEF_COLOR_DISABLED
from prp.prp_remote import PRP_RM_RESP_LOGIN, PRP_RM_RESP_LOGOUT


class PRP_ControlFrame(ttk.Frame):
    def __init__(self, parent, main_gui, get_conn, frame_title='PRP',
                 state_provider=None, on_remote_states=None,
                 polling_fallback=False):
        super().__init__(parent)
        self._main_gui = main_gui
        self._get_conn = get_conn
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._state_provider = state_provider
        self._on_remote_states = on_remote_states
        self._polling_fallback = polling_fallback
        self._pending_cmd_since = None
        self._prp_cli_esc_var = tk.BooleanVar(self, value=True)

        self._init_status_frame()
        self._init_control_frame(frame_title)
        self.refresh(sync_vars=True)

    def _init_status_frame(self):
        status_frame = ttk.Frame(self, height=10)
        status_frame.pack(fill='x', anchor='w', padx=10)
        status_frm_cfg = {
            'horizontal': True,
            'icon_size': 10,
            'icon_pad': 5,
            'bg_color': '#313336',
            'icon_cfg': {
                'handshake': {
                    'icon_size': 12,
                    'state_cfg': {
                        'default_state': {'symbol': '⮔',
                                          'color': '#18e002',
                                          'color_disabled': STATE_ICON_DEF_COLOR_DISABLED,
                                          'blink_rate': 'alarm_0',
                                          'init_state': True,
                                          'invert_blink': False,
                                          'alarm_reset_behavior': 'restore'
                                          },
                        'init':          {'symbol': '⮔',
                                          'color': '#f0d402',
                                          'color_disabled': STATE_ICON_DEF_COLOR_DISABLED,
                                          'blink_rate': 'alarm_05',
                                          'init_state': True,
                                          'invert_blink': False,
                                          'alarm_reset_behavior': 'restore'
                                          },
                        'handshake_error': {'symbol': '⮔',
                                            'color': '#fa2020',
                                            'color_disabled': '#f0d402',
                                            'blink_rate': 'alarm_025',
                                            'init_state': True,
                                            'invert_blink': False,
                                            'alarm_reset_behavior': 'restore'
                                            },
                        'disco': {'symbol': '⮔', 'color': '#fa2020',
                                  'blink_rate': 'alarm_05',
                                  'init_state': True,
                                  'invert_blink': False,
                                  'alarm_reset_behavior': 'disable'
                                  }
                    }
                },
                'pending': {
                    'icon_size': 12,
                    'state_cfg': {
                        'default_state': {'symbol': '⭿',
                                          'color': '#03cefc',
                                          'blink_rate': 'alarm_025',
                                          'init_state': False,
                                          'invert_blink': True,
                                          'alarm_reset_behavior': 'disable'
                                          }
                    }
                },
                'monitor': {
                    'icon_size': 17,
                    'state_cfg': {
                        'default_state': {'symbol': '⎚', 'color': '#18e002',
                                          'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,
                                          'init_state': False}
                    }
                },
                'cli-esc': {
                    'icon_size': 12,
                    'state_cfg': {
                        'default_state': {'symbol': '⌨', 'color': '#18e002',
                                          'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,
                                          'init_state': False}
                    }
                },
                'login': {
                    'icon_size': 13,
                    'state_cfg': {
                        'default_state': {'symbol': '⚿', 'color': '#18e002',
                                          'blink_rate': 'alarm_025',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,
                                          'init_state': False},
                        'error': {'symbol': '⚿', 'color': '#fa2020',
                                  'blink_rate': 'alarm_025',
                                  'alarm_reset_behavior': 'restore',
                                  'invert_blink': True,
                                  'init_state': True}
                    }
                },
            }
        }
        self._status_frame = StatusFrame(status_frame, status_frame_cfg=status_frm_cfg)

    def _init_control_frame(self, frame_title):
        if frame_title:
            control_root = ttk.LabelFrame(self, text=frame_title)
        else:
            control_root = ttk.Frame(self)
        control_root.pack(padx=10, pady=10, anchor='w')

        button_f = ttk.Frame(control_root)
        button_f.pack(padx=5, pady=5)

        opt_f1 = ttk.Frame(button_f)
        btn_f1 = ttk.Frame(button_f)
        btn_f2 = ttk.Frame(button_f)
        opt_f1.pack(pady=5)
        btn_f1.pack(pady=5)
        btn_f2.pack(pady=5)

        cli_esc_f = ttk.Frame(opt_f1)
        cli_esc_f.pack(side='top', padx=10, pady=3, anchor='w', fill='x')
        ttk.Checkbutton(cli_esc_f,
                        text='CLI-ESC (send compressed):',
                        variable=self._prp_cli_esc_var).pack(side='left')

        self._start_btn = ttk.Button(
            btn_f1,
            text="Start",
            command=self._cmd_start_rem_mon,
            state='disabled'
        )
        self._update_btn = ttk.Button(
            btn_f1,
            text="Update",
            command=self._cmd_update_rem_states,
            state='disabled'
        )
        self._login_btn = ttk.Button(
            btn_f1,
            text="Login",
            command=self._cmd_login,
            state='disabled'
        )
        self._handshake_btn = ttk.Button(
            btn_f1,
            text="Handshake",
            command=self._cmd_manual_handshake,
            state='disabled'
        )
        self._start_btn.pack(side='left', padx=8)
        self._update_btn.pack(side='left', padx=8)
        self._login_btn.pack(side='left', padx=8)
        self._handshake_btn.pack(side='left', padx=8)

        self._stop_btn = ttk.Button(
            btn_f2,
            text="Stop",
            command=self._cmd_stop_rem_mon,
            state='disabled'
        )
        self._disco_btn = ttk.Button(
            btn_f2,
            text="Disconnect",
            command=self._cmd_disco,
            state='disabled'
        )
        self._logout_btn = ttk.Button(
            btn_f2,
            text="Logout",
            command=self._cmd_logout,
            state='disabled'
        )
        self._admin_btn = ttk.Button(
            btn_f2,
            text="Admin",
            command=self._cmd_open_admin,
            state='disabled'
        )
        self._stop_btn.pack(side='left', padx=8)
        self._disco_btn.pack(side='left', padx=8)
        self._logout_btn.pack(side='left', padx=8)
        self._admin_btn.pack(side='left', padx=8)

    def _get_prp(self):
        conn = self._get_conn()
        if hasattr(conn, 'prp'):
            return conn.prp
        return None

    def _get_prp_remote_stat_by_key(self, state_key: str):
        prp = self._get_prp()
        if hasattr(prp, 'get_rem_state_by_key'):
            return prp.get_rem_state_by_key(state_key)
        return None

    def _get_prp_remote_stats(self):
        prp = self._get_prp()
        if hasattr(prp, 'get_rem_states'):
            return prp.get_rem_states
        return None

    def _get_extra_state_updates(self):
        if self._state_provider is None:
            return {}
        state_updates = self._state_provider()
        if isinstance(state_updates, dict):
            return state_updates
        return {}

    def _mark_cmd_pending(self):
        self._pending_cmd_since = time.monotonic()

    def _cmd_start_rem_mon(self):
        self._cmd_update_rem_states(dict(gui_rem_mon=True))

    def _cmd_stop_rem_mon(self):
        self._cmd_update_rem_states(dict(gui_rem_mon=False))

    def _cmd_update_rem_states(self, state_cfg=None):
        if state_cfg is None:
            state_cfg = {}
        if not isinstance(state_cfg, dict):
            state_cfg = {}
        prp = self._get_prp()
        if not hasattr(prp, 'send_remote_state_update'):
            return
        state_cfg_to_send = self._get_prp_remote_stats()
        if state_cfg_to_send is None:
            logger.warning("PRP GUI: Keine Verbindung mehr zur Remote Station ?")
            return
        state_cfg_to_send.update(dict(cli_esc=self._prp_cli_esc_var.get()))
        state_cfg_to_send.update(self._get_extra_state_updates())
        state_cfg_to_send.update(state_cfg)
        if not prp.send_remote_state_update(state_cfg_to_send):
            return
        self._mark_cmd_pending()
        self._change_btn_states('cmd_send')
        if hasattr(prp, 'update_own_states'):
            prp.update_own_states(dict(cli_esc=self._prp_cli_esc_var.get()))

    def _cmd_disco(self):
        prp = self._get_prp()
        if hasattr(prp, 'cmd_disco'):
            prp.cmd_disco()
            self._mark_cmd_pending()
            self._change_btn_states('cmd_send')
            self._status_frame.set_icon_state_cfg('handshake', 'disco')
            self._status_frame.set_icon_alarm_state('handshake', True)

    def _cmd_login(self):
        prp = self._get_prp()
        if hasattr(prp, 'cmd_login_request'):
            prp.cmd_login_request()
            self._mark_cmd_pending()
            self._change_btn_states('cmd_login')

    def _cmd_logout(self):
        prp = self._get_prp()
        if hasattr(prp, 'cmd_logout'):
            prp.cmd_logout()
            self._mark_cmd_pending()
            self._change_btn_states('cmd_login')

    def _cmd_manual_handshake(self):
        prp = self._get_prp()
        if not hasattr(prp, 'manual_handshake'):
            return
        if bool(getattr(prp, 'is_handshake', False)):
            return
        if bool(getattr(prp, 'is_handshake_pending', False)):
            return
        if not prp.manual_handshake():
            return
        self._mark_cmd_pending()
        self._handshake_btn.configure(state='disabled')
        self._status_frame.set_icon_state_cfg('handshake', 'init')
        self._status_frame.set_icon_alarm_state('handshake', True)
        self._status_frame.set_icon_alarm_state('pending', True)

    def _cmd_open_admin(self):
        conn = self._get_conn()
        if conn is None or not getattr(conn, 'uid', ''):
            return
        self._main_gui.toplevel_manager.open_window('prp_admin')
        admin_win = self._main_gui.toplevel_manager.prp_admin_win
        if admin_win and hasattr(admin_win, '_on_conn_selected'):
            admin_win._conn_var.set(conn.uid)
            admin_win._on_conn_selected()

    def rx_response(self, response: str):
        self._pending_cmd_since = None
        self._change_btn_states(response)
        self._update_gui_vars_fm_rem_state(sync_vars=True)

    def refresh(self, sync_vars=False):
        prp = self._get_prp()
        if prp is None:
            self._change_btn_states('rsp_stop')
            self._status_frame.set_icon_alarm_state('pending', False)
            self._status_frame.set_icon_alarm_state('handshake', False)
            self._status_frame.set_icon_state_cfg('handshake', 'disco')
            self._status_frame.set_icon_state('handshake', True)
            self._status_frame.set_icon_state('monitor', False)
            self._status_frame.set_icon_state('cli-esc', False)
            self._status_frame.set_icon_state('login', False)
            return False
        self._change_btn_states()
        self._update_gui_vars_fm_rem_state(sync_vars=sync_vars)
        return True

    def _change_btn_states(self, opt=''):
        prp = self._get_prp()
        if opt == 'cmd_send' or prp is None:
            self._start_btn.configure(state='disabled')
            self._stop_btn.configure(state='disabled')
            self._update_btn.configure(state='disabled')
            self._disco_btn.configure(state='disabled')
            self._login_btn.configure(state='disabled')
            self._logout_btn.configure(state='disabled')
            self._admin_btn.configure(state='disabled')
            self._handshake_btn.configure(state='disabled')
            if prp is not None:
                self._status_frame.set_icon_alarm_state('pending', True)
            else:
                self._status_frame.set_icon_alarm_state('pending', False)
            return

        if opt == 'cmd_login':
            self._login_btn.configure(state='disabled')
            self._logout_btn.configure(state='disabled')
            self._handshake_btn.configure(state='disabled')
            self._status_frame.set_icon_state_cfg('login', 'default_state')
            self._status_frame.set_icon_alarm_state('login', True)
            self._status_frame.set_icon_alarm_state('pending', True)
            return
        elif opt == PRP_RM_RESP_LOGIN:
            login_btn_state = 'disabled'
            logout_btn_state = 'disabled'
            if self._get_prp_remote_stat_by_key('login_ok'):
                logout_btn_state = 'normal'
                self._status_frame.set_icon_alarm_state('login', False)
                self._status_frame.set_icon_state('login', True)
            else:
                self._status_frame.set_icon_state_cfg('login', 'error')
                self._status_frame.set_icon_alarm_state('login', True)
                login_btn_state = 'normal'
            self._status_frame.set_icon_alarm_state('pending', False)
            self._login_btn.configure(state=login_btn_state)
            self._logout_btn.configure(state=logout_btn_state)
            return
        elif opt == PRP_RM_RESP_LOGOUT:
            self._login_btn.configure(state='normal')
            self._logout_btn.configure(state='disabled')
            self._status_frame.set_icon_alarm_state('login', False)
            self._status_frame.set_icon_state('login', False)
            self._status_frame.set_icon_alarm_state('pending', False)
            return

        self._status_frame.set_icon_alarm_state('pending', False)
        start_btn_state = 'disabled'
        stop_btn_state = 'disabled'
        update_btn_state = 'normal'
        disco_btn_state = 'normal'
        login_btn_state = 'disabled'
        logout_btn_state = 'disabled'
        admin_btn_state = 'normal'
        handshake_btn_state = 'disabled'

        if bool(getattr(prp, 'is_handshake_pending', False)):
            self._start_btn.configure(state='disabled')
            self._stop_btn.configure(state='disabled')
            self._update_btn.configure(state='disabled')
            self._disco_btn.configure(state='disabled')
            self._login_btn.configure(state='disabled')
            self._logout_btn.configure(state='disabled')
            self._admin_btn.configure(state='disabled')
            self._handshake_btn.configure(state='disabled')
            return

        if self._get_prp_remote_stat_by_key('login_ok'):
            logout_btn_state = 'normal'
        else:
            login_btn_state = 'normal'

        if self._get_prp_remote_stat_by_key('gui_rem_mon'):
            stop_btn_state = 'normal'
        else:
            start_btn_state = 'normal'

        if (not bool(getattr(prp, 'is_handshake', False)) and
                not bool(getattr(prp, 'is_handshake_pending', False))):
            handshake_btn_state = 'normal'

        self._start_btn.configure(state=start_btn_state)
        self._stop_btn.configure(state=stop_btn_state)
        self._update_btn.configure(state=update_btn_state)
        self._disco_btn.configure(state=disco_btn_state)
        self._login_btn.configure(state=login_btn_state)
        self._logout_btn.configure(state=logout_btn_state)
        self._admin_btn.configure(state=admin_btn_state)
        self._handshake_btn.configure(state=handshake_btn_state)

    def _update_gui_vars_fm_rem_state(self, sync_vars=True):
        remote_states = self._get_prp_remote_stats()
        prp = self._get_prp()

        self._status_frame.set_icon_alarm_state('pending', False)
        if hasattr(prp, 'is_handshake') and hasattr(prp, 'is_handshake_pending'):
            handshake_stat = prp.is_handshake
            handshake_pending = prp.is_handshake_pending

            if handshake_pending is None:
                self._status_frame.set_icon_state_cfg('handshake', 'handshake_error')
                self._status_frame.set_icon_alarm_state('handshake', True)
                self._status_frame.set_icon_state('cli-esc', False)
                self._status_frame.set_icon_state('monitor', False)
                self._status_frame.set_icon_state('login', False)
                return

            if not handshake_stat or handshake_pending:
                self._status_frame.set_icon_state_cfg('handshake', 'init')
                self._status_frame.set_icon_alarm_state('handshake', True)
                self._status_frame.set_icon_state('cli-esc', False)
                self._status_frame.set_icon_state('monitor', False)
                self._status_frame.set_icon_state('login', False)
                return

            if handshake_stat:
                self._status_frame.set_icon_state_cfg('handshake', 'default_state')
                self._status_frame.set_icon_alarm_state('handshake', False)
                remote_states = remote_states or {}
                cli_esc_active = remote_states.get('cli_esc', False)
                self._status_frame.set_icon_state('cli-esc', cli_esc_active)
                mon_active = remote_states.get('gui_rem_mon', False)
                self._status_frame.set_icon_state('monitor', mon_active)
                login_ok = remote_states.get('login_ok', False)
                self._status_frame.set_icon_state('login', login_ok)
                if sync_vars:
                    self._prp_cli_esc_var.set(remote_states.get('cli_esc', False))
                    if self._on_remote_states is not None:
                        self._on_remote_states(remote_states)
                return

        self._change_btn_states('rsp_stop')
        self._status_frame.set_icon_alarm_state('pending', False)
        self._status_frame.set_icon_alarm_state('handshake', False)
        self._status_frame.set_icon_state_cfg('handshake', 'disco')
        self._status_frame.set_icon_state('handshake', True)
        self._status_frame.set_icon_state('monitor', False)
        self._status_frame.set_icon_state('cli-esc', False)
        self._status_frame.set_icon_state('login', False)

    def tasker(self):
        self._status_frame.tasker()
        if self._pending_cmd_since is not None:
            if (self._polling_fallback and
                    time.monotonic() - self._pending_cmd_since >= 2.0):
                self._pending_cmd_since = None
                self.refresh(sync_vars=False)
            return True
        self.refresh(sync_vars=False)
        return True
