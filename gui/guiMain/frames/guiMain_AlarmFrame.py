import importlib.util
import time
import tkinter as tk
from collections.abc import Mapping
from types import SimpleNamespace

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer
from fnc.str_fnc import get_strTab
from gui.guiMain.init_indicator import InitIndicator
from gui.guiMain.service_states import RGUI_POLL_S, rgui_change_msg, rgui_level, rgui_of, rgui_tip
from gui.guiMain.service_states import SERVICES, SERVICE_TIPS, router_health_of, router_tip, security_of, \
    web_active, web_problems, web_running, web_tip
from gui.guiMain.incoming_mode import icon_unknown, tip_key
from gui.guiMain.ui_access import core_call, core_query, core_query_async, snapshot
from gui.routing.common import Tooltip
from gui.gui_classes.guiCL_status_icons import STATE_ICON_DEF_COLOR_DISABLED, STAT_FRAME_DEF_STAT_KEY, \
    STAT_FRAME_DEF_VAL_NO_ALARM, StatusFrame
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

# PRIO 53 DX mode line in the bar: bright on the dark bar, bold; the text carries the meaning
DX_BG = '#313336'
DX_FG = '#ffd24d'
DX_FONT = ('Helvetica', 9, 'bold')
ACT_FG = '#c8c8c8'                  # N131 M4 c: the sign ⧉ is neutral (no alarm colour): it says, it does not warn
ACT_FONT = ('Helvetica', 9)
REMOTE_FG = '#e6e6e6'               # GUI-286: the remote login entry, neutral (red only while disconnected)
ACT_PLAN_S = 10.0                   # sched.plan asked this often at most, and only while 'auto' is hidden

STATUS_FRM_CFG = {
            'horizontal': True,
            'icon_size': 10,
            'icon_pad': 3,
            'icon_label_opts': {'pady': 0, 'bd': 0},       # user 22.12. (GUI-101): less border above/below
            'bg_color': '#313336',
            'icon_cfg': {
                'diesel': {
                    'icon_size': 12,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '∞',  # GUI-310: U+221E (U+27BF: an arrow in mono fonts)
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
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⊘',  # GUI-310 (U+26DD: no glyph on Pi OS, macOS, Win)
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
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': 'A✉',  # GUI-310 (U+24B6: no glyph on Pi OS)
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
                # GUI-103 / SECURITY>GUI-18: remote control locked for all connections (red while locked)
                'remote_lock': {
                    'icon_size': 12,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⊠',  # GUI-310 (U+26BF: no glyph on Pi OS, macOS, Win)
                                                  'color': '#fa2020',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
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
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '☁',      # user 22.12. (GUI-117): U+2601, BMP
                                                  'color': '#18e002',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
                    }
                },
                # PRIO 173 / GUI-287 (user): grey = access off, green = listener on, orange = a remote GUI is
                # logged in (U+2328, BMP); the same colours as the security icon
                'rgui': {
                    'icon_size': 13,
                    'state_cfg': {
                        STAT_FRAME_DEF_STAT_KEY: {'symbol': '⌨',
                                                  'color': '#18e002',
                                                  'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                                  'alarm_reset_behavior': 'restore',
                                                  'invert_blink': False,
                                                  'init_state': False},
                        'busy': {'symbol': '⌨',
                                 'color': 'orange',
                                 'blink_rate': STAT_FRAME_DEF_VAL_NO_ALARM,
                                 'alarm_reset_behavior': 'restore',
                                 'invert_blink': False,
                                 'init_state': False},
                    }
                },
            }
        }

def dx_status_of(state):
    """ S2: the snapshot dx_state as the DX mode's status() the alarm bar texts read (automation.dx_mode_view):
    since/end are epoch; None when there is no DX mode """
    if not state or not state.get('available'):
        return None
    st = {'ports': list(state.get('ports') or ()), 'by': state.get('by', ''), 'since': state.get('since') or 0,
          'until': state.get('end') or 0, 'tail_until': 0}
    return SimpleNamespace(status=lambda: dict(st))


ROUTER_RETRY_S = 10.0       # routing.health refused or not answered: asked again after this


