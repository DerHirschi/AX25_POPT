import time
import tkinter as tk

from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer
from fnc.str_fnc import get_strTab
from gui.guiMain.service_states import SERVICES, SERVICE_TIPS, router_health, router_tip, service_states, \
    security_level, web_problems
from gui.routing.common import Tooltip
from gui.gui_classes.guiCL_status_icons import STATE_ICON_DEF_COLOR_DISABLED, STAT_FRAME_DEF_STAT_KEY, \
    STAT_FRAME_DEF_VAL_NO_ALARM, StatusFrame

STATUS_FRM_CFG = {
            'horizontal': True,
            'icon_size': 10,
            'icon_pad': 3,
            'bg_color': '#313336',
            'icon_cfg': {
                'diesel': {
                    'icon_size': 12,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '➿',
                                          'color': 'orange',
                                          'color_disabled': STATE_ICON_DEF_COLOR_DISABLED,

                                          'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                          'init_state': True,
                                          'invert_blink': False,

                                          'alarm_reset_behavior': 'restore'
                                          },

                    }
                },
                'conn_block': {
                    'icon_size': 13,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⛝',
                                          'color': '#fa2020',
                                          'blink_rate': 'alarm_025',
                                          'init_state': False,
                                          'invert_blink': True,
                                          'alarm_reset_behavior': 'restore'
                                          },

                    }
                },
                'dx_alarm': {
                    'icon_size': 14,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⊛',
                                                  'color': '#18e002',
                                                  'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': True,

                                          'init_state': False},

                    }
                },
                'tracer': {
                    'icon_size': 11,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '☈',
                                          'color': '#f0d402',
                                          'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,

                                          'init_state': False},
                        'at_active': {'symbol': '☈',
                                          'color': '#18e002',
                                          'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,

                                          'init_state': False},
                        #'alarm': {'symbol': '☈',
                        #                  'color': '#03cefc',
                        #                  'blink_rate': 'alarm_05',
                        #                  'alarm_reset_behavior': 'restore',
                        #                  'invert_blink': False,
                        #                  'init_state': True},
                    }
                },
                'beacon': {
                    'icon_size': 9,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⨀',
                                          'color': '#18e002',
                                          'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,

                                          'init_state': False},

                    }
                },
                'rx_echo': {
                    'icon_size': 14,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⤨',
                                          'color': '#18e002',
                                          'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,

                                          'init_state': False},

                    }
                },
                'bbs_fwd': {
                    'icon_size': 15,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '✉⇄',
                                          'color': '#18e002',
                                          'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': False,

                                          'init_state': False},

                    }
                },
                'new_mail': {
                    'icon_size': 15,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '✉',
                                          'color': '#18e002',
                                          'blink_rate': 'alarm_1',
                                          'alarm_reset_behavior': 'disable',
                                          'invert_blink': True,

                                          'init_state': False},

                    }
                },
                'new_aprs_mail': {
                    'icon_size': 15,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': 'Ⓐ✉',
                                          'color': '#18e002',
                                          'blink_rate': 'alarm_1',
                                          'alarm_reset_behavior': 'disable',
                                          'invert_blink': False,

                                          'init_state': False},

                    }
                },
                'bell': {
                    'icon_size': 11,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '☎',
                                          'color': '#18e002',
                                          'blink_rate': 'alarm_05',
                                          'alarm_reset_behavior': 'restore',
                                          'invert_blink': True,

                                          'init_state': False},


                    }
                },
                # PRIO 36: services, on/off from gui/guiMain/service_states.py; a click opens their window
                'security': {
                    'icon_size': 12,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '◐',
                                                  'color': '#18e002',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
                        # SECURITY>GUI-8: open notices (sec.state() level warn / alarm)
                        'warn': {'symbol': '◐',
                                 'color': 'orange',
                                 'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                 'alarm_reset_behavior': 'restore',
                                 'invert_blink': False,
                                 'init_state': True},
                        'alarm': {'symbol': '◐',
                                  'color': '#fa2020',
                                  'blink_rate': 'alarm_05',
                                  'alarm_reset_behavior': 'restore',
                                  'invert_blink': True,
                                  'init_state': True},
                    }
                },
                'router': {
                    'icon_size': 13,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⋈',
                                                  'color': '#18e002',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
                        # NETROM>GUI-14: routing on, but a problem code (worker stopped, no / lost links)
                        'warn': {'symbol': '⋈',
                                 'color': 'yellow',
                                 'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                 'alarm_reset_behavior': 'restore',
                                 'invert_blink': False,
                                 'init_state': True},
                    }
                },
                'web': {
                    'icon_size': 13,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⌂',
                                                  'color': '#18e002',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
                    }
                },
            }
        }

