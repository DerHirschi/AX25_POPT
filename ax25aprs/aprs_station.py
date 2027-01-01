import hashlib
import socket
import threading
import time
from collections import deque
from types import MappingProxyType

import aprslib
from cfg.logger_config import logger
import logging

from cfg.log_helpers import Throttle, log_throttled, mask_host
from datetime import datetime

from ax25aprs.aprs_infra_seen import InfraSeen
from ax25aprs.aprs_dec import parse_aprs_fm_ax25frame
from ax25aprs.aprs_mon_stats import APRSmonStats
from ax25aprs.aprs_telemetry import TelemetryStore, parse_base91, parse_report
from cfg.constant import APRS_MAX_BUFFER
from .aprs_constant import APRS_SW_ID, APRS_INET_PORT_ID, APRS_STATE_BEACON_RECOUNT, \
    APRS_RUNTIME_SYNC_INTERVAL, APRS_RUNTIME_PURGE_INTERVAL
from .aprs_checks import ais_config_problem  # noqa: F401  (moved there, re-exported)
from .aprs_runtime import get_runtime, purge_runtime, put_if_changed
from .aprs_bln_core import BlnService
from .aprs_track import TrackStore, track_limits
from cfg.popt_config import POPT_CFG
from fnc.ax25_fnc import validate_ax25Call
from fnc.loc_fnc import locator_distance, coordinates_to_locator
from fnc.str_fnc import get_strTab
from .aprs_digi import APRSDigiPeater
from .aprs_port_id import migrate_beacon_ports, port_id_of
from .aprs_igate import APRSiGate
from .aprs_inventory import AprsInventoryFeed
from .aprs_userdb_feed import UserDbPositionFeed
from .aprs_is_override import APRS_IS
from .aprs_node_tab import APRSnodeTab
from .aprs_rate import RateCounter
from .aprs_sms import APRSsms
from .aprs_tracer import APRSTracer
from .aprs_wx import APRSwx


AIS_EVENTS_MAX = 200
AIS_LOG_THROTTLE_SEC = 600.0     # same APRS-IS warning/error line at most every 10 min
AIS_EVENT_KINDS = ('ais_up', 'ais_lost', 'ais_login_fail', 'ais_connect_fail', 'ais_watchdog', 'ais_config_error')
AIS_CFG_NOTICE_SEC = 3600.0     # L20: the same APRS-IS settings problem at most once per hour in the monitor


OLD_THREAD_JOIN_S = 2.0       # R69: the watchdog waits this long for the old APRS-IS thread to end

AIS_BACKOFF_MAX_S = 960     # longest wait between two APRS-IS reconnects (60, 120, 240, 480, 960 s)

