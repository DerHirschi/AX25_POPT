import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_status_icons import StatusFrame, STATE_ICON_DEF_COLOR_DISABLED
from gui.gui_classes.guiCL_tooltip import Tooltip
from core.ui_port.plain import thaw
from gui.guiMain.ui_access import channel_snap, core_query, core_query_async, has_query, snapshot
from gui.prp.admin.station_proxy import ChannelProxy
from prp.prp_const import PRP_RM_RESP_LOGIN, PRP_RM_RESP_LOGOUT


CHAN_STATES = 'prp.chan_states'
CHAN_STATES_EVERY_S = 0.5    # the rows are asked again this often while the PRP page is shown (local query, no wait)
STATE_WRAP = 210        # px: beside the lights (~170-190 px) in the ~425 px side frame, room for wider fonts
BTN_STYLE = 'PRPSide.TButton'


class PRP_ControlFrame(ttk.Frame):
    def __init__(self, parent, main_gui, frame_title='PRP', state_provider=None, on_remote_states=None,
                 polling_fallback=False, get_station=None):
        """ R56 2b: the link of the channel comes from the snapshot prp.chan_states (ChannelProxy), no
        connection object; get_station() -> a station object instead (tests) """
        super().__init__(parent)
        self._main_gui = main_gui
        self._get_station = get_station
        self._station = None            # ChannelProxy of the shown link
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._state_provider = state_provider
        self._on_remote_states = on_remote_states
        self._polling_fallback = polling_fallback
        self._pending_cmd_since = None
        self._prp_cli_esc_var = tk.BooleanVar(self, value=True)
        # GCV-38: the remote CLI-ESC the box last took over from a link with handshake; None: no such link shown
        # (the box was reset). Edges of the link sync the box, not the count of events (x10: rows skipped)
        self._esc_seen = None

        # KOORDINATION>PRP-49 (DEV-GUI 22.12.): the page of the side frame was 340-420 px high, ~150 px fit
        # (fit rule: no scrolling, else inner tabs). Lights and state text in one row, the buttons in two
        # inner tabs 'Connection' / 'Remote monitor'. frame_title: the side frame tab already says 'PRP'.
        self._top = ttk.Frame(self)
        self._top.pack(fill='x', anchor='w', padx=4, pady=(2, 0))
        self._init_status_frame()
        self._init_control_frame(frame_title)
        self.refresh(sync_vars=True)

    def _init_status_frame(self):
        status_frame = ttk.Frame(self._top, height=10)
        status_frame.pack(side='left', anchor='nw', padx=(0, 6), pady=2)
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
                                          'alarm_reset_behavior': 'enable'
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
        _ = frame_title             # kept for the callers; the side frame tab is titled 'PRP' already
        tr = self._getTabStr
        # state in words: the lights alone are only colour
        self._state_lbl = ttk.Label(self._top, text='', wraplength=STATE_WRAP, justify='left')
        self._state_lbl.pack(side='left', anchor='w', fill='x', expand=True)
        self._state_tip = Tooltip(self._state_lbl, '')

        # compact buttons: the classic theme pads every button ~25 px per side (4 buttons: 525 px in French)
        ttk.Style(self).configure(BTN_STYLE, padding=(3, 0))
        # one view, no inner tabs (user 23.12., KOORDINATION>GUI-2-39, as the original page): a row each for
        # connection, remote monitor, admin (monitor and admin in one row: 600-680 px in RU)
        self._btn_view = ttk.Frame(self)
        self._btn_view.pack(fill='x', anchor='nw', padx=2, pady=(2, 0))
        conn_f, mon_f, adm_f = (ttk.Frame(self._btn_view) for _ in range(3))
        for f in (conn_f, mon_f, adm_f):
            f.pack(anchor='w')
        self._handshake_btn = ttk.Button(conn_f, text="Handshake", command=self._cmd_manual_handshake,
                                         state='disabled')
        self._login_btn = ttk.Button(conn_f, text=tr('prpa_ctl_login'), command=self._cmd_login, state='disabled')
        self._logout_btn = ttk.Button(conn_f, text=tr('prpa_ctl_logout'), command=self._cmd_logout,
                                      state='disabled')
        self._disco_btn = ttk.Button(conn_f, text=tr('prpa_ctl_disco'), command=self._cmd_disco, state='disabled')
        # login and logout are never active together: one slot, the active one is shown (_sync_login_slot)
        for col, btn in ((0, self._handshake_btn), (1, self._login_btn), (1, self._logout_btn), (2, self._disco_btn)):
            btn.configure(width=0, style=BTN_STYLE)     # natural width: clam/default give each ~11 chars
            btn.grid(row=0, column=col, padx=1, pady=0, sticky='ew')
        self._logout_btn.grid_remove()

        self._start_btn = ttk.Button(mon_f, text=tr('prpa_ctl_mon_start'), command=self._cmd_start_rem_mon,
                                     state='disabled')
        self._stop_btn = ttk.Button(mon_f, text=tr('prpa_ctl_mon_stop'), command=self._cmd_stop_rem_mon,
                                    state='disabled')
        self._update_btn = ttk.Button(mon_f, text=tr('prpa_ctl_send_settings'),
                                      command=self._cmd_update_rem_states, state='disabled')
        # start and stop are never active together: one slot as login/logout (R43, GUI-2>PRP-6: RU/UA at +10 %)
        for col, btn in ((0, self._start_btn), (0, self._stop_btn), (1, self._update_btn)):
            btn.configure(width=0, style=BTN_STYLE)
            btn.grid(row=0, column=col, padx=1, pady=0, sticky='ew')
        self._stop_btn.grid_remove()

        self._admin_btn = ttk.Button(adm_f, text=tr('prpa_ctl_admin'), command=self._cmd_open_admin,
                                     state='disabled')
        self._admin_btn.configure(style=BTN_STYLE)
        self._admin_btn.grid(row=0, column=0, padx=1, pady=0, sticky='w')
        # beside the button: short label, the full sentence as tooltip (two rows were too high)
        self._cli_esc_box = ttk.Checkbutton(adm_f, text='CLI-ESC', variable=self._prp_cli_esc_var)
        self._cli_esc_box.grid(row=0, column=1, sticky='w', padx=(6, 2))
        Tooltip(self._cli_esc_box, tr('prpa_ctl_cli_esc'))

    def _set_state_text(self, key, *extra):
        text = self._getTabStr(key)
        if extra:
            text = text + ', ' + ', '.join(self._getTabStr(k) for k in extra)
        if self._state_lbl.cget('text') != text:
            self._state_lbl.configure(text=text)
            # the short 'no PRP' line has its full sentence (what to do) as tooltip; the others say it all
            self._state_tip.set_text(self._getTabStr('prpa_ctl_st_none') if key == 'prpa_ctl_st_none_short'
                                     else text)

    def _get_prp(self):
        """ the PRP link of the current channel (ChannelProxy) or None """
        if self._get_station is not None:
            return self._get_station()
        ch_id = int(getattr(self._main_gui, 'channel_index', 0) or 0)
        rows = self._chan_rows(ch_id) if has_query(CHAN_STATES) else {}
        row = rows.get(str(ch_id)) if isinstance(rows, dict) else None
        if not row:
            self._station = None
            return None
        station = self._station
        if station is None or (station.uid, station.inst) != (str(row.get('uid')), row.get('inst')):
            station = self._station = ChannelProxy(self._main_gui, row)
        else:
            station.update(row)
        return station

    def _chan_rows(self, ch_id: int) -> dict:
        """ R68 (DEV-GUI waits #12, KOORDINATION>PRP-70): the rows of prp.chan_states without waiting in the Tk
        thread - the last answer; a new one over query_async, at most every CHAN_STATES_EVERY_S, at once after a
        command of this frame or a channel switch; its answer repaints the frame. Refused at once (a client
        without query_async, the limit of open queries): this read is the snapshot as before, the next one tries
        query_async again. A failed answer keeps the last rows (the core logs it). """
        st = self.__dict__.setdefault('_rows_st', dict(rows=None, ticket=0, asked=0.0, dirty=True, ch=None,
                                                       painted_ch=None))
        if st['ch'] != ch_id:
            st['ch'], st['dirty'] = ch_id, True
        if st['ticket']:
            return st['rows'] or {}
        now = time.monotonic()
        if not (st['dirty'] or st['rows'] is None or now - st['asked'] >= CHAN_STATES_EVERY_S):
            return st['rows']
        st['ticket'] = core_query_async(self._main_gui, CHAN_STATES, self._chan_rows_done)
        if not st['ticket']:
            st['rows'], st['painted_ch'] = thaw(snapshot(self._main_gui, CHAN_STATES) or {}), ch_id
            return st['rows']
        st['asked'], st['dirty'] = now, False
        return st['rows'] or {}

    def _chan_rows_done(self, ok, _error, value):
        """ Tk thread (the collector's beat): the answer of _chan_rows; the frame is painted again when the rows
        changed, the check boxes taken over at the first answer and after a channel switch """
        st = self.__dict__.get('_rows_st')
        if st is None:
            return
        st['ticket'] = 0
        if not ok:
            return
        rows = thaw(value or {})
        sync = st['rows'] is None or st['painted_ch'] != st['ch']
        if rows == st['rows'] and not sync:
            return
        st['rows'], st['painted_ch'] = rows, st['ch']
        try:
            self.refresh(sync_vars=sync)
        except tk.TclError:     # the frame went away while the answer was on its way: nothing to paint
            return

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
            # Seitenleiste: Einstellungen aus dem Monitor-Tab des Admin-Fensters übernehmen
            wish = getattr(self._get_prp(), 'rem_mon_wish', None)
            return dict(wish) if isinstance(wish, dict) else {}
        state_updates = self._state_provider()
        if isinstance(state_updates, dict):
            return state_updates
        return {}

    def _mark_cmd_pending(self):
        self._pending_cmd_since = time.monotonic()
        self.__dict__.get('_rows_st', {})['dirty'] = True      # its effect: asked at the next read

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
        cli_esc = self._prp_cli_esc_var.get()
        state_cfg_to_send.update(dict(cli_esc=cli_esc))
        state_cfg_to_send.update(self._get_extra_state_updates())
        state_cfg_to_send.update(state_cfg)
        # GCV-38: the box writes only over the value it showed (as cfg.patch GCV-13): another remote value in the
        # core now -> conflict, nothing sent, the next read shows the box again
        expect = None if self._esc_seen is None else dict(cli_esc=self._esc_seen)
        if self._esc_seen is None:
            state_cfg_to_send.pop('cli_esc', None)      # no link shown: the box holds no value of the remote
        if not state_cfg_to_send or not prp.send_remote_state_update(state_cfg_to_send, expect=expect):
            return
        self._mark_cmd_pending()
        self._change_btn_states('cmd_send')
        if hasattr(prp, 'update_own_states') and (getattr(prp, 'get_own_states', None) or {}).get('cli_esc') != cli_esc:
            prp.update_own_states(dict(cli_esc=cli_esc))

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
        uid = self._admin_uid()
        if not uid:
            return
        self._main_gui.toplevel_manager.open_window('prp_admin')
        admin_win = self._main_gui.toplevel_manager.prp_admin_win
        if admin_win and hasattr(admin_win, 'select_station'):
            admin_win.select_station(uid)

    def _admin_uid(self) -> str:
        """ the station the admin window opens on: the PRP uid of the channel, else its connection uid; '' without
        a connection. S2: snapshot channels and query prp.chan (DEV-PRP) - until R54 brings prp.chan in, the
        PRP uid is read directly. R56 2b: without the PRP module in the core no station """
        ch_id = int(getattr(self._main_gui, 'channel_index', 0) or 0)
        if not has_query('prp.chan'):
            return ''
        row = channel_snap(self._main_gui, ch_id)
        if not row or not row.get('uid'):
            return ''
        link = core_query(self._main_gui, 'prp.chan', ch_id=ch_id)
        return str((link or {}).get('uid') or row['uid'])

    def refresh(self, sync_vars=False):
        prp = self._get_prp()
        if prp is None:
            self._link_gone()
            self._set_state_text('prpa_ctl_st_none_short')    # full sentence: tooltip of the state text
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

    def _link_gone(self):
        """ GCV-38: no link with handshake shown any more - the box goes back to off (as the remote's state of a
        link that ended), at the edge, whichever event or row showed it; the next handshake takes it over again """
        if self._esc_seen is None:
            return
        self._esc_seen = None
        self._prp_cli_esc_var.set(False)

    def _change_btn_states(self, opt=''):
        self._change_btn_states_inner(opt)
        self._sync_login_slot()

    def _sync_login_slot(self):
        """ one slot each for log in/log out and start/stop: the usable one is shown (both disabled: the
        first) """
        for first, second in ((self._login_btn, self._logout_btn), (self._start_btn, self._stop_btn)):
            show, hide = (second, first) if str(second.cget('state')) == 'normal' else (first, second)
            if show.winfo_manager() != 'grid' or hide.winfo_manager():
                hide.grid_remove()
                show.grid()

    def _change_btn_states_inner(self, opt=''):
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

        if not getattr(prp, 'listed', True):
            # R56 2b: a link the station list does not take (prp.chan_states listed False) - the core takes only
            # its handshake (prp.chan_handshake), so only that button is offered
            for btn in (self._start_btn, self._stop_btn, self._update_btn, self._disco_btn, self._login_btn,
                        self._logout_btn, self._admin_btn):
                btn.configure(state='disabled')
            self._handshake_btn.configure(state='disabled' if prp.is_handshake else 'normal')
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
                self._link_gone()
                self._set_state_text('prpa_ctl_st_hs_error')
                self._status_frame.set_icon_state_cfg('handshake', 'handshake_error')
                self._status_frame.set_icon_alarm_state('handshake', True)
                self._status_frame.set_icon_state('cli-esc', False)
                self._status_frame.set_icon_state('monitor', False)
                self._status_frame.set_icon_state('login', False)
                return

            if not handshake_stat or handshake_pending:
                self._link_gone()
                self._set_state_text('prpa_ctl_st_hs_running' if handshake_pending else 'prpa_ctl_st_no_hs')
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
                self._set_state_text('prpa_ctl_st_ready',
                                     'prpa_ctl_st_login' if login_ok else 'prpa_ctl_st_no_login',
                                     *(['prpa_ctl_st_mon'] if mon_active else []),
                                     *(['prpa_ctl_st_esc'] if cli_esc_active else []))
                if sync_vars or self._esc_seen is None:       # GCV-38: also at the edge to a handshake
                    self._esc_seen = bool(remote_states.get('cli_esc', False))
                    self._prp_cli_esc_var.set(self._esc_seen)
                    if self._on_remote_states is not None:
                        self._on_remote_states(remote_states)
                return

        self._link_gone()
        self._change_btn_states('rsp_stop')
        self._set_state_text('prpa_ctl_st_none')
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
