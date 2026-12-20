"""
    PoPT - AX.25 port statistics

    Per port and minute: frame type counters and byte counters, written to the SQL
    table PortStatistic; a 10 second bandwidth history (last 10 minutes) for the
    GUI bandwidth plot; cumulative RX/TX byte/frame counters for the routing
    traffic monitor.

    Threads
      * add_frame()          core tasker thread (via MH.mh_task)
      * count_port_bytes()   port threads (RX in MH.mh_input, TX in ax25Port.tx_out)
      * get_*()              GUI / CLI / routing threads
"""
import threading
from collections import deque
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from cfg.logger_config import logger

BW_BUCKET_SEC = 10
BW_BUCKETS = 60

FRAME_TYPES = ('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UI', 'UA', 'FRMR')


def get_port_stat_struct(minute: datetime = None):
    minute = minute or datetime.now().replace(second=0, microsecond=0)
    struct = {'N_pack': 0}
    struct.update({flag: 0 for flag in FRAME_TYPES})
    struct.update({f'n_{flag}': 0 for flag in FRAME_TYPES})
    struct['DATA_W_HEADER'] = 0
    struct['DATA'] = 0
    struct['time'] = str(minute.strftime(SQL_TIME_FORMAT))
    return struct


class PortStatistic:
    def __init__(self):
        self._db                = None
        self._lock              = threading.Lock()
        self._stat_buf          = {}        # port_id -> get_port_stat_struct()
        self._stat_minute       = datetime.now().replace(second=0, microsecond=0)
        self._bandwidth         = {}        # port_id -> deque of bytes per 10 s bucket
        self._bw_bucket         = None      # index of the current 10 s bucket
        self._port_bytes_lock   = threading.Lock()
        self._port_bytes        = {}        # port_id -> [rx_bytes, tx_bytes, rx_frames, tx_frames]

    def set_DB(self, sql_db):
        self._db = sql_db or None

    # ---- input (core tasker thread) -------------------------------------------
    def add_frame(self, port_id: int, ax_frame: dict):
        with self._lock:
            self._check_minute()
            self._add_to_minute(port_id, ax_frame)
            self._add_to_bandwidth(port_id, ax_frame)

    def _check_minute(self):
        """ Flush the counters of the previous minute to the DB.
        Compares the full minute timestamp (the old code only compared minute()
        and merged two minutes exactly one hour apart). """
        if not self._db:
            return
        now_min = datetime.now().replace(second=0, microsecond=0)
        if now_min == self._stat_minute:
            return
        buf, self._stat_buf = self._stat_buf, {}
        self._stat_minute = now_min
        for port_id, data_struc in buf.items():
            data_struc = dict(data_struc)
            data_struc['port_id'] = port_id
            self._db.PortStat_insert_data(data_struc)

    def _add_to_minute(self, port_id: int, ax_frame: dict):
        stat = self._stat_buf.get(port_id)
        if stat is None:
            stat = self._stat_buf[port_id] = get_port_stat_struct()
        raw_len = len(ax_frame.get('ax25_raw', b''))
        flag = ax_frame.get('ctl_flag', '')
        if flag in FRAME_TYPES:
            stat[flag] += raw_len
            stat[f'n_{flag}'] += 1
        stat['N_pack'] += 1
        stat['DATA_W_HEADER'] += raw_len
        view = ax_frame.get('eax')     # EAX frame of other stations: modulo-128 reading (P0); counts stay
        stat['DATA'] += (view or ax_frame).get('payload_len', 0)

    def _add_to_bandwidth(self, port_id: int, ax_frame: dict):
        rx_time = ax_frame.get('rx_time') or datetime.now()
        bucket = int(rx_time.timestamp() // BW_BUCKET_SEC)
        if port_id not in self._bandwidth:
            self._bandwidth[port_id] = deque([0] * BW_BUCKETS, maxlen=BW_BUCKETS)
        if self._bw_bucket is None:
            self._bw_bucket = bucket
        elif bucket > self._bw_bucket:
            # advance all ports; at most one full history of empty buckets
            new_buckets = min(bucket - self._bw_bucket, BW_BUCKETS)
            for history in self._bandwidth.values():
                history.extend([0] * new_buckets)
            self._bw_bucket = bucket
        # frames from an older bucket (clock jump, delayed RX) count to the current one
        self._bandwidth[port_id][-1] += len(ax_frame.get('ax25_raw', b''))

    def count_port_bytes(self, port_id: int, size: int, tx: bool):
        """Port threads: AX.25 frame bytes on a port (RX from mh_input, TX from ax25Port.tx_out)."""
        with self._port_bytes_lock:
            counter = self._port_bytes.setdefault(int(port_id), [0, 0, 0, 0])
            counter[1 if tx else 0] += int(size)
            counter[3 if tx else 2] += 1

    # ---- output ---------------------------------------------------------------
    def get_port_byte_counters(self) -> dict:
        """Any thread: {port_id: (rx_bytes, tx_bytes, rx_frames, tx_frames)} since start (incl. own TX)."""
        with self._port_bytes_lock:
            return {port_id: tuple(values) for port_id, values in self._port_bytes.items()}

    def get_bandwidth(self, port_id, baud=1200):
        """ Load in % per 10 s bucket, newest first (60 values). """
        with self._lock:
            history = self._bandwidth.get(port_id)
            raw = list(history) if history is not None else []
        if not raw:
            return [0.0] * BW_BUCKETS
        raw = raw[-BW_BUCKETS:]
        raw += [0] * (BW_BUCKETS - len(raw))
        max_bytes_10s = (baud / 8.0) * BW_BUCKET_SEC
        if max_bytes_10s <= 0:
            return [0.0] * BW_BUCKETS
        return list(reversed([min((b / max_bytes_10s) * 100.0, 100.0) for b in raw]))

    # ---- DB access ------------------------------------------------------------
    def save(self):
        """ Write the counters of the running minute (autosave, program end) and start them anew.
        The buffer is cleared, so the minute flush only writes what came after the save: a minute
        may get two partial rows, but no frame is counted twice (F1). """
        if not self._db:
            return
        with self._lock:
            buf, self._stat_buf = self._stat_buf, {}
        for port_id, data_struc in buf.items():
            data_struc = dict(data_struc)
            data_struc['port_id'] = port_id
            self._db.PortStat_insert_data(data_struc)

    def get_data_by_port(self, port_id: int):
        if not self._db:
            return []
        return self._db.PortStat_get_data_f_port(port_id) or []

    def get_data_by_port_range(self, port_id: int, since_dt: datetime, to_dt: datetime = None):
        if not self._db:
            return []
        return list(self._db.PortStat_get_data_f_port_range(port_id, since_dt, to_dt) or [])

    def reset(self):
        if not self._db:
            return
        logger.info('PortStatistic: reset (DB data deleted)')
        self._db.PortStat_delete_data()