class APRSmain(object):
    def __init__(self, port_handler):
        logger.info("APRS-Main: Init")
        """ APRS-Server Stuff """
        self._ais           = None
        migrate_beacon_ports(POPT_CFG)      # R69 F2: old text ports ('0') of the settings window -> int
        ais_cfg             = POPT_CFG.get_CFG_aprs_ais()
        self.ais_loc        = ais_cfg.get('ais_loc', '')
        self._port_handler  = port_handler

        if not self.ais_loc:
            own_loc = POPT_CFG.get_guiCFG_locator()
            if own_loc:
                self.ais_loc = own_loc
        """ APRS-Node List """
        self._aprs_node_tab     = APRSnodeTab(self, port_handler)
        """ WX """
        self._aprs_wx           = APRSwx(self, port_handler)
        """ APRS-Message Stuff """
        self.aprs_sms           = APRSsms(self, port_handler)
        """ Beacon Tracer """
        self._aprs_tracer       = APRSTracer(self, port_handler)
        """ Own bulletins (N128, ax25aprs/aprs_bln_core.py): sysop and user lines, RF only """
        self.bln                = BlnService(self)
        """ I-Gate """
        self._i_gate            = APRSiGate(self, port_handler)
        """ DIGI """
        self._digi              = APRSDigiPeater(self)
        # network inventory (R41 S4): sources switched on by the inventory (register_aprs, DEV-UserDB)
        self._inv_feed          = AprsInventoryFeed(own_calls_fn=self._inventory_own_calls)
        self._userdb_feed       = UserDbPositionFeed(self._get_userDB)     # N161: positions always
        self._infra_seen        = InfraSeen()           # B20: IGates/digis seen, read by UserDB/sync (S3b)
        self._inv_feed.set_alarm_hook(self._station_alarm)     # APRS over radio only (feed), S2
        """ Monitor analysis (G5): counts only, read by the GUI and the statistics provider """
        self.mon_stats          = APRSmonStats()
        # PRIO 71 A4: APRS-IS connection history for the statistics timeline (time and kind only, no host)
        self._ais_events        = deque(maxlen=AIS_EVENTS_MAX)
        self._ais_events_lock   = threading.Lock()
        self._ais_cfg_notice    = Throttle(AIS_CFG_NOTICE_SEC)     # L20
        self._digi.decisions.listener   = lambda code: self.mon_stats.add_decision('digi', code)
        self._i_gate.decisions.listener = lambda code: self.mon_stats.add_decision('igate', code)
        """ Telemetry (PRIO 37): receive only, reports in memory, definitions in the runtime store """
        self.telemetry          = TelemetryStore()
        """ Tracks for the web map (APRS>WEB-3): in memory, bounded (aprs_track_*) """
        self.tracks             = TrackStore(*track_limits(ais_cfg))
        self.telemetry.load_defs(get_runtime('aprs_telem_defs', {}) or {})
        """ Counters / state for status displays (aprs_state) """
        self._rx_count          = RateCounter(max_window=60, bucket=5)
        self._tx_count          = RateCounter(max_window=60, bucket=5)
        self._beacons_enabled   = 0
        self._beacons_count_time = 0.0     # next recount; beacons can change without reinit
        """ Loop Control """
        self.loop_is_running            = False
        self._consumer_ais              = None      # connection the running consumer reads (Fehlerjagd r42)
        # Fehlerjagd r42: during a long network failure the watchdog tries every minute - the same warning
        # and error lines (ours and aprslib's) at most every 10 min, with the count of the suppressed ones
        self._ais_log_throttle          = Throttle(AIS_LOG_THROTTLE_SEC)
        self._ais_closing               = False     # own close(): socket errors that follow are expected
        self._ais_stopped               = False     # final close (PoPT end): no new login
        self._login_running             = False     # the thread ais_rx_task is logging in
        self._rx_thread                 = None      # the thread ais_rx_task (login + consumer) of the last start
        self._ais_login_key             = None      # what the connection logged in with (reinit: changed?)
        # SCHEDULER>APRS-6: the task timers run on time.monotonic(); with time.time() a clock set back (Pi
        # without RTC at the NTP step) stopped retention, sync and watchdog for as long as the clock went back
        self._non_prio_task_timer       = time.monotonic()
        self._runtime_sync_timer        = time.monotonic() + APRS_RUNTIME_SYNC_INTERVAL
        self._runtime_purge_timer       = time.monotonic() + APRS_RUNTIME_PURGE_INTERVAL
        self._parm_non_prio_task_timer  = 1
        """ Watchdog """
        self._parm_watchdog = 60  # Sec.
        self._ais_retries   = 0   # reconnects without a line from the server since (B1 backoff)
        self._watchdog_last = time.monotonic() + self._parm_watchdog
        """ AIS """
        self.ais_rx_buff = deque([] * APRS_MAX_BUFFER, maxlen=APRS_MAX_BUFFER)
        self._ais_active = ais_cfg.get('ais_active', False)
        # No login here: it runs in the thread ais_rx_task, building must not wait for the network
        # (DEV-Core P2: APRS is built before the ports).
        """ Built-in APRS server (PRIO 74): off by default, started only by its own setting """
        self._srv = None
        self.srv_apply()
        logger.info("APRS-IS: Init complete")

    def del_ais_rx_buff(self):
        self.ais_rx_buff = deque([] * APRS_MAX_BUFFER, maxlen=APRS_MAX_BUFFER)

    def _runtime_tasks(self, now=None):
        """ Runtime store (data/aprs_runtime.popt): copy tracer/messages, retention. now: time.monotonic()
        (timers); the data (track purge, time of the last retention) use the wall clock. """
        now = time.monotonic() if now is None else now
        wall = time.time()
        if now >= self._runtime_sync_timer:
            self._runtime_sync_timer = now + APRS_RUNTIME_SYNC_INTERVAL
            self.tracks.purge(wall)
            for fnc in (self._aprs_tracer.save_runtime, self.aprs_sms.save_runtime, self._save_telem_runtime):
                try:
                    fnc()
                except Exception as ex:     # never stop the core tasker
                    logger.exception(f"APRS: runtime sync failed: {ex}")
        if now >= self._runtime_purge_timer:
            self._runtime_purge_timer = now + APRS_RUNTIME_PURGE_INTERVAL
            try:
                dropped = purge_runtime()
                self._retention_last = dict(ts=wall, result='ok', reason=f'{int(dropped or 0)}')
            except Exception as ex:
                self._retention_last = dict(ts=wall, result='error', reason=type(ex).__name__)
                logger.exception(f"APRS: retention failed: {ex}")

    def set_tracer_limits(self, runs: int, days: int, ways: int):
        """ settings page 'Retention' (gap audit R43): new tracer limits at once, without reinit """
        self._aprs_tracer.model.set_limits(runs, days, ways)

    def set_node_limit(self, max_nodes: int):
        """ settings tab: new aprs_node_max, the node table is trimmed at once (CORE>APRS-4) """
        self._aprs_node_tab.set_limits(max_nodes)

    def plan_status(self) -> list:
        """ PRIO 69 S3 (schedule/plan_observe.py): the APRS retention for the planner view. Display only,
        cheap, never blocks; the timing stays here. last.reason of an ok run: number of dropped stations. """
        from ax25aprs.aprs_runtime import node_keep_days
        try:
            keep = int(node_keep_days() or 0)
        except (TypeError, ValueError):
            keep = 0
        last = getattr(self, '_retention_last', None)
        return [dict(eid='job:aprs_retention', title='APRS-Aufbewahrung', next_due=time.time() + max(0.0, self._runtime_purge_timer - time.monotonic()),
                     rule_text=f'alle {APRS_RUNTIME_PURGE_INTERVAL // 60} min', note='' if keep else 'aus',
                     enabled=bool(keep), port_ids=(), last=[dict(last)] if last else [])]

    def _save_telem_runtime(self):
        return put_if_changed(aprs_telem_defs=self.telemetry.defs_snapshot())

    def save_conf_to_file(self):
        """ On close: each part on its own, so one error does not stop the others
        nor the close path in core/popt_core._close_aprs_ais (review S5) """
        logger.info("Save APRS Conf")
        for name, fnc in (('node tab', self._aprs_node_tab.aprs_node_tab_save),
                          ('tracer', self._aprs_tracer.save_param),
                          ('messages', self.aprs_sms.aprs_sms_save),
                          ('telemetry', self._save_telem_runtime)):
            try:
                fnc()
            except Exception as ex:
                logger.exception(f"APRS: saving the {name} failed: {ex}")


    def reinit(self):
        migrate_beacon_ports(POPT_CFG)      # R69 F2: before the scheduler reads the beacons again
        self._port_handler.reinit_aprs_beacon_task()
        self._beacons_count_time = 0.0
        self.telemetry.set_limits()
        self._aprs_node_tab.set_limits()     # aprs_node_max (CORE>APRS-4)
        self.tracks.set_limits(track_limits(POPT_CFG.get_CFG_aprs_ais()))
        ais_cfg          = POPT_CFG.get_CFG_aprs_ais()
        self.ais_loc     = ais_cfg.get('ais_loc', '')
        if not self.ais_loc:
            own_loc = POPT_CFG.get_guiCFG_locator()
            if own_loc:
                self.ais_loc = own_loc
        self._ais_active         = ais_cfg.get('ais_active', False)

        """ (Login to APRS-Server) """
        if self._ais_active:
            # R69 (live log): saving the APRS settings closed a good connection each time - only a change of
            # the login data (call, passcode, server, filter) or no connection logs in again
            if self._connected() and self.loop_is_running and self._ais_key() == self._ais_login_key:
                logger.debug("APRS-IS: settings saved, login unchanged - the connection stays")
            else:
                self._watchdog_task(run_now=True)
        elif self._ais is not None:
            self._ais.close()

        """ Trace """
        self._aprs_tracer.reinit()

        """ I-Gate Reinit """
        self._i_gate.reinit()

        """ DIGI Reinit (settings take effect without restart) """
        self._digi.reinit()

    @staticmethod
    def _ais_key():
        """ what a login depends on, as a hash (the passcode is never kept or logged in clear) """
        cfg = POPT_CFG.get_CFG_aprs_ais()
        raw = repr((cfg.get('ais_call', ''), cfg.get('ais_pass', ''), tuple(cfg.get('ais_host', ('', 0)) or ('', 0)),
                    cfg.get('ais_filter', '')))
        return hashlib.sha256(raw.encode('utf-8', 'replace')).hexdigest()

    def _login(self):
        self._ais_login_key = self._ais_key()
        ais_cfg    = POPT_CFG.get_CFG_aprs_ais()
        ais_host   = ais_cfg.get('ais_host',   ('', 14580))       # C1: no server from the factory
        ais_call   = ais_cfg.get('ais_call',   '')
        ais_pass   = ais_cfg.get('ais_pass',   '')
        ais_filter = ais_cfg.get('ais_filter', 'm/50')
        if not all((ais_call, ais_pass, ais_host[0])):
            logger.error("APRS-IS: Config Error.")
            self._ais_config_error(ais_config_problem(ais_call, ais_pass, ais_host))
            return False
        logger.info("APRS-IS: connecting to server")
        logger.debug(f"APRS-IS: server {mask_host(ais_host[0])} port {ais_host[1]}")
        self._watchdog_reset()
        if not self._ais_active:
            logger.error("APRS-IS: Connecting to APRS-Server failed!")
            return False
        if not ais_call:
            logger.error("APRS-IS: Connecting to APRS-Server failed! No APRS-Call set !")
            self._ais_config_error('call')
            self._ais_active = False
            return False
        if ais_host == ('', 0):
            logger.error("APRS-IS: Connecting to APRS-Server failed! No Server Address !")
            self._ais_config_error('host')
            self._ais_active = False
            return False
        if not ais_host[0] or not ais_host[1]:
            logger.error("APRS-IS: Connecting to APRS-Server failed! No Server Address !")
            self._ais_config_error('host')
            self._ais_active = False
            return False
        self._ais = APRS_IS(callsign=ais_call,
                               passwd=ais_pass,
                               host=ais_host[0],
                               port=ais_host[1],
                               skip_login=False)
        self._ais_closing = False
        # aprslib logs socket errors itself (ERROR); after our own close() they are expected noise
        if self._ais_log_filter not in self._ais.logger.filters:
            self._ais.logger.addFilter(self._ais_log_filter)
        try:
            self._ais.connect()
        except (aprslib.ConnectionError, aprslib.LoginError, IndexError, OSError) as ex:
            if self._ais_stopped:
                logger.debug(f"APRS-IS: login ended by close: {ex!r}")
            else:
                kind = 'Login Error' if isinstance(ex, aprslib.LoginError) else 'Connection Error'
                log_throttled(logger, logging.ERROR, ('ais_login', kind),
                              f"APRS-IS: Connecting to APRS-Server failed! {kind} !", throttle=self._ais_log_throttle)
                self._ais_event('ais_login_fail' if isinstance(ex, aprslib.LoginError) else 'ais_connect_fail')
            self._ais = None
            return False
        if self._ais_stopped:                   # closed while logging in
            self._close_connection()
            return False

        if ais_filter:
            self._ais.set_filter(ais_filter)
        self._inv_feed.set_ais_filter(ais_filter)
        #self._ais.set_filter('r/0/0/99999')
        # finally:
        #     self.ais.close()
        logger.info("APRS-IS: APRS-Server Login successful")
        self._ais_event('ais_up')
        # self.loop_is_running = True
        return True

    def _watchdog_reset(self):
        self._watchdog_last = time.monotonic() + self._watchdog_wait()

    def _watchdog_wait(self) -> float:
        """ s until the next watchdog check: 60 s, after every reconnect without a line from the server twice as
        long, at most AIS_BACKOFF_MAX_S (B1, audit N8/13: no fixed 60 s hammering of an unreachable server) """
        return min(AIS_BACKOFF_MAX_S, self._parm_watchdog * 2 ** min(self._ais_retries, 10))

    def _watchdog_task(self, run_now=False):
        if not self._ais_active or self._ais_stopped:
            return
        if time.monotonic() < self._watchdog_last and not run_now:
            return
        if self._login_running:                 # a login is on its way (thread ais_rx_task)
            self._watchdog_reset()
            return
        log_throttled(logger, logging.WARNING, 'ais_watchdog', "APRS-IS: Watchdog: No APRS-Server activity detected!",
                      throttle=self._ais_log_throttle)
        self._ais_event('ais_watchdog')
        if self.loop_is_running:
            logger.warning("APRS-IS: Watchdog: Try to close old connection!")
            self._close_connection()
            self._watchdog_last = time.monotonic() + 10
            return
        # R69 (live log): the old thread ais_rx_task must be gone first, else every start fails ('already
        # running') - close its socket once more and wait a little; still there: next round, said throttled
        old = self._rx_thread
        if old is not None and old is not threading.current_thread() and old.is_alive():
            self._close_connection()
            old.join(timeout=OLD_THREAD_JOIN_S)
            if old.is_alive():
                log_throttled(logger, logging.WARNING, 'ais_old_thread',
                              "APRS-IS: Watchdog: the old APRS-IS thread has not ended yet, new login later",
                              throttle=self._ais_log_throttle)
                self._watchdog_last = time.monotonic() + 10
                return
        # the login runs in the new thread (ais_rx_task), never here in the core tasker / GUI (reinit)
        logger.info("APRS-IS: Watchdog: Try reconnecting to APRS-Server !")
        self._ais_retries += 1
        self._watchdog_reset()
        if not self._port_handler.init_aprs_ais(aprs_obj=self):
            log_throttled(logger, logging.ERROR, 'ais_reconnect_fail',
                          "APRS-IS: Watchdog: Failed to reconnecting to APRS-Server!", throttle=self._ais_log_throttle)

    def task(self):
        # self.prio_tasks()
        return self._non_prio_tasks()

    """
    def prio_tasks(self):
        pass
        # self.ais_rx_task()
    """

    def _non_prio_tasks(self):
        if time.monotonic() > self._non_prio_task_timer:
            # self.ais_rx_task()
            # WatchDog
            self._watchdog_task()
            # SMS
            self.aprs_sms.aprs_sms_tasker()
            # Tracer
            self._aprs_tracer.aprs_tracer_tasker()
            # Runtime store
            self._runtime_tasks()
            # Own bulletins (N128)
            self.bln.task()

            self._non_prio_task_timer = time.monotonic() + self._parm_non_prio_task_timer
            return True
        return False

    ################################
    # APRS Server Stuff
    def _connected(self) -> bool:
        ais = self._ais
        return ais is not None and bool(getattr(ais, '_connected', False))

    def ais_rx_task(self):
        """ Thread loop called fm Porthandler Init: login (if not connected), then the consumer """
        self._rx_thread = threading.current_thread()
        if not self._ais_active or self._ais_stopped:
            return
        if not self._connected():
            self._login_running = True
            try:
                logged_in = self._login()
            except Exception as ex:             # never let the thread die with a traceback only
                logger.error(f"APRS-IS: login failed: {ex!r}", exc_info=True)
                logged_in = False
            finally:
                self._login_running = False
            if not logged_in:
                return
        ais = self._ais     # this consumer's own connection (a later login may set a new one)
        if ais is not None:
            if self._ais_active:
                # print("APRS-Consumer start")
                logger.info("APRS-IS: consumer started")
                # while self.loop_is_running:
                self._consumer_ais = ais
                self.loop_is_running = True
                try:
                    ais.consumer(self.callback,
                                       blocking=True,
                                       immortal=False,
                                       raw=False)

                except Exception as ex:
                    if self._ais_closing:
                        logger.debug(f"APRS-IS: consumer ended while closing: {ex!r}")
                    elif isinstance(ex, aprslib.LoginError):
                        logger.error(f"APRS-IS: consumer stopped, login error: {ex}")
                        self._ais_event('ais_login_fail')
                    elif isinstance(ex, (aprslib.ConnectionError, OSError, ValueError)):
                        # server/network side: not our error, the watchdog reconnects
                        logger.warning(f"APRS-IS: consumer stopped, connection lost: {ex!r}")
                        self._ais_event('ais_lost')
                    else:
                        logger.error(f"APRS-IS: consumer stopped: {ex!r}", exc_info=True)
                        self._ais_event('ais_lost')

                # Fehlerjagd r42: only the own connection; a consumer that ends late must neither close the
                # connection of the next login nor clear its loop_is_running
                if self._consumer_ais is ais:
                    self._consumer_ais = None
                    self.loop_is_running = False
                ais.close()
                logger.info("APRS-IS: consumer stopped")

    ################################
    # Built-in APRS server (PRIO 74 stage 1): read only for the programs, no way out
    def srv_apply(self):
        """ (re)start or stop the server after its setting; -> (running, reason). Never touches beacons,
        digi or IGate (no reinit). """
        self.srv_stop()
        cfg = POPT_CFG.get_CFG_aprs_srv()
        if not cfg.get('on'):
            self._srv_problem = 'off'
            return False, 'off'
        from ax25aprs.aprs_server import APRSServer
        from cfg.constant import VER
        srv = APRSServer(cfg, self._srv_name(), on_client_packet=self._srv_client_packet,
                         own_pos=self._own_position, version=VER)
        ok, reason = srv.start()
        self._srv = srv if ok else None
        self._srv_problem = reason
        return ok, reason

    def srv_stop(self):
        srv, self._srv = getattr(self, '_srv', None), None
        if srv is not None:
            srv.stop()

    def srv_status(self) -> dict:
        srv = getattr(self, '_srv', None)
        if srv is None:
            return {'running': False, 'problem': getattr(self, '_srv_problem', '')}
        return srv.status()

    def _srv_name(self) -> str:
        call = str(POPT_CFG.get_CFG_aprs_ais().get('ais_call', '') or '').upper()
        if not call:
            calls = list(POPT_CFG.get_stat_CFG_keys())
            call = str(calls[0]).upper() if calls else 'POPT'
        return call[:9]

    def _own_position(self):
        from fnc.loc_fnc import locator_to_coordinates
        if not self.ais_loc:
            return None
        lat, lon = locator_to_coordinates(self.ais_loc)
        return None if not lat and not lon else (lat, lon)

    def _srv_feed(self, aprs_pack: dict, source: str):
        """ copy of a heard ('rf' / 'is') or own sent packet to the programs; RF gets the IGate q-construct """
        srv = self._srv
        if srv is None:
            return
        raw = str(aprs_pack.get('raw', '') or '')
        head, sep, info = raw.partition(':')
        if not sep or '>' not in head:
            return
        if source == 'rf' and ',q' not in head:
            raw = f"{head},qAR,{srv.name}:{info}"
        elif source == 'own':
            raw = f"{head},qAC,{srv.name}:{info}"
        srv.feed(raw, dict(aprs_pack), source)

    def _srv_client_packet(self, pack: dict, store: bool):
        """ packet of a local/LAN program (server thread). MUSS-2: display and message store only - never an
        ack, an answer, a digi/IGate decision or any other transmission. """
        pack['port_id'] = 'SRV'
        pack['rx_time'] = datetime.now()
        self._ui_publish('aprs_monitor', pack=dict(pack))
        if store:
            self.aprs_sms.srv_msg_rx(pack)

    def _ais_event(self, kind: str):
        """ PRIO 71 A4: one entry of the APRS-IS connection history (memory only, bounded) """
        with self._ais_events_lock:
            self._ais_events.append((time.time(), kind))

    def _ais_config_error(self, reason: str):
        """ L20: APRS-IS is switched on, but the settings cannot log in. Until now only the log said so and
        PoPT never connected. Now a line in the monitor and in the connection history, at most once per hour
        for the same reason (the watchdog tries again every minute). Never raises. """
        allowed, _suppressed = self._ais_cfg_notice.allow(reason or 'cfg')
        if not allowed:
            return
        self._ais_event('ais_config_error')
        try:
            send = getattr(getattr(self._port_handler, 'api', None), 'sysmsg_to_gui', None)
            if send is None:                # headless / tests without core API
                return
            lang = POPT_CFG.get_guiCFG_language()
            what = get_strTab(f'aprs_ais_cfg_err_{reason}', lang) if reason else '?'
            send(get_strTab('aprs_ais_cfg_err', lang).format(what))     # core API: queued for the GUI thread
        except Exception as ex:
            logger.debug(f"APRS-IS: config notice failed: {ex!r}")

    def ais_events(self) -> list:
        """ copy of the APRS-IS connection history [(epoch, kind)], oldest first; kinds: AIS_EVENT_KINDS """
        with self._ais_events_lock:
            return list(self._ais_events)

    def ais_tx(self, ais_pack):
        """ Returns True if the line was handed to the APRS-IS connection """
        ais = self._ais     # one read: other threads may set it to None meanwhile
        if ais is None or not ais_pack:
            return False
        try:
            ais.sendall(ais_pack)
        except aprslib.ConnectionError:
            # Fehlerjagd r42: the socket is shut down (APRS_IS._sendall); a running consumer wakes, ends and
            # clears loop_is_running itself - the watchdog then logs in again. Without a consumer: close here.
            if self._consumer_ais is not ais:
                ais.close()
                self.loop_is_running = False        # no consumer reads this connection
            # no 'del': a concurrent reader (aprs_state, ais_rx_task) must always find the attribute
            if self._ais is ais:
                self._ais = None
            return False
        self._tx_count.add()
        return True

    def _ais_log_filter(self, record):
        """ Filter on the aprslib logger: drops its socket errors while we close the connection; its warnings
        and errors otherwise at most every AIS_LOG_THROTTLE_SEC per text (watchdog retries every minute) """
        if self._ais_closing:
            return False
        if record.levelno < logging.WARNING:
            return True
        return self._ais_log_throttle.allow(('aprslib', record.getMessage()[:120]))[0]

    def ais_close(self):
        """ Final close (PoPT end): no new login afterwards; a login still running ends at once
        (socket shut down) or after its connect timeout (APRS_IS.CONNECT_TIMEOUT) """
        logger.info("APRS-IS: close")
        self._ais_stopped = True
        self._close_connection()
        self.srv_stop()

    def _close_connection(self):
        """ Close the current connection (watchdog: a new login follows) """
        ais = self._ais     # one read: other threads may set it to None meanwhile
        if ais is not None:
            self._ais_closing = True
            consumer_running = self.loop_is_running
            self.loop_is_running = False
            try:
                ais.sendall(" ")
            except Exception:       # aprslib.ConnectionError or a socket error: closing anyway
                pass
            # The consumer thread (ais_rx_task) waits in aprslib's select() without a timeout;
            # close() alone does not wake it on Linux (shutdown hang 30 s). shutdown() does:
            # recv() returns b'', aprslib raises ConnectionDrop and the consumer returns.
            sock = getattr(ais, 'sock', None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:     # socket already closed or never connected: nothing left to wake
                    pass
            # GUI>APRS-14 (vps): never close() under a running consumer. If the consumer reaches select()
            # only after a close() here, nothing wakes it any more (close() of an fd in another thread does
            # not end a select() on Linux). After the shutdown its recv() returns b'' and the consumer
            # closes the socket itself (aprslib consumer and ais_rx_task).
            if not consumer_running:
                ais.close()

    def callback(self, packet):
        """ RX fm APRS-Server"""
        self._ais_retries = 0           # the server answers: back to the normal watchdog time
        self._watchdog_reset()
        self._rx_count.add()
        packet['port_id'] = APRS_INET_PORT_ID
        packet['rx_time'] = datetime.now()
        self._srv_feed(packet, 'is')
        self._infra_note(packet, 'is')

        # === I-Gate IS → RF ===
        new_packet =  self._i_gate.should_gate_to_rf(packet)
        if new_packet is not None:
            new_packet['digi'] = True
            if self.send_APRS_as_UI(new_packet):
                self._i_gate.gated_to_rf(new_packet)

        # datetime.now().strftime('%d/%m/%y %H:%M:%S'),
        self._aprs_process_rx(aprs_pack=packet)

    @property
    def get_ais(self):
        return self._ais

    ################################
    # RX
    def aprs_ax25frame_rx(self, port_id, ax25frame_conf):
        """ RX fm AX25Frame (HF/AXIP); True when the APRS digi repeated it (the port's L2 digi then leaves it:
        one copy only, DG83-7), else None """
        aprs_pack = parse_aprs_fm_ax25frame(
            ax25frame_conf,
            on_error=lambda raw, err: self.mon_stats.add_parse_error(raw, err, port_id,
                                                                     pid_hex=ax25frame_conf.get('pid_hex')))
        if not aprs_pack:
            return
        self._rx_count.add()
        if 'addresse' in aprs_pack:
            aprs_pack['address'] = aprs_pack['addresse']

        aprs_pack['port_id'] = str(port_id)
        aprs_pack['rx_time'] = datetime.now()
        self._srv_feed(aprs_pack, 'rf')
        self._infra_note(aprs_pack, 'rf')

        if aprs_pack.get('popt_fallback', False):
            # only known to the PoPT fallback parser: receive/display only (no IGate, no digi)
            self._aprs_process_rx(aprs_pack=aprs_pack)
            return

        # === I-Gate RF → IS ===
        pack = self._i_gate.should_gate_to_is(dict(aprs_pack))
        if pack is not None:
            self._i_gate.send_full_aprs_to_is(pack)

        # === DIGI ===
        digi_pack = self._digi.handle_rx(dict(aprs_pack))
        if digi_pack:
            digi_pack['digi'] = True
            self.send_APRS_as_UI(digi_pack)

        self._aprs_process_rx(aprs_pack=aprs_pack)
        return True if digi_pack else None

    def _aprs_process_rx(self, aprs_pack):
        if not aprs_pack:
            return False
        self.mon_stats.add_packet(aprs_pack)
        aprs_pack['locator']  = self._get_loc(aprs_pack)
        aprs_pack['distance'] = self._get_loc_dist(aprs_pack.get('locator', ''))
        self.ais_rx_buff.append(aprs_pack)
        self._inv_feed.offer(aprs_pack)
        try:
            self._userdb_feed.offer(aprs_pack)
        except Exception as ex:     # noqa: BLE001 - the User-DB must never stop the APRS RX path
            log_throttled(logger, logging.WARNING, ('aprs_userdb_feed', type(ex).__name__),
                          f'APRS: position not written to the User-DB: {ex!r}')

        # GUI APRS Monitor (S1 U7: UI event, the monitor window collects it in the Tk thread)
        self._ui_publish('aprs_monitor', pack=aprs_pack)

        # Node Tab
        self._aprs_node_tab.node_tab_process_rx(aprs_pack)
        self._track_rx(aprs_pack)
        # Telemetry (receive only)
        self._telemetry_rx(aprs_pack)
        # APRS PN/BULLETIN MSG
        if self.aprs_sms.aprs_sms_rx(aprs_pack=aprs_pack):
            return True
        # APRS Weather
        elif self._aprs_wx.aprs_wx_msg_rx(aprs_pack=aprs_pack):
            return True
        # Tracer
        elif self._tracer_msg_rx(aprs_pack):
            return True
        return False

    def _telemetry_rx(self, aprs_pack):
        """ T# report -> store of the sending station; PARM/UNIT/EQNS/BITS -> definition of the addressee """
        fmt = aprs_pack.get('format', '')
        if fmt == 'telemetry':
            report = parse_report(aprs_pack.get('telemetry_raw', ''))
            if report is not None:
                source = 'IS' if aprs_pack.get('port_id', '') == APRS_INET_PORT_ID else 'RF'
                self.telemetry.add_report(aprs_pack.get('from', ''), report, aprs_pack.get('port_id', ''), source)
        elif fmt == 'telemetry-message':
            self.telemetry.add_definition(aprs_pack.get('addresse', ''), aprs_pack)
        elif isinstance(aprs_pack.get('telemetry'), dict):
            # T3: Base91 telemetry in the comment of a position (aprslib found it); values from the raw
            # info field, so that values not sent stay missing
            raw = str(aprs_pack.get('raw', '') or '')
            report = parse_base91(raw.split(':', 1)[1] if ':' in raw else '')
            if report is not None:
                source = 'IS' if aprs_pack.get('port_id', '') == APRS_INET_PORT_ID else 'RF'
                self.telemetry.add_report(aprs_pack.get('from', ''), report, aprs_pack.get('port_id', ''), source)

    ################################
    # TX
    def send_it(self, pack) -> bool:
        """ Returns True if the packet was handed on (APRS-IS connection or port); the caller decides
        what a failed send means for its message (Fehlerjagd r42: the result was dropped before) """
        if port_id_of(pack.get('port_id')) == APRS_INET_PORT_ID:
            return self._send_APRS_as_AIS(pack)
        return self.send_APRS_as_UI(pack)

    def send_APRS_as_UI(self, pack):
        """ Returns True if the port accepted the UI frame """
        # R69 F1 (live report): port 0 is a port - the falsy test dropped every own packet on port 0 silently
        port_id = port_id_of(pack.get('tx_port'))
        if port_id is None:
            port_id = port_id_of(pack.get('port_id'))
        if port_id is None or port_id == APRS_INET_PORT_ID:
            # Security 432 KANN 1: a call of its own key only for an own call; digi/IGate packets of other
            # stations share one key (one line a minute, however many senders)
            frm = str(pack.get('from', '') or '').upper()
            own = set(self._inventory_own_calls()) | {str(c).upper() for c in POPT_CFG.get_stat_CFG_keys()}
            key = frm[:12] if frm in own else '*'
            log_throttled(logger, logging.WARNING, ('aprs_tx_no_port', key),
                          f"APRS: no radio port for the packet of {pack.get('from', '')!r} "
                          f"(port {pack.get('tx_port', pack.get('port_id'))!r}), not sent")
            return False
        ax_port = self._port_handler.get_all_ports().get(port_id, None)
        if not ax_port:
            return False
        path      = pack.get('path', [])
        msg_text  = pack.get('raw_message_text', '').encode('UTF-8', 'ignore')
        from_call = pack.get('from', '')
        digi      = pack.get('digi', False)
        # N162 (user decision 25.12. via coordination): a digipeated frame keeps its destination,
        # APZPOP (APRS_SW_ID) only in our own packets. Without a valid destination it is not repeated.
        dest      = APRS_SW_ID
        if digi:
            dest = str(pack.get('to', '') or '').upper()
            if not validate_ax25Call(dest):
                logger.warning(f"APRS-DIGI: no valid destination ({dest!r}) in the frame of {from_call}, not repeated")
                return False
        add_str   = f"{dest}"

        for elm in path:
            #elm = elm.replace('*', '')
            if elm.upper() not in ['TCPIP', 'TCPXX']:
                add_str += f" {elm}"

        sent = ax_port.send_UI_frame(
            own_call=from_call,
            add_str=add_str,
            text=msg_text,
            cmd_poll=(False, False),
            digi=digi
        )
        if sent:
            self._tx_count.add()
            logger.debug(f"APRS →RF: {from_call} ({add_str}) auf Port {port_id}")
            if not digi:
                via = ','.join(p for p in path if p.upper() not in ('TCPIP', 'TCPXX'))
                head = f"{from_call}>{APRS_SW_ID}{',' + via if via else ''}"
                self._srv_feed({'raw': f"{head}:{pack.get('raw_message_text', '')}", 'from': from_call,
                                'to': APRS_SW_ID, 'path': list(path)}, 'own')
        else:
            logger.debug(f"APRS →RF: Port {port_id} hat das Frame von {from_call} nicht angenommen")
        return bool(sent)

    def _send_APRS_as_AIS(self, pack):
        # print(f"send_as_AIS : {pack}")
        msg = pack['raw_message_text']
        pack_str = f"{pack['from']}>{pack['to']},TCPIP*:{msg}"
        sent = self.ais_tx(pack_str)
        if sent:
            logger.debug(f"APRS →IS: {pack_str}")
        else:
            logger.debug(f"APRS →IS: not sent (no APRS-IS connection): {pack['from']}>{pack['to']}")
        return bool(sent)

    ##########################
    # WX
    def get_wx_data(self, last_rx_days=1):
        return self._aprs_wx.get_wx_data(last_rx_days)

    def get_wx_data_f_call(self, call: str):
        return self._aprs_wx.get_wx_data_f_call(call)

    def delete_wx_data(self):
        self._aprs_wx.delete_wx_data()

    def get_update_tr(self):
        return self._aprs_wx.get_update_tr()

    def get_update_count(self) -> int:
        return self._aprs_wx.get_update_count()

    #########################################
    # APRS MSG System
    # TX-Stuff
    def send_aprs_text_msg(self, answer_pack, msg='', with_ack=False):
        return self.aprs_sms.send_aprs_text_msg(
            answer_pack=answer_pack,
            msg=msg,
            with_ack=with_ack,
        )

    def send_pn_msg(self, pack, msg, with_ack=False):
        return self.aprs_sms.send_pn_msg(
            pack=pack,
            msg=msg,
            with_ack=with_ack
        )

    # Spooler
    def reset_spooler(self):
        self.aprs_sms.reset_spooler()

    def del_spooler(self):
        self.aprs_sms.del_spooler()

    def get_spooler_buffer(self):
        return self.aprs_sms.get_spooler_buffer()

    def resend_aprs_msg(self, own: str, dest: str, msg_no: str) -> bool:
        """ PRIO 32 M2: send a rejected / given-up message again (user action) """
        return self.aprs_sms.resend_msg(own, dest, msg_no)

    def get_pn_msg_for_call(self, call: str):
        return self.aprs_sms.get_pn_msg_for_call(call)

    # APRS MSG Pool
    def bulletins_mark_read(self) -> int:
        """ E6: the bulletin board was seen (message window) """
        return self.aprs_sms.bulletins_mark_read()

    def bulletin_unread_count(self) -> int:
        return self.aprs_sms.bulletin_unread_count()

    def get_aprs_msg_pool(self):
        return self.aprs_sms.aprs_msg_pool

    def del_pn_msg_pool(self):
        self.aprs_sms.del_pn_msg_pool()

    def del_bl_msg_pool(self):
        self.aprs_sms.del_bl_msg_pool()

    #########################################
    # Beacon Tracer
    def tracer_sendit(self):
        self._aprs_tracer.tracer_sendit()

    def tracer_reset_auto_timer(self, ext_timer=None):
        self._aprs_tracer.tracer_reset_auto_timer(ext_timer)

    def tracer_get_last_send(self):
        return self._aprs_tracer.tracer_get_last_send()

    def _tracer_msg_rx(self, pack):
        return self._aprs_tracer.tracer_msg_rx(pack)

    def tracer_traces_get(self):
        return self._aprs_tracer.tracer_traces_get()

    def tracer_traces_delete(self):
        self._aprs_tracer.tracer_traces_delete()

    def tracer_auto_tracer_set(self, state=None):
        return self._aprs_tracer.tracer_auto_tracer_set(state)

    def tracer_auto_tracer_duration_set(self, dur: int):
        self._aprs_tracer.tracer_auto_tracer_duration_set(dur)

    def tracer_auto_tracer_get_active_timer(self):
        return self._aprs_tracer.tracer_auto_tracer_get_active_timer()

    def tracer_auto_tracer_get_active(self):
        return self._aprs_tracer.tracer_auto_tracer_get_active()

    def tracer_auto_tracer_get_duration(self) -> int:
        return self._aprs_tracer.tracer_auto_tracer_get_duration()

    def tracer_tracer_get_active(self):
        return self._aprs_tracer.tracer_tracer_get_active()

    def get_be_tracer_alarm_hist(self):
        return self._aprs_tracer.get_alarm_hist()

    @property
    def get_be_tracer_active(self):
        return bool(self._aprs_tracer.be_tracer_active)

    def set_be_tracer_active(self, state: bool):
        self._aprs_tracer.be_tracer_active = state

    ############################################
    # Node Tab
    def get_node_tab(self):
        """ Snapshot of the node table (copy) """
        return self._aprs_node_tab.get_node_tab()

    def node_paths(self) -> dict:
        """ E3 (PRIO 73 R4): heard paths per station, copied; see APRSnodeTab.node_paths """
        return self._aprs_node_tab.node_paths()

    def get_node(self, node_id: str) -> dict:
        """ Copy of one node entry ({} if unknown) """
        return self._aprs_node_tab.get_node(node_id)

    def get_symbol_fm_node_tab(self, node_id: str):
        return self._aprs_node_tab.get_symbol_fm_node_tab(node_id)

    def count_stat(self, name: str, n: int = 1):
        """ statistics hour ring (area aprs_traffic): 'msg:*', 'bcn:tx'. Counting only; a counter error is
        logged (throttled) and never reaches the caller """
        try:
            self.mon_stats.hourly.add(name, n)
        except Exception as ex:     # noqa: BLE001 - a counter must not disturb sending or receiving
            APRSmonStats._counter_failed('count_stat', ex)

    def msg_open_count(self) -> int:
        """ own messages waiting for an answer (statistics KPI 'open messages') """
        return self.aprs_sms.msg_open_count()

    def node_info(self, call: str):
        """ APRS tracer T1: {'pos': (lat, lon)|None, 'symbol': (table, code)} of a station, None if unknown """
        call = str(call or '').upper()
        node = self._aprs_node_tab.get_node(call)
        if not node:
            return None
        return {'pos': self._aprs_node_tab.get_position(call), 'symbol': tuple(node.get('symbol') or ('', ''))}

    def _infra_note(self, pack: dict, via: str):
        """ B20: note the IGates/digis of a received path (read only, never raises into the receive path) """
        try:
            own = set(self._inventory_own_calls()) | {str(c).upper() for c in POPT_CFG.get_stat_CFG_keys()}
            self._infra_seen.note_packet(pack.get('from', ''), pack.get('path') or [], via, own)
        except Exception as ex:         # noqa: BLE001 - a bad packet or config must not stop the receive
            logger.debug(f"APRS: infra note failed: {ex!r}")

    def infra_seen(self) -> list:
        """ B20 (USERDB>APRS-5): copy of the IGates/digis seen - [{role, call, source, via, day, last}]; one
        entry per UTC day; via 'rf' / 'is'; bounded (ax25aprs/aprs_infra_seen), memory only, thread safe """
        return self._infra_seen.snapshot()

    def inventory_feed(self):
        """ network inventory supplier (R41 S4): AprsInventoryFeed """
        return self._inv_feed

    def _station_alarm(self, call, src, port, ts, km, direct):
        """ S2 station alarm of the MH (DEV-Statistik, STATISTIK>APRS-15) for APRS over radio. Looked up per
            packet: without station_alarm_heard (older MH) nothing happens. APRS-IS never comes here. """
        if src != 'ARF':
            return False
        get = getattr(self._port_handler, 'get_mh', None)     # the one form for new code (R41, PoPTCore.get_mh)
        mh = get() if callable(get) else None
        fn = getattr(mh, 'station_alarm_heard', None)
        if not callable(fn):
            if mh is not None and not getattr(self, '_alarm_hook_missing_logged', False):
                self._alarm_hook_missing_logged = True      # once per run: the hook is not silently void
                logger.info("APRS: the MH has no station alarm hook (station_alarm_heard), no alarm for APRS-RF")
            return False
        return fn(call, 'aprs_rf', port_id=port, ts=ts, km=km if km and km > 0 else None, direct=direct)

    @staticmethod
    def _inventory_own_calls() -> list:
        """ APRS-IS call and the senders of the enabled beacons """
        calls = [str(POPT_CFG.get_CFG_aprs_ais().get('ais_call', '') or '')]
        calls += [str(cfg.get('be_from', '') or '') for cfg in POPT_CFG.get_APRS_beacon_cfg().values()
                  if isinstance(cfg, dict) and cfg.get('be_from', 'NOCALL') != 'NOCALL']
        return [c.upper() for c in calls if c]

    def tracer_model(self):
        """ APRS tracer T1: the model of beacon runs and echoes (thread safe, getters return copies) """
        return self._aprs_tracer.model

    def node_position(self, call: str):
        """ PRIO 32 M5: position of a station (node table) for the route view, None if unknown """
        return self._aprs_node_tab.get_position(call)

    def map_rows(self):
        """ PRIO 66: (nodes, objects) copies for the web map, see ax25aprs/aprs_map.py """
        return self._aprs_node_tab.map_rows()

    def _track_rx(self, aprs_pack: dict):
        """ position of a station or object -> its track (received data only) """
        if not self.tracks.enabled or 'latitude' not in aprs_pack:
            return
        ident = aprs_pack.get('object_name', '') if aprs_pack.get('format', '') == 'object' else aprs_pack.get('from', '')
        rx_time = aprs_pack.get('rx_time')
        ts = rx_time.timestamp() if hasattr(rx_time, 'timestamp') else time.time()
        self.tracks.add(str(ident or '').strip(), ts, aprs_pack.get('latitude'), aprs_pack.get('longitude'))

    def set_track_limits(self, limits: tuple):
        """ settings tab: (points, age_s, max_ids), at once without reinit """
        self.tracks.set_limits(limits)

    def map_tracks(self, ids, max_age_s=None) -> dict:
        """ APRS>WEB-3: read-only tracks for the web map (ax25aprs/aprs_map.aprs_map_tracks) """
        from .aprs_map import aprs_map_tracks
        return aprs_map_tracks(self, ids, max_age_s=max_age_s)

    def map_track(self, call, max_age_s=None, max_points=200) -> dict:
        """ WEB>APRS-6: read-only track of one station for the web map (aprs_map.aprs_map_track) """
        from .aprs_map import aprs_map_track
        return aprs_map_track(self, call, max_age_s=max_age_s, max_points=max_points)

    def map_snapshot(self, bbox=None, max_age_s=7200, limit=2000) -> dict:
        """ PRIO 66: read-only snapshot for the web map (ax25aprs/aprs_map.aprs_map_snapshot) """
        from .aprs_map import aprs_map_snapshot
        return aprs_map_snapshot(self, bbox=bbox, max_age_s=max_age_s, limit=limit)

    def get_obj_tab(self):
        return self._aprs_node_tab.get_obj_tab()

    def get_igates_tab(self):
        return self._aprs_node_tab.get_igate_tab()

    ############################################
    # Digi/IGate Mon
    ############################################
    # State for status displays (system schema, DEV-GUI)
    def aprs_state(self):
        """ Read-only snapshot, no Tk, no DB, callable from any thread (cheap, polled every 2 s).
        Contract with DEV-GUI (system schema, GUI>APRS-4); no server name, address or passcode.

        igate:            'off' | 'connecting' | 'up'   (APRS-IS connection)
        igate_active:     IGate switched on (and a call is set)
        rf_to_is:         IGate forwards RF -> Internet
        is_to_rf:         IGate forwards Internet -> RF (effective)
        is_to_rf_locked:  switched on in the config, but locked (user decision, until round A3)
        rf_to_is_pkts / is_to_rf_pkts:    packets per direction since start
        rf_to_is_10min / is_to_rf_10min:  packets per direction in the last 10 minutes
        beacon:           'ok' if at least one beacon is enabled, else 'off'; beacons: number enabled
        digi:             digipeater enabled
        rx_per_min / tx_per_min: APRS packets received / accepted for sending in the last 60 s (RF + IS)
        """
        if not self._ais_active:
            ais = 'off'
        elif getattr(self, '_ais', None) is not None and self.loop_is_running:
            ais = 'up'
        else:
            ais = 'connecting'
        igate = self._i_gate.igate_state()
        beacons = self._get_beacons_enabled()
        return MappingProxyType({
            'igate':           ais,
            'igate_active':    igate['active'],
            'rf_to_is':        igate['rf_to_is'],
            'is_to_rf':        igate['is_to_rf'],
            'is_to_rf_locked': igate['is_to_rf_locked'],
            'rf_to_is_pkts':   igate['rf_to_is_pkts'],
            'is_to_rf_pkts':   igate['is_to_rf_pkts'],
            'rf_to_is_10min':  igate['rf_to_is_10min'],
            'is_to_rf_10min':  igate['is_to_rf_10min'],
            'beacon':          'ok' if beacons else 'off',
            'beacons':         beacons,
            'digi':            self._digi.is_enabled,
            'rx_per_min':      self._rx_count.count(60),
            'tx_per_min':      self._tx_count.count(60),
        })

    def _get_beacons_enabled(self) -> int:
        """ Number of enabled beacons, recounted at most every APRS_STATE_BEACON_RECOUNT s """
        now = time.time()
        if now >= self._beacons_count_time:
            self._beacons_enabled = self._count_enabled_beacons()
            self._beacons_count_time = now + APRS_STATE_BEACON_RECOUNT
        return self._beacons_enabled

    @staticmethod
    def _count_enabled_beacons() -> int:
        return sum(1 for cfg in POPT_CFG.get_APRS_beacon_cfg().values()
                   if cfg.get('be_enabled', False) and cfg.get('be_from', 'NOCALL') != 'NOCALL')

    def get_igate_mon(self):
        return self._i_gate.get_igate_mon_buf()

    def get_digi_mon(self):
        return self._digi.get_digi_mon_buf()

    def get_decisions(self, raw: str) -> dict:
        """ G4 (display only): what the own IGate / digi decided for this RAW, oldest first:
        {'igate': [(epoch, code, detail), ...], 'digi': [...]} """
        out = {}
        for name, obj in (('igate', self._i_gate), ('digi', self._digi)):
            log = getattr(obj, 'decisions', None)
            out[name] = log.get(raw) if log is not None else []
        return out
    ############################################
    # GUI
    def gui_add_igate_mon_pack(self, aprs_pack: dict):
        self._ui_publish('aprs_tree', tree='igate', pack=aprs_pack)

    def gui_add_digi_mon_pack(self, aprs_pack: dict):
        self._ui_publish('aprs_tree', tree='digi', pack=aprs_pack)

    def _ui_publish(self, kind: str, **fields):
        """ S1 U7: the APRS core never calls a window; it publishes (core/ui_port), any thread, never raises """
        ev = getattr(self._port_handler, 'ui_events', None)
        if ev is not None:
            ev.publish(kind, **fields)
    ############################################
    # Helper
    def _get_userDB(self):
        try:
            return self._port_handler.get_userDB()
        except Exception as ex:
            logger.error(ex)
            return None

    def _get_loc(self, aprs_pack):
        lat = aprs_pack.get('latitude', None)
        lon = aprs_pack.get('longitude', None)
        if lat is not None and lon is not None:
            return coordinates_to_locator(
                aprs_pack.get('latitude', 0),
                aprs_pack.get('longitude', 0)
            )
        user_db = self._get_userDB()

        db_ent = user_db.get_entry(aprs_pack.get('from', ''), add_new=False)
        if db_ent:
            return db_ent.LOC
        return ''

    def _get_loc_dist(self, locator):
        if self.ais_loc and locator:
            return locator_distance(locator, self.ais_loc)
        return -1
