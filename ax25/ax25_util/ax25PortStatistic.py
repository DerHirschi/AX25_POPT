"""
    PoPT - AX.25 port statistics

    Per port and minute: frame type counters and byte counters, written to the SQL
    table PortStatistic; a 10 second bandwidth history (last 10 minutes) for the
    GUI bandwidth plot; cumulative RX/TX byte/frame counters for the routing
    traffic monitor.

    Threads
      * add_frame()          core tasker thread (via MH.mh_task); the rows of a finished minute go to a queue
      * PortStat-Writer      writes the queued minute rows into the database (own thread, U3 r42: inserting
                             them in the tasker at the first frame of each minute held it 0.35-1.5 s); also the
                             run time of PoPT (StatUptime: one row per run, last_seen every UPTIME_BEAT_S) - the
                             statistics tell 'PoPT was off' (gap) from 'nothing on the channel' (0 %) with it
      * count_port_bytes()   port threads (RX in MH.mh_input, TX in ax25Port.tx_out)
      * get_*()              GUI / CLI / routing threads
"""
import logging
import threading
import time
from collections import deque
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.stat_batch import holding

BW_BUCKET_SEC = 10
BW_BUCKETS = 60
PENDING_MAX = 20000     # minute rows waiting for the database (one per port and minute); older ones are dropped
WRITER_IDLE_S = 5.0     # the writer looks at the queue at least this often
UPTIME_BEAT_S = 60.0    # StatUptime.last_seen of this run is moved on this often (writer thread)
BW_CLOCK_BACK = 3       # the clock stood this many buckets behind the history: it was set back (NTP step)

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
        self._bw_gen            = 0         # +1 at every new frame or bucket change (GUI: redraw only then)
        self._clock             = time.time
        self._port_bytes_lock   = threading.Lock()
        self._port_bytes        = {}        # port_id -> [rx_bytes, tx_bytes, rx_frames, tx_frames]
        self._pending           = deque()   # minute rows (dicts with port_id) for the database, oldest first
        self._write_lock        = threading.Lock()      # one writer at a time: rows keep their order
        self._wake              = threading.Event()
        self._writer            = None
        self._dropped           = 0
        self._uptime_id         = None      # StatUptime row of this run
        self._uptime_next       = 0.0       # time.monotonic() of the next heartbeat
        self._uptime_lock       = threading.Lock()      # writer thread and save() (one start row per run)
        self._kick_lock         = threading.Lock()      # writer start/end and its wake flag (no lost wake-up)

    def set_DB(self, sql_db):
        self._db = sql_db or None
        if self._db and callable(getattr(self._db, 'stat_uptime_start', None)):
            self._kick_writer()             # the run time is recorded from now on, also without traffic

    def tick(self):  # TASKER (MH task, every round)
        """ Wakes the writer when the run time heartbeat is due; costs one time compare otherwise. """
        if self._db is not None and time.monotonic() >= self._uptime_next \
                and callable(getattr(self._db, 'stat_uptime_start', None)):
            self._kick_writer()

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
        self._queue_rows(buf)
        self._kick_writer()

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
        self._clock_back_bw()
        self._advance_bw(bucket)
        # frames from an older bucket (clock jump, delayed RX) count to the current one
        self._bandwidth[port_id][-1] += len(ax_frame.get('ax25_raw', b''))
        self._bw_gen += 1

    def _advance_bw(self, bucket: int):
        """ (lock held) move all ports on to bucket; at most one full history of empty buckets """
        if self._bw_bucket is None:
            self._bw_bucket = bucket
        elif bucket > self._bw_bucket:
            new_buckets = min(bucket - self._bw_bucket, BW_BUCKETS)
            for history in self._bandwidth.values():
                history.extend([0] * new_buckets)
            self._bw_bucket = bucket
            self._bw_gen += 1

    def _clock_back_bw(self):
        """ (lock held) the wall clock was set back: continue the history from the new time with a fresh
        bucket (before, every frame went into one bucket until the clock caught up again - shown as 100 %) """
        if self._bw_bucket is None:
            return
        now_bucket = int(self._clock() // BW_BUCKET_SEC)
        if now_bucket < self._bw_bucket - BW_CLOCK_BACK:
            for history in self._bandwidth.values():
                history.append(0)
            self._bw_bucket = now_bucket
            self._bw_gen += 1

    def _bw_raw(self, port_id) -> list:
        """ (lock held) bytes per bucket, oldest first, up to now: without traffic the buckets move on as
        well (the plot showed the last load for ever, PRIO 30 B1) """
        if self._bw_bucket is not None:
            self._clock_back_bw()
            self._advance_bw(int(self._clock() // BW_BUCKET_SEC))
        history = self._bandwidth.get(port_id)
        raw = list(history)[-BW_BUCKETS:] if history is not None else []
        return [0] * (BW_BUCKETS - len(raw)) + raw

    def count_port_bytes(self, port_id: int, size: int, tx: bool):
        """Port threads: AX.25 frame bytes on a port (RX from mh_input, TX from ax25Port.tx_out)."""
        with self._port_bytes_lock:
            counter = self._port_bytes.setdefault(int(port_id), [0, 0, 0, 0])
            counter[1 if tx else 0] += int(size)
            counter[3 if tx else 2] += 1
        if tx:
            self._add_tx_to_minute(int(port_id), int(size))

    def _add_tx_to_minute(self, port_id: int, size: int):
        """ own TX into the minute row of the port (S2c: tx_bytes/tx_frames, PortStatTx of DEV-DB) """
        with self._lock:
            self._check_minute()
            stat = self._stat_buf.get(port_id)
            if stat is None:
                stat = self._stat_buf[port_id] = get_port_stat_struct()
            stat['tx_bytes'] = stat.get('tx_bytes', 0) + size
            stat['tx_frames'] = stat.get('tx_frames', 0) + 1

    # ---- output ---------------------------------------------------------------
    def get_port_byte_counters(self) -> dict:
        """Any thread: {port_id: (rx_bytes, tx_bytes, rx_frames, tx_frames)} since start (incl. own TX)."""
        with self._port_bytes_lock:
            return {port_id: tuple(values) for port_id, values in self._port_bytes.items()}

    @staticmethod
    def _percent(raw: list, baud) -> list:
        max_bytes_10s = (float(baud or 0) / 8.0) * BW_BUCKET_SEC
        if max_bytes_10s <= 0:
            return [0.0] * len(raw)
        return [min((b / max_bytes_10s) * 100.0, 100.0) for b in raw]

    def get_bandwidth(self, port_id, baud=1200):
        """ Load in % per 10 s bucket up to now, newest first (60 values). """
        with self._lock:
            raw = self._bw_raw(port_id)
        return list(reversed(self._percent(raw, baud)))

    def get_bandwidth_all(self, bauds: dict) -> tuple:
        """ GUI plot: (generation, {port_id: load in % per 10 s bucket, oldest first, up to now}) for the
        ports in bauds {port_id: baud}. The generation changes with every new frame and bucket: the same
        generation means the same data. """
        with self._lock:
            raws = {port_id: self._bw_raw(port_id) for port_id in bauds}
            gen = self._bw_gen
        return gen, {port_id: self._percent(raw, bauds[port_id]) for port_id, raw in raws.items()}

    # ---- DB access ------------------------------------------------------------
    def save(self):
        """ Write the counters of the running minute (autosave, program end) and start them anew.
        The buffer is cleared, so the minute flush only writes what came after the save: a minute
        may get two partial rows, but no frame is counted twice (F1). """
        if not self._db:
            return
        with self._lock:
            buf, self._stat_buf = self._stat_buf, {}
            self._queue_rows(buf)
        self.flush_pending()            # in the caller's thread: everything is in the database afterwards
        self.uptime_beat(force=True)    # program end: the run ends now, not up to a minute earlier

    # ---- minute rows to the database (writer thread; save()/tests: caller) -----
    def _queue_rows(self, buf: dict):
        """ (lock held) rows of buf {port_id: struct} to the queue; at most PENDING_MAX rows wait """
        for port_id, data_struc in buf.items():
            data_struc = dict(data_struc)
            data_struc['port_id'] = port_id
            self._pending.append(data_struc)
        while len(self._pending) > PENDING_MAX:
            self._pending.popleft()
            self._dropped += 1
        if self._dropped and log_throttled(logger, logging.WARNING, 'portstat_pending',
                                           f'PortStatistic: database too slow, {self._dropped} oldest minute '
                                           f'rows dropped'):
            self._dropped = 0

    def _kick_writer(self):
        if holding():
            return                          # PRIO 164 S3: the StatBatch writes the rows (batch_flush)
        with self._kick_lock:
            self._wake.set()
            writer = self._writer
            if writer is None or not writer.is_alive():
                writer = self._writer = threading.Thread(target=self._writer_run, name='PortStat-Writer',
                                                         daemon=True)
                writer.start()

    def _writer_run(self):
        """ Works while there is something to do; ends after WRITER_IDLE_S without work (DEV-Core CORE-11: no
        thread per PortStatistic for ever), _kick_writer() starts it again. """
        while True:
            with self._kick_lock:
                if self._writer is not threading.current_thread():
                    return                  # stop_writer() (or a newer writer took over)
                self._wake.clear()
            try:
                if not holding():           # the StatBatch took over meanwhile: it writes the rows
                    self.uptime_beat()
                    self.flush_pending()
            except Exception:   # never let the writer die: rows of later minutes still need it
                logger.exception('PortStatistic: writer failed')
            if self._wake.wait(WRITER_IDLE_S):
                continue
            with self._kick_lock:
                if self._wake.is_set() or self._pending:
                    continue
                if self._writer is threading.current_thread():
                    self._writer = None
                return

    def stop_writer(self, timeout: float = 2.0) -> bool:
        """ Test helper: ends the writer after writing what is queued. True if no writer runs. Not called in operation:
        the writer ends by itself after WRITER_IDLE_S without work (CLEANUP>AX25-12). """
        self.flush_pending()
        with self._kick_lock:
            writer, self._writer = self._writer, None
        if writer is None or writer is threading.current_thread():
            return True
        self._wake.set()
        writer.join(timeout)
        return not writer.is_alive()

    def uptime_beat(self, force: bool = False):
        """ StatUptime: start the row of this run, then move its last_seen on (every UPTIME_BEAT_S; force at
        save()). Without that DB support nothing happens. """
        db = self._db
        start = getattr(db, 'stat_uptime_start', None) if db else None
        if not callable(start):
            return
        with self._uptime_lock:
            now = time.monotonic()
            if not force and now < self._uptime_next:
                return
            self._uptime_next = now + UPTIME_BEAT_S
            try:
                if self._uptime_id is None:
                    self._uptime_id = start()
                else:
                    db.stat_uptime_seen(self._uptime_id)
            except Exception:
                log_throttled(logger, logging.WARNING, 'portstat_uptime', 'PortStatistic: run time not written',
                              exc_info=True)

    def batch_flush(self) -> int:
        """ PRIO 164 S3: the StatBatch's source (inside its one transaction): the run time row, then the queued
        minute rows; rows written """
        self.uptime_beat(force=True)
        return self.flush_pending()

    def flush_pending(self) -> int:
        """ Write all queued minute rows (any thread, one at a time); returns the number written.
        A row the database refuses is logged (throttled) and dropped, as the old direct insert did. """
        written = 0
        with self._write_lock:
            while self._pending:
                try:
                    row = self._pending.popleft()
                except IndexError:
                    break
                db = self._db
                if not db:
                    continue
                try:
                    if not row.get('N_pack'):
                        # only own TX in this minute: no empty RX row (it would count as a minute with data)
                        add = getattr(db, 'stat_tx_add', None)
                        if callable(add) and (row.get('tx_bytes') or row.get('tx_frames')):
                            add(row.get('time'), row['port_id'], row.get('tx_bytes', 0), row.get('tx_frames', 0))
                            written += 1
                        continue
                    db.PortStat_insert_data(row)
                    written += 1
                except Exception:
                    log_throttled(logger, logging.ERROR, 'portstat_insert',
                                  'PortStatistic: minute row not written', exc_info=True)
        return written

    def pending_rows(self) -> int:
        """ test helper (writer tests): minute rows still waiting for the PortStat-Writer """
        return len(self._pending)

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
        with self._write_lock:
            self._pending.clear()
            self._db.PortStat_delete_data()
