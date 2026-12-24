import threading
import time
from collections import deque

from ax25.ax25_util.ax25Statistics import get_dx_tx_alarm_his_pack
from ax25aprs.aprs_dec import get_last_digi_fm_path, parse_aprs_fm_aprsframe
from ax25aprs.aprs_constant import APRS_SW_ID, APRS_TRACER_COMMENT
from ax25aprs.aprs_runtime import get_runtime, put_if_changed
from ax25aprs.aprs_tracer_model import TracerModel, tracer_limits, tracer_stamp
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.loc_fnc import decimal_degrees_to_aprs



# CORE>APRS-4 check of all APRS tables: traces (keys, 100 packets each) and the alarm history get a limit
TRACER_MAX_TRACES = 500
TRACER_MAX_ALARM_HIST = 2000


def _drop_oldest(tab: dict, limit: int):
    """ dicts keep the insertion order: the first keys are the oldest """
    while len(tab) > limit:
        tab.pop(next(iter(tab)))

class APRSTracer:
    def __init__(self, aprs_main, port_handler):
        logger.info("APRS-Tracer: Init")
        self._aprs_main     = aprs_main
        self._port_handler  = port_handler

        self._ais_cfg   = POPT_CFG.get_CFG_aprs_ais()
        # Guards traced packets and alarm history: RX threads add, tasker/GUI/close read (review S5)
        self._lock      = threading.RLock()
        # Packet Pool (runtime data: data/aprs_runtime.popt)
        self._be_tracer_traced_packets  = get_runtime('be_tracer_traced_packets', {}) or {}
        self.be_tracer_alarm_hist       = get_runtime('be_tracer_alarm_hist', {}) or {}
        # Control vars
        # self._be_tracer_is_alarm = False
        self._be_tracer_tx_trace_packet = ''
        self._be_tracer_tx_rtt          = time.time()
        self._be_tracer_interval_timer  = time.time()
        """ Load CFGs and Init (Login to APRS-Server) """
        self.be_tracer_active       = self._ais_cfg.get('be_tracer_active', False)
        self.be_auto_tracer_active  = self._ais_cfg.get('be_auto_tracer_active', False)
        self._be_auto_tracer_timer  = 0

        self._get_userDB = lambda : self._port_handler.get_userDB()
        # T1: beacon runs and their echoes (RF / APRS-IS apart), ways and statistics; old data taken over once (T4)
        self.model = TracerModel(tracer_limits(self._ais_cfg), station=self._station_info, home=self._home_pos)
        if not self.model.restore(get_runtime('be_tracer_model', {}) or {}):
            try:
                taken = self.model.import_legacy(self._be_tracer_traced_packets)
            except Exception as ex:     # old data must never stop the APRS start
                logger.warning(f"APRS-Tracer: old traces not taken over: {ex}")
            else:
                if taken:
                    logger.info(f"APRS-Tracer: {taken} old echoes taken over")

    def _station_info(self, call):
        """ position and symbol of a station from the APRS node table (read only, F3) """
        node_info = getattr(self._aprs_main, 'node_info', None)
        return node_info(call) if callable(node_info) else None

    def _home_pos(self):
        lat, lon = self._ais_cfg.get('ais_lat', 0.0), self._ais_cfg.get('ais_lon', 0.0)
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            return None
        return None if (lat, lon) == (0.0, 0.0) else (lat, lon)

    # ==========
    def reinit(self):
        self._ais_cfg = POPT_CFG.get_CFG_aprs_ais()
        #self._be_tracer_traced_packets = self._ais_cfg.get('be_tracer_traced_packets', {})
        #self.be_tracer_alarm_hist      = self._ais_cfg.get('be_tracer_alarm_hist', {})

        self._be_tracer_tx_trace_packet = ''
        self._be_tracer_tx_rtt          = time.time()
        self._be_tracer_interval_timer  = time.time()
        self.model.set_limits(*tracer_limits(self._ais_cfg))

    def save_param(self):
        logger.info("APRS-Tracer: Save Conf")
        ais_cfg = POPT_CFG.get_CFG_aprs_ais()
        ais_cfg['be_tracer_active']         = bool(self.be_tracer_active)
        ais_cfg['be_auto_tracer_duration']  = int(self._ais_cfg['be_auto_tracer_duration'])
        POPT_CFG.set_CFG_aprs_ais(ais_cfg)
        self.save_runtime()

    def save_runtime(self):
        """ Traced packets and alarm history into the APRS runtime store (only if changed) """
        traces, alarm_hist = self._snapshot()
        return put_if_changed(be_tracer_traced_packets=traces, be_tracer_alarm_hist=alarm_hist,
                              be_tracer_model=self.model.snapshot())

    def _snapshot(self):
        """ Copies of traced packets (deques) and alarm history, taken under the tracer lock """
        with self._lock:
            traces = {k: deque(v, maxlen=getattr(v, 'maxlen', None) or 100)
                      for k, v in self._be_tracer_traced_packets.items()}
            return traces, dict(self.be_tracer_alarm_hist)

    # ==========
    def aprs_tracer_tasker(self):
        # Send Tracer Beacon in intervall
        # self._update_gui_icon()
        if self.be_tracer_active:
            if time.time() > self._be_tracer_interval_timer:
                # print("TRACER TASKER")
                self.tracer_sendit()
                return
        if self.be_auto_tracer_active:
            if not self._ais_cfg.get('be_auto_tracer_duration', 60):
                return
            if time.time() > self._be_auto_tracer_timer:
                return
            if time.time() > self._be_tracer_interval_timer:
                self.tracer_sendit()
                return
    # ==========

    def _tracer_build_msg(self):
        # !5251.12N\01109.78E-27.235MHz P.ython o.ther P.acket T.erminal (PoPT)
        ais_cfg = POPT_CFG.get_CFG_aprs_ais()
        lat, lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)
        coordinate = decimal_degrees_to_aprs(lat, lon)
        rtt_timer = time.time()
        self._be_tracer_tx_rtt = rtt_timer
        return f'={coordinate[0]}/{coordinate[1]}%{APRS_TRACER_COMMENT} #{self._aprs_main.ais_loc}#{rtt_timer}#'
        # _aprs_msg = _aprs_msg.replace('`', '')

    def _tracer_build_pack(self):
        port_id         = int(self._ais_cfg.get('be_tracer_port', 0))
        station_call    = str(self._ais_cfg.get('be_tracer_station', 'NOCALL'))
        wide_c = self._ais_cfg.get('be_tracer_wide', 1)
        wide = f'WIDE{wide_c}-{wide_c}'
        path = ','.join(list(self._ais_cfg.get('be_tracer_via', [])) + [wide])
        # dest = APRS_SW_ID
        if station_call not in self._port_handler.api.get_stat_calls_fm_port(port_id):
            return {}
        add_str = f'{station_call}>{APRS_SW_ID},{path}:'
        msg = self._tracer_build_msg()
        aprs_raw = add_str + msg
        aprs_pack = parse_aprs_fm_aprsframe(aprs_raw)
        if not aprs_pack:
            return {}
        aprs_pack['port_id'] = str(port_id)
        aprs_pack['raw_message_text'] = msg
        return aprs_pack

    def tracer_sendit(self):
        if self._ais_cfg.get('be_tracer_station', 'NOCALL') != 'NOCALL':
            pack = self._tracer_build_pack()
            if pack.get('raw_message_text', '') and pack.get('comment', ''):
                self._be_tracer_tx_trace_packet = pack.get('comment', '')
                self._aprs_main.send_APRS_as_UI(pack)
                self._tracer_reset_timer()
                # T1: only noted for the echo statistics, sending is unchanged
                self.model.sent(self._be_tracer_tx_rtt, pack.get('port_id'), pack.get('path', []))
                # print(self._tracer_build_msg())

    def _tracer_reset_timer(self):
        self._be_tracer_interval_timer = time.time() + (60 * self._ais_cfg.get('be_tracer_interval', 5))

    def tracer_reset_auto_timer(self, ext_timer=None):
        if ext_timer is None:
            self._be_auto_tracer_timer = time.time() + (self._ais_cfg.get('be_auto_tracer_duration', 60) * 60)
        else:
            self._be_auto_tracer_timer = ext_timer + (self._ais_cfg.get('be_auto_tracer_duration', 60) * 60)

    def tracer_get_last_send(self):
        return time.time() - (self._be_tracer_interval_timer - (60 * self._ais_cfg.get('be_tracer_interval', 5)))

    def tracer_msg_rx(self, pack):
        if pack.get("from", '') != self._ais_cfg.get('be_tracer_station', 'NOCALL'):
            return False
        # F1/F2: echoes of every beacon we know (not only the last one), stamp read by pattern
        if tracer_stamp(pack.get('comment', '')) is None:
            return False
        run_id, copy = self.model.add_echo(pack)
        if run_id is None:
            return False
        if copy is not None:
            self._tracer_add_traced_packet(pack, copy)      # old table (MH tab, CLI) until the new window
        return True

    @staticmethod
    def _tracer_get_rtt_fm_pack(pack):
        """ send time stamp of the beacon (F2: by pattern, so a changed own locator does not matter) """
        return tracer_stamp(pack.get('comment', '')) or 0

    def _tracer_add_traced_packet(self, pack, copy=None):
        """ old trace table, keyed by path; copy: the echo as the model sees it (RF digis, IGate, distance) """
        k = pack.get('path', [])
        if not k:
            return False
        k = str(k)
        if copy is not None:
            pack['rtt'] = copy['rtt']
        else:
            pack_rtt = self._tracer_get_rtt_fm_pack(pack)
            if not pack_rtt:
                return False
            pack['rtt'] = time.time() - pack_rtt
        path = pack.get('path', [])
        call = (copy or {}).get('last_digi') or (copy or {}).get('igate') or pack.get('via', '')
        if not call and path and copy is None:
            call = get_last_digi_fm_path(pack)
        if call:
            pack['call'] = str(call)

            loc = ''
            dist = 0
            user_db = self._get_userDB() if self._port_handler else None
            # F3: only read, no new user DB entry for every digi and IGate
            user_db_ent = user_db.get_entry(call_str=call, add_new=False) if user_db else None
            if user_db_ent:
                loc = user_db_ent.LOC
                dist = user_db_ent.Distance
            if copy is not None and copy.get('dist_km') is not None and call == copy.get('last_digi'):
                dist = copy['dist_km']          # node table position is the better one
            pack['distance'] = dist
            pack['locator'] = loc
            pack['tr_alarm'] = self._tracer_check_alarm(pack, copy)
            with self._lock:
                if k in self._be_tracer_traced_packets.keys():
                    self._be_tracer_traced_packets[k].append(pack)
                else:
                    self._be_tracer_traced_packets[k] = deque([pack], maxlen=100)
                    _drop_oldest(self._be_tracer_traced_packets, TRACER_MAX_TRACES)
            # print(f'Tracer RX dict: {self.be_tracer_traced_packets}')
            # self._tracer_check_alarm(pack)
            # self._tracer_update_gui()
            return True
        return False

    def _tracer_check_alarm(self, pack, copy=None):
        if not self._ais_cfg.get('be_tracer_alarm_active', False):
            return False
        alarm_range = self._ais_cfg.get('be_tracer_alarm_range', 50)
        if copy is not None:
            # F5 / decision T6: only RF digis count, the IGate of an APRS-IS echo is info only
            if not self.model.alarm_check(copy, alarm_range):
                return False
            far = [d for d in copy['digis'] if d.get('dist_km') is not None and d['dist_km'] >= float(alarm_range)]
            digi = far[-1]
            idx = copy['digis'].index(digi)
            via = copy['digis'][idx - 1]['call'] if idx else ''
            if self._port_handler:
                self._port_handler.api.set_tracerAlarm(True)
            self._tracer_add_alarm_hist(dict(pack, call=digi['call'], distance=digi['dist_km']), via=via)
            return True
        dist = pack.get('distance', 0)
        if dist >= alarm_range:
            # self._be_tracer_is_alarm = True
            if self._port_handler:
                self._port_handler.api.set_tracerAlarm(True)
            self._tracer_add_alarm_hist(pack)
            return True
        return False

    def _tracer_add_alarm_hist(self, aprs_pack, via=None):
        if via is None:                 # F4: with an echo of the model, via is the RF digi before the alarm digi
            via = ''
            if aprs_pack.get('via', ''):
                if aprs_pack.get('path', []):
                    via = get_last_digi_fm_path(aprs_pack)
            else:
                via_list = []
                for _digi in aprs_pack.get('path', []):
                    if '*' == _digi[-1]:
                        via_list.append(str(_digi))
                if len(via_list) > 1:
                    via = via_list[-2]

        hist_struc = get_dx_tx_alarm_his_pack(
            port_id=aprs_pack.get('port_id', -1),
            call_str=aprs_pack.get('call', ''),
            via=via,
            path=aprs_pack.get('path', []),
            locator=aprs_pack.get('locator', ''),
            distance=aprs_pack.get('distance', -1),
            typ='TRACE',
        )
        with self._lock:
            key = str(hist_struc['key'])
            self.be_tracer_alarm_hist.pop(key, None)        # newest last, so the oldest go first
            self.be_tracer_alarm_hist[key] = dict(hist_struc)
            _drop_oldest(self.be_tracer_alarm_hist, TRACER_MAX_ALARM_HIST)

    def tracer_traces_get(self):
        """ Copy of the traced packets (GUI iterates it while RX threads add) """
        return self._snapshot()[0]

    def get_alarm_hist(self):
        """ Copy of the alarm history """
        return self._snapshot()[1]

    def tracer_traces_delete(self):
        with self._lock:
            self._be_tracer_traced_packets = {}
        self.model.clear()

    def tracer_auto_tracer_set(self, state=None):
        if self.be_tracer_active:
            self.be_auto_tracer_active = False
            return False
        if state is None:
            self.be_auto_tracer_active = not self.be_auto_tracer_active
            self.tracer_reset_auto_timer()
            return bool(self.be_auto_tracer_active)
        self._be_auto_tracer_timer = 0
        self.be_auto_tracer_active = state
        return bool(self.be_auto_tracer_active)

    def tracer_auto_tracer_duration_set(self, dur: int):
        self._ais_cfg['be_auto_tracer_duration'] = dur
        self.save_param()

    def tracer_auto_tracer_get_active_timer(self):
        return self._be_auto_tracer_timer

    def tracer_auto_tracer_get_duration(self) -> int:
        """ minutes the auto tracer runs (S2 facade, aprs.state) """
        try:
            return int(self._ais_cfg.get('be_auto_tracer_duration', 60))
        except (TypeError, ValueError):
            return 0

    def tracer_auto_tracer_get_active(self):
        return self.be_auto_tracer_active

    def tracer_tracer_get_active(self):
        return self.be_tracer_active

