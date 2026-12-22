import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core import notify


class CoreAPI:
    """ Zentrale API für GPIO/MQTT/... """
    def __init__(self, popt_handler):
        self._popt_handler = popt_handler
        """"""
        self._gui               = lambda : popt_handler.get_gui()
        self._mh                = lambda : popt_handler.get_MH
        self._aprs              = lambda : popt_handler.get_aprs_ais()
        self._gpio              = lambda : popt_handler.get_GPIO()
        self._port_manager      = popt_handler.port_manager
        self._core_tasker       = lambda : popt_handler.get_core_tasker
        self._get_macast_server = lambda : popt_handler.get_mcast_server()
        self._no_automation_logged = False
        # self._scheduled_tasker  = lambda : popt_handler.get_scheduled_tasker()

    # ===============================================
    def get_stat_calls_fm_port(self, port_id=0):
        if port_id not in self._popt_handler.port_manager.ax25_ports.keys():
            return []
        return POPT_CFG.get_stationCalls_fm_port(port_id)

    # ===============================================
    def send_UI(self, conf: dict):
        port_id = conf.get('port_id', 0)
        ax25_ports = self._port_manager.get_all_ports()
        if port_id not in ax25_ports:
            return False
        if not all((
                conf.get('own_call', ''),
                conf.get('add_str', ''),
                conf.get('text', b'')
        )):
            return False
        mcast_server = self._get_macast_server()
        if hasattr(mcast_server, 'get_mcast_port_id'):
            if port_id == mcast_server.get_mcast_port_id():
                mcast_server.send_UI_to_all(conf)
                return True
        ax25_ports[port_id].send_UI_frame(
            own_call=conf.get('own_call', ''),
            add_str=conf.get('add_str', ''),
            text=conf.get('text', b'')[:256],
            cmd_poll=conf.get('cmd_poll', (False, False)),
            pid=conf.get('pid', 0xF0),
        )
        return True

    # ===============================================
    def sysmsg_to_gui(self, msg: str = ''):
        #if self._gui and self.is_running:
        if hasattr(self._gui(), 'sysMsg_to_monitor'):
            self._gui().sysMsg_to_monitor(msg)

    # ===============================================
    def set_autosave_param(self):
        self._core_tasker().set_parm_autosave()

    # ===============================================
    def set_dxAlarm(self, set_alarm=True):
        if set_alarm:
            aprs_obj = self._aprs()
            if all((aprs_obj, self._mh())):
                aprs_obj.tracer_reset_auto_timer(self._mh().last_dx_alarm)

            if self._gui():
                self._gui().dx_alarm()
            # R41 D7: notify gets the station alarm event with its reason (core/notify hub.on_station_alarm);
            # 'dx_alarm' only while the MH has no station alarm yet (older tree)
            if not hasattr(self._mh(), 'add_station_alarm_listener'):
                notify.publish('dx_alarm')
        else:
            if self._mh():
                self._mh().dx_alarm_trigger = False
            if self._gui():
                self._gui().reset_dx_alarm()
        self._dx_mode_alarm(bool(set_alarm))

    def get_dx_mode(self):
        """ DX mode (PRIO 53) or None: callers use is_active(port) / overlay(port), None = off """
        try:
            return self._popt_handler.get_dx_mode()
        except Exception:       # core without DX mode (tests, early start): DX mode counts as off
            return None

    def _dx_mode_alarm(self, on: bool):
        dx = self.get_dx_mode()
        if dx is None:
            return
        try:
            dx.on_dx_alarm(on)
        except Exception as ex:
            logger.error(f"DX mode: DX alarm hook failed: {ex!r}")

    def get_dxAlarm(self):
        if hasattr(self._mh(), 'dx_alarm_trigger'):
            return self._mh().dx_alarm_trigger
        return False
    # ===============================================
    def set_aprsMailAlarm_PH(self, set_alarm=True):
        if set_alarm:
            # without GUI nobody resets the alarm: every new one is an event (grouped by the hub)
            notify.publish('aprs_mail')
        if self._gui():
            if set_alarm:
                self._gui().set_aprsMail_alarm()
            else:
                self._gui().reset_aprsMail_alarm()
        self._set_automation_alarm('aprs', set_alarm)

    def set_pmsMailAlarm(self, set_alarm=True):
        if set_alarm:
            notify.publish('pms_mail')
        if self._gui():
            if set_alarm:
                self._gui().pmsMail_alarm()
            else:
                self._gui().reset_pmsMail_alarm()
        self._set_automation_alarm('pms', set_alarm)

    def _set_automation_alarm(self, name, value):
        """ Alarm flag for the rule core (DEV-Automation S4d2; GPIO alarm outputs are rules there).
        Called from port threads and the GUI: only sets a flag, never raises into the caller. """
        try:
            get_automation = getattr(self._popt_handler, 'get_automation', None)
            automation = get_automation() if get_automation is not None else None
            set_alarm = getattr(automation, 'set_alarm', None)
            if set_alarm is None:
                if not self._no_automation_logged:
                    self._no_automation_logged = True
                    logger.debug(f"CoreAPI: no rule core, alarm '{name}' not kept")
                return
            set_alarm(name, value)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'core_api_alarm', f"CoreAPI: alarm '{name}': {ex}")

    def set_pmsFwdAlarm(self, set_alarm=True):
        if set_alarm:
            notify.publish('pms_fwd')
        if self._gui():
            if set_alarm:
                self._gui().pmsFwd_alarm()
            else:
                self._gui().reset_pmsFwd_alarm()

    def set_tracerAlarm(self, set_alarm=True):
        if set_alarm:
            notify.publish('tracer')
        if self._gui():
            if set_alarm:
                self._gui().tracer_alarm()
            else:
                self._gui().reset_tracer_alarm()

    def set_diesel(self, set_alarm=True):
        if self._gui():
            if set_alarm:
                self._gui().set_diesel()
            else:
                self._gui().reset_diesel()

    # ===============================================
    def set_noty_bell_PH(self, ch_id, msg=''):
        if notify.get_notify() is not None:
            notify.publish('sysop_bell', notify.message('sysop_bell', ch=ch_id),
                           detail=self._bell_detail(ch_id, msg), key=str(ch_id))
        if self._gui():
            self._gui().set_noty_bell(ch_id, msg)
        self._set_automation_alarm('sysop', True)

    def _bell_detail(self, ch_id, msg='') -> str:
        """ Call and text of the bell: only sent with notify 'details' on (privacy) """
        try:
            conn = self._popt_handler.get_all_connections().get(ch_id)
        except Exception:
            conn = None
        call = str(getattr(conn, 'to_call_str', '') or '')
        return ': '.join(x for x in (call, str(msg or '').strip()) if x)

    def reset_noty_bell_PH(self):
        all_conn = self._popt_handler.get_all_connections()
        for ch in all_conn.keys():
            conn = all_conn[ch]
            if conn:
                if conn.noty_bell:
                    return

        if hasattr(self._gui(), 'reset_noty_bell_alarm'):
            self._gui().reset_noty_bell_alarm()
        self._set_automation_alarm('sysop', False)