class AlarmIconFrame(tk.Frame):
    def __init__(self, root, main_gui):
        tk.Frame.__init__(self, root, bg='#313336')
        self.pack(fill='x', expand=False)
        self._main_gui         = main_gui
        self._toplevel_manager = main_gui.toplevel_manager
        # =============================
        # New Frame
        new_frame = tk.Frame(self, bg='#313336', height=12)
        new_frame.pack(fill='x', pady=1, expand=False)       # user 22.12. (GUI-101): was 5, icon size unchanged

        # =============================
        # Status  Frame
        self._status_frame = StatusFrame(new_frame, status_frame_cfg=STATUS_FRM_CFG)
        self._build_dx(new_frame)
        self._build_activity(new_frame)
        self._build_remote(new_frame)
        # =============================
        # Bindings
        icon_tab = self._status_frame.icon_tab
        icon_tab['conn_block'].icon.bind(
            '<Button-1>', lambda event: self._toplevel_manager.open_BlockList_win())
        # R43: the global incoming mode of the security center as a sentence (the click opens its tab)
        self._incoming_mode = 'allow'
        Tooltip(icon_tab['conn_block'].icon, self._conn_block_tip)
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
        icon_tab['remote_lock'].icon.bind('<Button-1>', lambda event: self.open_security())
        self._tips['remote_lock'] = Tooltip(icon_tab['remote_lock'].icon, '')
        self._remote_lock = None        # (locked, by, since, error) last shown
        self._service_state = {}
        self._sec_level = None          # (level, open notices) last shown
        self._router_health = None      # (level, links up, links total, problem) last shown
        self._web_problems = None       # (problems, running areas) shown in the tooltip (WEB-7, C13)
        self._init_rgui(icon_tab['rgui'].icon)

        ##############################
        # States
        self._glb_port_blocking     = False
        self._autoTracer_state      = False
        self._Tracer_state          = False
        self._fwd_alarm_state       = False
        self._aprsMail_alarm_state  = False
        # init symbol ('diesel'): counted, off with a delay (user 22.12., GUI-117); the start is the first init
        self.init_indicator         = InitIndicator()
        self.init_indicator.begin()
        self._init_shown            = True

        ##############################
        # Alarm Reset Tasker
        self._alar_reset_tasks = ListBuffer()
        # tasker 0,5 Sek
        self._flip05 = False

    # ============================= GUI-286: the remote GUI's login at the right of the bar
    def _build_remote(self, row):
        """ GUI-286 (user 29.12.): '⇄ MD2ABC admin' of the remote GUI (gui/remote_connect/remote_link.py) at the
        right of the bar - it stood in the QSO status bar before. Packed only in a remote GUI (show_remote): the
        local window keeps its bar as it is. Content, tooltip and click as there, red while disconnected. Too
        narrow for one row: it takes a second row of the bar instead of being cut """
        self._remote_row = row
        self._remote_row2 = tk.Frame(self, bg=DX_BG)
        self._remote_full, self._remote_click = '', None
        self.remote_label = tk.Label(self, text='', bg=DX_BG, fg=REMOTE_FG, font=ACT_FONT, cursor='hand2',
                                     padx=4, pady=0, bd=0)
        self.remote_label.bind('<Button-1>', self._on_remote_click)
        Tooltip(self.remote_label, lambda: self._remote_full)
        self.bind('<Configure>', lambda _e: self._fit_remote(), add='+')

    @property
    def remote_wrapped(self) -> bool:
        return self.remote_label.winfo_manager() == 'pack' and \
            str(self.remote_label.pack_info().get('in')) == str(self._remote_row2)

    def show_remote(self, short: str, full: str = '', alarm: bool = False, on_click=None):
        """ R71 / GUI-286: the short entry of the remote connection; alarm = disconnected (read only): red, so the
            window is marked clearly. short '' takes it away (local GUI: never shown) """
        self._remote_full, self._remote_click = full, on_click
        label = self.remote_label
        if not short:
            if label.winfo_manager():
                label.pack_forget()
            self._remote_row2.pack_forget()
            return
        fg, bg = ('white', 'firebrick') if alarm else (REMOTE_FG, DX_BG)
        label.configure(text=short, fg=fg, bg=bg)
        if not label.winfo_manager():
            self._pack_remote_in(self._remote_row)
        self.after_idle(self._fit_remote)           # with the sizes of the new text

    def _pack_remote_in(self, row):
        """ at the very right of the row (first in its packing order) """
        label = self.remote_label
        others = [w for w in row.pack_slaves() if w is not label]
        opts = dict(before=others[0]) if others else {}
        label.pack(in_=row, side='right', padx=(6, 2), **opts)

    def _row_need(self, row, extra=None) -> int:
        need = 0
        for widget in list(row.pack_slaves()) + ([extra] if extra is not None else []):
            pad = widget.pack_info().get('padx', 0) if widget.winfo_manager() == 'pack' else (6, 2)
            pad = sum(int(p) for p in pad) if isinstance(pad, (tuple, list)) else 2 * int(pad or 0)
            need += widget.winfo_reqwidth() + pad
        return need

    def _fit_remote(self):
        """ one row while the entry fits beside the icons, else the second row (and back when it fits again) """
        label = self.remote_label
        try:
            if not label.winfo_manager():
                return
            width = self._remote_row.winfo_width()
            if width <= 1:
                return                  # not mapped yet: the next <Configure> decides
            if not self.remote_wrapped:
                if self._row_need(self._remote_row) > width:
                    label.pack_forget()
                    self._remote_row2.pack(fill='x', after=self._remote_row)
                    self._pack_remote_in(self._remote_row2)
            elif self._row_need(self._remote_row, extra=label) <= width:
                label.pack_forget()
                self._remote_row2.pack_forget()
                self._pack_remote_in(self._remote_row)
        except tk.TclError as ex:
            logger.debug(f'Alarm bar: remote entry: {type(ex).__name__}')

    def _on_remote_click(self, _event=None):
        if callable(self._remote_click):
            self._remote_click()

    # ============================= N131 M4 c: hidden but active (sign ⧉ with its list)
    def _build_activity(self, parent):
        """ '⧉ 2' at the right of the bar, packed only while a hidden module is active (gui/module_activity);
        the click opens the list (gui/guiMain/module_activity_list.py) """
        self._act_items = []
        self._act_plan = None           # 'entries' of sched.plan, None: not known (no planner line then)
        self._act_plan_next = 0.0
        self._act_plan_ticket = 0
        self._act_win = None
        self._act_sign = tk.Label(parent, text='', bg=DX_BG, fg=ACT_FG, font=ACT_FONT, cursor='hand2',
                                  padx=4, pady=0, bd=0)
        self._act_sign.bind('<Button-1>', lambda _e: self.open_activity_list())
        Tooltip(self._act_sign, self._act_tip)
        self._act_before = self._dx_before        # in the same row as the DX line, at the right

    def _act_tip(self) -> str:
        from gui import module_activity
        return self._tr('act_sign_tip').format(len(module_activity.modules_active(self._act_items)))

    def _modules_cfg(self):
        utils = getattr(getattr(self, '_main_gui', None), '_guiUtils', None)
        fnc = getattr(utils, 'modules_cfg', None)
        if callable(fnc):
            return fnc()
        from gui.guiMain.module_hint import modules_cfg
        return modules_cfg()

    def activity_tasker(self):
        """ every second: what runs for the hidden modules (alarm icons, sched.plan); the sign and an open list
        follow. Reads only what the bar knows; sched.plan over query_async, never waiting """
        from gui import gui_modules, module_activity
        try:
            cfg = self._modules_cfg()
        except Exception:               # noqa: BLE001 - an unreadable config shows everything: nothing hidden
            cfg = None
        self._ask_plan(cfg is not None and module_activity.PLAN_MODULE not in gui_modules.modules_on(cfg))
        items = module_activity.activity(module_activity.icon_states_of(self._status_frame), self._act_plan,
                                         cfg) if cfg is not None else []
        self.show_activity(items)

    def show_activity(self, items):
        from gui import module_activity
        items = list(items or ())
        if items == self._act_items:
            return
        self._act_items = items
        count = len(module_activity.modules_active(items))
        if count:
            self._act_sign.configure(text=f'⧉ {count}')
            if self._act_sign.winfo_manager() != 'pack':
                opts = dict(before=self._act_before) if self._act_before is not None else {}
                self._act_sign.pack(side='right', padx=(6, 2), **opts)
        else:
            self._act_sign.pack_forget()
        if self._act_win is not None:
            self._act_win.show(items)

    def open_activity_list(self):
        from gui.guiMain.module_activity_list import ActivityList
        if self._act_win is not None:
            try:
                self._act_win.lift()
                return
            except tk.TclError:
                self._act_win = None
        self._act_win = ActivityList(self._main_gui, self._act_items, on_close=self._activity_list_closed)

    def _activity_list_closed(self, win):
        if self._act_win is win:
            self._act_win = None

    def _ask_plan(self, wanted: bool):
        """ sched.plan (operator, local only) every ACT_PLAN_S at most while 'auto' is hidden - never
        sched.history (DEV-Plan-Wizard); no answer: the planner line is left out """
        if not wanted:
            self._act_plan = None
            return
        now = time.monotonic()
        if self._act_plan_ticket or now < self._act_plan_next:
            return
        self._act_plan_next = now + ACT_PLAN_S
        from gui.guiMain.ui_access import core_query_async
        self._act_plan_ticket = core_query_async(getattr(self, '_main_gui', None), 'sched.plan', self._plan_came)

    def _plan_came(self, ok, _error, value):
        self._act_plan_ticket = 0
        entries = value.get('entries') if ok and isinstance(value, Mapping) else None
        self._act_plan = [dict(e) for e in entries if isinstance(e, Mapping)] if entries is not None else None

    # ============================= PRIO 53 DX mode (view and window: DEV-Plan-Automation)
    def _build_dx(self, parent):
        """ 'DX bis 23:45' + end button at the right of the bar, packed only while the mode is on: the bar keeps
        its height (labels, no ttk button). The text says it, not only the colour. """
        self._dx_view = None
        self._dx = None
        self._dx_shown = ''
        try:
            if importlib.util.find_spec('automation.dx_mode_view') is not None:
                import automation.dx_mode_view as dx_mode_view
                self._dx_view = dx_mode_view
        except (ImportError, ValueError):
            self._dx_view = None
        self._dx_frame = tk.Frame(parent, bg=DX_BG)
        self._dx_label = tk.Label(self._dx_frame, text='', bg=DX_BG, fg=DX_FG, font=DX_FONT, cursor='hand2',
                                  padx=4, pady=0, bd=0)
        self._dx_label.pack(side='left')
        self._dx_end = tk.Label(self._dx_frame, text='✕', bg=DX_BG, fg=DX_FG, font=DX_FONT, cursor='hand2',
                                padx=4, pady=0, bd=0)
        self._dx_end.pack(side='left')
        self._dx_label.bind('<Button-1>', lambda _e: self._toplevel_manager.open_window('dx_mode'))
        self._dx_end.bind('<Button-1>', lambda _e: self.dx_end())
        self._dx_tip = Tooltip(self._dx_label, self._dx_tip_text)
        Tooltip(self._dx_end, lambda: self._tr('dxm_end_tip'))
        # in front of the status icons in the packing order: it takes its place at the right, in the same row
        self._dx_before = (parent.pack_slaves() or [None])[0]

    def _dx_tip_text(self) -> str:
        if self._dx_view is None or self._dx is None:
            return ''
        return self._dx_view.status_tip(self._dx, self._lang())

    def dx_tasker(self):
        """ every second: show or hide the DX line; Tk only gets a new text when it changed """
        if self._dx_view is None:
            return
        state = snapshot(getattr(self, '_main_gui', None), 'dx_state')
        if state is None:               # no answer (no client, refused): the line stays as it is
            return
        self._dx = dx_status_of(state)
        line = self._dx_view.status_line(self._dx, self._lang()) if self._dx is not None else ''
        if line == self._dx_shown:
            return
        if line:
            self._dx_label.configure(text=line)
            if not self._dx_shown:
                opts = dict(before=self._dx_before) if self._dx_before is not None else {}
                self._dx_frame.pack(side='right', padx=(6, 4), **opts)
        else:
            self._dx_frame.pack_forget()
        self._dx_shown = line

    def dx_end(self):
        """ end button: the mode stops at once (stop() does not block, DEV-Core); the line goes with the next
        tick or right now """
        if self._dx_view is None or self._dx is None:
            return
        # S2: command dx.stop (runs in the next core round; the line goes with the next tick)
        if core_call(getattr(self, '_main_gui', None), 'dx.stop', reason='gui'):
            # the line goes at once; if the stop fails, the next tick shows it again (snapshot dx_state)
            self._dx, self._dx_shown = None, ''
            self._dx_frame.pack_forget()

    def show_module_icons(self, off_ids):
        """ N131 M4 a (gui/gui_modules.OWNER['alarm'], called by guiMain.apply_module_views): the icons of hidden GUI
        modules leave the bar, the others stay in STATUS_FRM_CFG order. Only the view: states, blinking and alarms
        go on unchanged (shown again, an icon shows its current state); bell, beacon and DX are 'term' (never
        hidden), popups and sounds do not depend on it. """
        tab = self._status_frame.icon_tab
        off = set(off_ids or ())
        packs = self.__dict__.setdefault('_icon_packs', {})
        order = [name for name in STATUS_FRM_CFG['icon_cfg'] if name in tab]
        for name in order:
            widget = tab[name].icon
            if name not in packs and widget.winfo_manager() == 'pack':
                packs[name] = {k: v for k, v in widget.pack_info().items() if k != 'in'}
            widget.pack_forget()
        for name in order:
            if name not in off and name in packs:
                tab[name].icon.pack(**packs[name])

    def _sync_dx_alarm(self):
        """ PRIO 170: the main window's DX alarm switch follows the station's """
        sync = getattr(getattr(self, '_main_gui', None), 'sync_dx_alarm', None)
        if callable(sync):
            try:
                sync()
            except Exception as ex:     # noqa: BLE001 - the bar must never stop for it
                logger.debug(f'Alarm bar: DX alarm switch: {type(ex).__name__}')

    def statusbar_tasker(self):
        self._status_frame.tasker()
        self._init_icon_tasker()
        self._alarm_reset_task()
        if self._flip05:
            self._TracerIcon_tasker()
        else:
            self.service_icons_tasker()
            self._sync_dx_alarm()
            self.dx_tasker()
            self.activity_tasker()
        self._flip05 = not self._flip05

    @staticmethod
    def _lang():
        return POPT_CFG.get_guiCFG_language()

    def _tr(self, key: str) -> str:
        return get_strTab(key, self._lang())

    def service_icons_tasker(self):
        """ PRIO 36: security / router / web icons on or off (cheap reads, every second): security.icon of
            DEV-Security, routing.health of DEV-NetRom (GUI-177); the web service runs in this process """
        active = self._web_read()
        if self._service_state.get('web') != active:
            self._service_state['web'] = active
            self._status_frame.set_icon_state('web', active)
        security, level, lock = self._security_read()
        self._service_state['security'] = security
        health = self._router_read()
        self._service_state['router'] = health.get('level') != 'off'
        self.show_router_health(health)
        self._show_web_problems(web_problems(), self._web_running_read())
        self.show_security_level(*level)
        self.show_remote_lock(lock)
        self.rgui_tasker()

    # ============================= PRIO 173 / GUI-287: the remote GUI icon, over rgui.status, never waiting
    def _init_rgui(self, icon):
        self._rgui = None               # rgui_of() last shown
        self._rgui_n = None             # the number of the last status line (None: no answer yet)
        self._rgui_ticket = 0
        self._rgui_next = 0.0
        self._rgui_answers = {}         # query -> its last answer (None: refused / not there)
        self._rgui_wait = set()         # queries of this round still on their way
        # GUI-287: the remote GUI shows it too (the station counts itself there); only the local window asks
        # web.status (local only: port and TLS) and says changes in the monitor
        self._rgui_local_win = self._rgui_local()
        self._rgui_on = True
        icon.configure(cursor='hand2')
        icon.bind('<Button-1>', lambda _e: self._toplevel_manager.open_window('system_schema'))
        self._tips['rgui'] = Tooltip(icon, self._tr('svc_icon_rgui'))

    def _rgui_local(self) -> bool:
        from gui.guiMain.ui_access import client_of
        try:
            return getattr(client_of(getattr(self, '_main_gui', None)), 'origin', 'local') == 'local'
        except Exception:       # the icon must never break the bar
            return True

    def _rgui_queries(self) -> tuple:
        return ('rgui.status', 'web.status') if self._rgui_local_win else ('rgui.status',)

    def rgui_tasker(self, now=None):
        """ asks rgui.status (and locally web.status) when no answer is on its way, at most every RGUI_POLL_S """
        if not getattr(self, '_rgui_on', False) or self._rgui_ticket:
            return
        now = time.monotonic() if now is None else now
        if now < self._rgui_next:
            return
        self._rgui_next = now + RGUI_POLL_S
        from gui.guiMain.ui_access import core_query_async
        gui = getattr(self, '_main_gui', None)
        self._rgui_wait = set()
        tickets = []
        for name in self._rgui_queries():
            ticket = core_query_async(gui, name, lambda ok, err, val, q=name: self._rgui_came(ok, err, val, q))
            if ticket:                  # 0: no client / no collector - no answer comes for it
                self._rgui_wait.add(name)
                tickets.append(ticket)
        self._rgui_ticket = tickets[0] if tickets else 0

    def _rgui_came(self, ok, _error, value, query='web.status'):
        self._rgui_answers[query] = value if ok else None
        self._rgui_wait.discard(query)
        if self._rgui_wait:
            return                      # the other answer of this round still comes: one change, not two
        self._rgui_ticket = 0
        answers = self._rgui_answers
        if all(answers.get(q) is None for q in self._rgui_queries()):
            return                      # nothing readable this round: the icon stays as it is
        try:
            if self.winfo_exists():
                self.show_rgui(rgui_of(answers.get('web.status'), answers.get('rgui.status')))
        except tk.TclError:
            pass                        # the bar is gone (shutdown): a late answer finds no icon

    def show_rgui(self, rg: dict):
        """ GUI-287: grey off, green listener on, orange someone logged in; tooltip count, who, port, TLS; a
        status line in the local window when the count changes. Tk calls only when it changed """
        if self._rgui == rg:
            return
        was = rgui_level(self._rgui) if isinstance(self._rgui, dict) else 'off'
        self._rgui = rg
        level = rgui_level(rg)
        if (was == 'off') != (level == 'off'):
            # R83-1 C16: the pre-text 'too long to share' line follows the access (shown only while it is on)
            refresh = getattr(getattr(self, '_main_gui', None), 'pre_note_refresh', None)
            if callable(refresh):
                try:
                    refresh()
                except tk.TclError:
                    pass        # the input frame is gone (shutdown): nothing to show the line in
        frame = self._status_frame
        frame.set_icon_state_cfg('rgui', 'busy' if level == 'busy' else STAT_FRAME_DEF_STAT_KEY)
        frame.set_icon_state('rgui', level != 'off')
        if 'rgui' in self._tips:
            self._tips['rgui'].set_text(rgui_tip(rg, self._tr))
        n = rg.get('n', 0)
        msg = rgui_change_msg(self._rgui_n, n, self._tr) if self._rgui_local_win else ''
        self._rgui_n = n
        if msg:
            say = getattr(getattr(self, '_main_gui', None), 'sysMsg_to_monitor', None)
            if callable(say):
                say(msg)

    @staticmethod
    def _web_read() -> bool:
        try:
            return bool(web_active())
        except Exception:       # the icon must never break the tasker
            return False

    def _security_read(self) -> tuple:
        """ (active, (level, notices)) from the snapshot security.icon; no answer: the last values """
        try:
            snap = snapshot(getattr(self, '_main_gui', None), 'security.icon')
        except Exception:       # the icon must never break the tasker
            snap = None
        lock = snap.get('remote_lock') if isinstance(snap, Mapping) else None
        lock = dict(lock) if isinstance(lock, Mapping) else None     # snapshots are frozen (MappingProxyType)
        if lock is None:                        # no answer: as shown; never shown: locked (fail closed, R62b)
            last = getattr(self, '_remote_lock', None)
            lock = dict(zip(('locked', 'by', 'since', 'error'), last)) if last else {'locked': True,
                                                                                    'error': 'no answer'}
        if snap is None:
            return self._service_state.get('security', False), (self._sec_level or ('off', 0)), lock
        return (*security_of(snap), lock)

    def _router_read(self) -> dict:
        """ router_health() from the snapshot routing.health_state (S3.4b: read only when it changed, no job each
        second); before its first build or from an older core the query routing.health - GUI-269 (3): without
        waiting (the remote GUI stood a round trip every second), its answer is shown in a later round; one on its
        way at most, a failed one asked again after ROUTER_RETRY_S. Without a collector (stand-ins): at once as
        before. No answer: as shown """
        owner = getattr(self, '_main_gui', None)
        try:
            answer = snapshot(owner, 'routing.health_state')
            if answer is None:
                answer = AlarmIconFrame._router_ask(self, owner)
        except Exception:       # the icon must never break the tasker
            answer = None
        if answer is None:
            return dict(zip(('level', 'links_up', 'links_total', 'problem'), self._router_health or ('off',)))
        return router_health_of(answer)

    def _router_ask(self, owner):
        """ the last answer of routing.health (asked without waiting); None while none came """
        now = time.monotonic()
        if getattr(self, '_router_ticket', 0) or now < getattr(self, '_router_next', 0.0):
            return getattr(self, '_router_reply', None)

        def came(ok, _error, value):
            self._router_ticket = 0
            if ok and value is not None:
                self._router_reply = value
            else:
                self._router_next = time.monotonic() + ROUTER_RETRY_S
        self._router_ticket = -1
        ticket = core_query_async(owner, 'routing.health', came)
        if self._router_ticket == -1:
            self._router_ticket = ticket
        if not ticket:
            self._router_ticket = 0
            return core_query(owner, 'routing.health')
        return getattr(self, '_router_reply', None)

    def show_remote_lock(self, state: dict):
        """ lock icon while remote control is locked (or its file is broken: fail closed); the tooltip says since
        when, by whom and any error (SECURITY>GUI-18). Tk calls only when it changed. """
        key = (bool(state.get('locked')), state.get('by', ''), state.get('since', 0.0), state.get('error', ''))
        if self._remote_lock == key:
            return
        self._remote_lock = key
        locked, by, since, error = key
        self._status_frame.set_icon_state('remote_lock', locked)
        tip = self._tr('gtab_glb_rlock_tip')
        if locked and since:
            tip += '\n' + self._tr('gtab_glb_rlock_since').format(
                date_fmt.strftime('%d.%m. %H:%M', time.localtime(since)), by)
        if error:
            tip += '\n' + self._tr('gtab_glb_rlock_err').format(error)
        self._tips['remote_lock'].set_text(tip)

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

    @staticmethod
    def _web_running_read() -> list:
        try:
            return web_running()
        except Exception:       # the icon must never break the tasker
            return []

    def _show_web_problems(self, problems: dict, running=()):
        """ KOORDINATION>WEB-7: why a switched-on web area does not run, in the icon's tooltip; R83-1 C13: and
            which areas run """
        state = (problems, tuple(running))
        if self._web_problems == state:
            return
        self._web_problems = state
        self._tips['web'].set_text(web_tip(list(running), problems, self._tr))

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
    def set_PortBlocking(self, set_on=True, mode=None):
        if mode is not None:
            self._incoming_mode = mode          # the tooltip says it (R43, SKIZZE_R43_EINGANGSMODUS)
            unknown = icon_unknown(mode)
            # R62b: a mode the core does not tell blinks - neither open nor closed, the tooltip says why; set again
            # when a short warning blink (set_PortBlocking_warning) ended it meanwhile
            if unknown != getattr(self, '_mode_unknown', False) or \
                    (unknown and not self._status_frame.get_icon_alarm_state('conn_block')):
                self._mode_unknown = unknown
                self._status_frame.set_icon_alarm_state('conn_block', unknown)
        if self._glb_port_blocking == set_on:
            return
        self._status_frame.set_icon_state('conn_block', set_on)
        self._glb_port_blocking = set_on

    def _conn_block_tip(self) -> str:
        return self._tr(tip_key(self._incoming_mode))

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

    def is_aprsMail_alarm(self) -> bool:
        return bool(self._aprsMail_alarm_state)

    def set_pmsMailAlarm(self, alarm_set=True):
        self._status_frame.set_icon_alarm_state('new_mail', alarm_set)

    def set_diesel(self, alarm_set=True):
        """ an init begins (True) or ends (False); the symbol follows the count, off with a delay (GUI-117) """
        if alarm_set:
            self.init_indicator.begin()
        else:
            self.init_indicator.end()
        self._init_icon_tasker()

    def _init_icon_tasker(self):
        busy = self.init_indicator.busy()
        if busy != self._init_shown:
            self._init_shown = busy
            self._status_frame.set_icon_state('diesel', busy)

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
        """ tracer icon: beacon tracer / auto tracer on """
        # snapshot aprs.state of DEV-APRS
        state = snapshot(getattr(self, '_main_gui', None), 'aprs.state')
        if state is None:           # no answer (no client, refused): the icon stays as it is
            return
        if not state.get('available'):
            self.set_Tracer(False)
            return
        at_active, t_active = bool(state.get('auto_tracer')), bool(state.get('tracer'))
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