class AlarmIconFrame(tk.Frame):
    def __init__(self, root, main_gui):
        tk.Frame.__init__(self, root, bg='#313336')
        self.pack(fill='x', expand=False)
        self._popt_handler     = main_gui.get_PH_mainGUI()
        self._toplevel_manager = main_gui.toplevel_manager
        # =============================
        # New Frame
        new_frame = tk.Frame(self, bg='#313336', height=12)
        new_frame.pack(fill='x', pady=5, expand=False)

        # =============================
        # Status  Frame
        self._status_frame = StatusFrame(new_frame, status_frame_cfg=STATUS_FRM_CFG)
        # =============================
        # Bindings
        icon_tab = self._status_frame.icon_tab
        icon_tab['conn_block'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_BlockList_win())
        icon_tab['dx_alarm'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_MH_win())
        icon_tab['tracer'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_MH_win())
        icon_tab['bbs_fwd'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_window('pms_fwq_q'))
        icon_tab['new_mail'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_window('pms_msg_center'))
        icon_tab['new_aprs_mail'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_window('aprs_msg'))
        # PRIO 36: service icons
        openers = {'security': self.open_security,
                   'router':   self._toplevel_manager.open_RoutingTab_win,
                   'web':      self.open_web_settings}
        self._tips = {}
        for name in SERVICES:
            icon_tab[name].icon.bind('<Button-1>', lambda event, fnc=openers[name]: fnc())
            self._tips[name] = Tooltip(icon_tab[name].icon, self._tr(SERVICE_TIPS[name]))
        self._service_state = {}
        self._sec_level = None          # (level, open notices) last shown
        self._router_health = None      # (level, links up, links total, problem) last shown
        self._web_problems = {}         # web areas on but not running -> reason (tooltip)

        ##############################
        # States
        self._glb_port_blocking     = False
        self._autoTracer_state      = False
        self._Tracer_state          = False
        self._fwd_alarm_state       = False
        self._aprsMail_alarm_state  = False

        ##############################
        # Alarm Reset Tasker
        self._alar_reset_tasks = ListBuffer()
        # tasker 0,5 Sek
        self._flip05 = False

    def statusbar_tasker(self):
        self._status_frame.tasker()
        self._alarm_reset_task()
        if self._flip05:
            self._TracerIcon_tasker()
        else:
            self.service_icons_tasker()
        self._flip05 = not self._flip05

    @staticmethod
    def _tr(key: str) -> str:
        return get_strTab(key, POPT_CFG.get_guiCFG_language())

    def service_icons_tasker(self):
        """ PRIO 36: security / router / web icons on or off (cheap reads, every second) """
        states = service_states(self._popt_handler)
        active = states['web']
        if self._service_state.get('web') != active:
            self._service_state['web'] = active
            self._status_frame.set_icon_state('web', active)
        self._service_state['security'] = states['security']
        try:
            health = router_health(self._popt_handler)
        except Exception:       # the icon must never break the tasker
            health = {'level': 'off'}
        self._service_state['router'] = health.get('level') != 'off'
        self.show_router_health(health)
        self._show_web_problems(web_problems())
        try:
            level = security_level(self._popt_handler)
        except Exception:
            level = ('off', 0)
        self.show_security_level(*level)

    def show_router_health(self, health: dict):
        """ NETROM>GUI-14: grey off, green ok, yellow with a problem code; tooltip with links and the problem.
        Tk calls only when something changed. """
        key = (health.get('level'), health.get('links_up'), health.get('links_total'), health.get('problem'))
        if self._router_health == key:
            return
        old_level = self._router_health[0] if self._router_health else None
        self._router_health = key
        level = key[0]
        frame = self._status_frame
        if level != old_level:
            frame.set_icon_state_cfg('router', 'warn' if level == 'warn' else STAT_FRAME_DEF_STAT_KEY)
            frame.set_icon_state('router', level != 'off')
        self._tips['router'].set_text(router_tip(health, self._tr))

    def _show_web_problems(self, problems: dict):
        """ KOORDINATION>WEB-7: why a switched-on web area does not run, in the icon's tooltip. """
        if self._web_problems == problems:
            return
        self._web_problems = problems
        tip = self._tr(SERVICE_TIPS['web'])
        for area in sorted(problems):
            tip += '\n' + self._tr('svc_icon_web_problem').format(area, problems[area])
        self._tips['web'].set_text(tip)

    def show_security_level(self, level: str, notices: int):
        """ SECURITY>GUI-8: grey off, green ok, orange warn (open notices), red blinking alarm. Tk calls only
        when level or count change. """
        if self._sec_level == (level, notices):
            return
        self._sec_level = (level, notices)
        frame = self._status_frame
        frame.set_icon_alarm_state('security', False)
        frame.set_icon_state_cfg('security', level if level in ('warn', 'alarm') else STAT_FRAME_DEF_STAT_KEY)
        frame.set_icon_state('security', level != 'off')
        if level == 'alarm':
            frame.set_icon_alarm_state('security', True)
        tip = self._tr(SERVICE_TIPS['security'])
        if notices:
            tip += '\n' + self._tr('svc_icon_notices').format(notices)
        self._tips['security'].set_text(tip)

    def open_security(self):
        """ security window; on the 'notices' tab when there are open notices (SECURITY>GUI-8) """
        level, notices = self._sec_level or ('off', 0)
        self._toplevel_manager.open_security_win('notices' if notices else '')

    def open_web_settings(self):
        """ settings window on its 'Web' tab """
        manager = self._toplevel_manager
        manager.open_settings_window('all_sett')
        for win in manager.get_settings_windows():
            if hasattr(win, 'show_tab'):
                win.show_tab('web_settings')

    ###################################
    # Alarm Reset
    def _alarm_reset_task(self):
        if self._alar_reset_tasks.is_empty:
            return
        reset_tasks = self._alar_reset_tasks.buffer_get
        now = time.time()
        for name, timer in reset_tasks:
            if now >= timer:
                self._status_frame.set_icon_alarm_state(name, False)
                self._alar_reset_tasks.buffer_remove((name, timer))

    def _add_alarm_reset(self, icon_name: str, timer_sec: int):
        reset_tasks = self._alar_reset_tasks.buffer_get
        for name, timer in reset_tasks:
            if name == icon_name:
                return
        self._alar_reset_tasks.buffer_write(
            (icon_name, time.time() + timer_sec)
        )


    ###################################
    #
    def set_PortBlocking(self, set_on=True):
        if self._glb_port_blocking == set_on:
            return
        self._status_frame.set_icon_state('conn_block', set_on)
        self._glb_port_blocking = set_on

    def set_PortBlocking_warning(self):
        if self._glb_port_blocking:
            return
        self._status_frame.set_icon_alarm_state('conn_block', True)
        self._add_alarm_reset('conn_block', 3)

    def set_dxAlarm(self, alarm_set=True):
        self._status_frame.set_icon_alarm_state('dx_alarm', alarm_set)

    def set_dxAlarm_active(self, alarm_set=True):
        self.set_dxAlarm(False)
        self._status_frame.set_icon_state('dx_alarm', alarm_set)

    def set_Bell_alarm(self, alarm_set=True):
        self._status_frame.set_icon_alarm_state('bell', alarm_set)

    def set_Bell_active(self, alarm_set=True):
        self._status_frame.set_icon_state('bell', alarm_set)

    def set_aprsMail_alarm(self, alarm_set=True):
        if self._aprsMail_alarm_state == alarm_set:
            return
        self._status_frame.set_icon_alarm_state('new_aprs_mail', alarm_set)
        self._aprsMail_alarm_state = alarm_set

    def set_pmsMailAlarm(self, alarm_set=True):
        self._status_frame.set_icon_alarm_state('new_mail', alarm_set)

    def set_diesel(self, alarm_set=True):
        self._status_frame.set_icon_state('diesel', alarm_set)

    def set_pms_fwd_alarm(self, alarm_set=True):
        if self._fwd_alarm_state == alarm_set:
            return
        self._status_frame.set_icon_state('bbs_fwd', alarm_set)
        self._fwd_alarm_state = alarm_set

    def set_beacon_icon(self, alarm_set=True):
        self._status_frame.set_icon_state('beacon', alarm_set)

    def set_rxEcho_icon(self, alarm_set=True):
        self._status_frame.set_icon_state('rx_echo', alarm_set)

    def set_tracerAlarm(self, alarm_set=True):
        # self._status_frame.set_icon_state_cfg('tracer', 'alarm')
        self._status_frame.set_icon_alarm_state('tracer', alarm_set)

    def set_autoTracer(self, set_val=True):
        if self._autoTracer_state == set_val:
            return
        self._status_frame.set_icon_state_cfg('tracer', 'at_active')
        self._status_frame.set_icon_state('tracer', set_val)
        self._autoTracer_state = set_val
        if set_val:
            self._Tracer_state     = not set_val

    def set_Tracer(self, set_val=True):
        if self._Tracer_state == set_val:
            return
        self._status_frame.set_icon_state_cfg('tracer', STAT_FRAME_DEF_STAT_KEY)
        self._status_frame.set_icon_state('tracer', set_val)
        self._Tracer_state = set_val
        if set_val:
            self._autoTracer_state     = not set_val

    def _TracerIcon_tasker(self):
        """  """
        tracer  = self._popt_handler.get_aprs_ais()
        if not tracer:
            self.set_Tracer(False)
            return
        at_active = tracer.tracer_auto_tracer_get_active()
        t_active  = tracer.tracer_tracer_get_active()
        if not t_active and not at_active:
            self.set_Tracer(False)
            self.set_autoTracer(False)
            return

        if not at_active and t_active:
            self.set_Tracer(True)
            return
        if at_active:
            self.set_autoTracer(True)

        return
