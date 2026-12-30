"""
    PoPT - MH / statistics facade

    ``MH`` is the object PoPTCore creates and hands out via ``get_MH()``. It keeps
    the historic interface but the responsibilities are split:

      ax25MHList.MHList              heard stations, DX alarm, AXIP lookup  (MH inherits)
      ax25PortStatistic.PortStatistic  per minute port statistics, bandwidth, byte counters
      this module                    frame input queue + tasker, connection history,
                                     Pacman/Netplan path data

    Connection history (Autosave V2, S3): kept in the SQL database (table ConnHistory, sql_db/db_conn_hist.py).
    In memory: the newest CONN_HIST_LOAD..CONN_HIST_MEM_MAX entries; GUI tables follow new entries by
    sequence number (get_conn_hist_seq). New entries are written by the tasker (conn_hist_task), never in
    the thread of the connection; after errors with growing pauses. popt_cfg.popt keeps the newest
    CONN_HIST_PICKLE_KEEP entries (for older PoPT versions) plus every entry not (yet) in the database.
    Without a database the history stays in memory and in popt_cfg.popt as before, but at most
    conn_hist_nodb_max entries (CONN_HIST_NODB_MAX): the oldest go, with one WARNING per program run
    (soak CORE>STATISTIK-4: it grew without limit).

    MyHeard and get_dx_tx_alarm_his_pack are re-exported: older pickled MH files
    reference ``ax25.ax25_util.ax25Statistics.MyHeard``.
"""
import copy
import logging
import threading
import time
from collections import deque
from datetime import datetime, timedelta

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.stat_batch import holding as stat_batch_holding
from sql_db.db_conn_hist import conn_hist_to_row
from classes.CLbuffers import LockedDict
from ax25.ax25_util.ax25MHList import MHList, MyHeard, get_dx_tx_alarm_his_pack  # noqa: F401 (re-export)
from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct  # noqa: F401 (re-export)

CONN_HIST_LOAD        = 2000    # entries loaded at start (MH window shows 2000, conn_hist_model.MH_MAX_ROWS)
CONN_HIST_MEM_MAX     = 2 * CONN_HIST_LOAD  # with database: memory cut back to CONN_HIST_LOAD above this
CONN_HIST_PICKLE_KEEP = 500     # entries kept in popt_cfg.popt while the database holds the history
CONN_HIST_PENDING_MAX = 10000   # entries waiting for the database; above: back to popt_cfg.popt
CONN_HIST_NODB_MAX    = 50000   # without database: most entries kept (memory and popt_cfg.popt), oldest go
CONN_HIST_RETRY_MAX   = 60      # s, longest wait between two tries after write errors
CONN_HIST_SINGLE_AFTER = 3      # failed block writes, then entry by entry
CONN_HIST_SINGLE_GIVE_UP = 3    # entry by entry: failures in a row without success, then stop and wait
CONN_HIST_PAGE        = 500     # rows per database page (load_conn_hist)
CONN_HIST_ALL         = 10 ** 9  # "no limit" for conn_hist_page
_TIME_FORMATS         = ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S')
# mh_task in the core tasker (LOGS>CORE-6 L1): frames per round within this budget, the rest next round;
# a round longer than MH_TASK_SLOW_S logs its parts (one line per cause and MH_TASK_SLOW_LOG_S)
MH_TASK_BUDGET_S      = 0.1
MH_TASK_SLOW_S        = 0.5
MH_TASK_SLOW_LOG_S    = 15 * 60
_SLOW_THROTTLE        = Throttle(interval=MH_TASK_SLOW_LOG_S)
# frame flood (AXIP from the internet, a stuck KISS port; SECURITY>CORE-9 M1): the input queue is bounded,
# the oldest frames go first (counted); from MH_BACKLOG_WARN waiting frames a round gets the bigger budget and
# a throttled WARNING tells, whatever the round took
MH_INP_MAX            = 10000
MH_BACKLOG_WARN       = 2000
MH_TASK_BUDGET_BACKLOG_S = 0.4


NETPLAN_HOPS_PER_NODE = 64     # netplan: hops kept per node (the newest; Pacman review P1, STATISTIK-76)
NETPLAN_NODES_PER_PORT = 1000  # ... nodes per port
NETPLAN_NODES_TOTAL = 5000     # ... nodes over all ports
_NODB_CAP_WARNED = []          # once per program run: the cap without database dropped entries


def _time_of(ent: dict) -> datetime:
    """ Time of an entry as datetime (older entries may hold text); datetime.min if unreadable. """
    value = ent.get('time')
    if isinstance(value, datetime):
        return value
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(str(value), fmt)
        except ValueError:
            pass
    return datetime.min


def _conn_key(ent: dict) -> tuple:
    """ Identity of an entry, as the UNIQUE key of table ConnHistory (time, port_id, ch_id, from_call, disco):
    connect and disconnect of one QSO may share the time. """
    return (_time_of(ent), int(ent.get('port_id') or 0), int(ent.get('ch_id') or 0),
            str(ent.get('from_call', ''))[:15], bool(ent.get('disco')))


def _by_time(entries: list) -> list:
    return sorted(entries, key=_time_of)


def _split_storable(entries: list) -> tuple:
    """ (entries the database can take, the others: no readable time / not convertible) """
    storable, unstorable = [], []
    for ent in entries:
        try:
            ok = isinstance(ent, dict) and conn_hist_to_row(ent) is not None
        except Exception:
            ok = False
        (storable if ok else unstorable).append(ent)
    return storable, unstorable


class FrameQueue:
    """ MH input, port threads -> core tasker: bounded FIFO with the ListBuffer names mh_task uses.
    O(1) at both ends; above maxlen the oldest frame goes and is counted (take_dropped). """

    def __init__(self, maxlen: int = MH_INP_MAX):
        self._q = deque()
        self._max = max(1, int(maxlen))
        self._dropped = 0
        self._lock = threading.Lock()

    def buffer_write(self, el):
        with self._lock:
            if len(self._q) >= self._max:
                self._q.popleft()
                self._dropped += 1
            self._q.append(el)

    @property
    def buffer_read(self):
        try:
            return self._q.popleft()
        except IndexError:
            return None

    @property
    def is_empty(self) -> bool:
        return not self._q

    @property
    def length(self) -> int:
        return len(self._q)

    def take_dropped(self) -> int:
        with self._lock:
            n, self._dropped = self._dropped, 0
        return n


def netplan_merge(old: list, hops) -> tuple:
    """ the hop list of a netplan node with hops merged in: each once, order of the first sighting, the newest
        NETPLAN_HOPS_PER_NODE -> (list, new hops, hops cut) """
    out = list(old)
    seen = set(out)
    n_new = 0
    for hop in hops or ():
        if hop not in seen:
            seen.add(hop)
            out.append(hop)
            n_new += 1
    cut = max(0, len(out) - NETPLAN_HOPS_PER_NODE)
    return out[cut:], n_new, cut


def netplan_normalize(data) -> tuple:
    """ a stored netplan (also of older versions: one list per grown hop list, without limits) as
        {port_id: {node: [[hop, ...]]}} within the limits -> (netplan, hops/nodes dropped) """
    out, dropped, total = {}, 0, 0
    for port_id, nodes in (data or {}).items() if isinstance(data, dict) else ():
        if not isinstance(nodes, dict):
            continue
        port = {}
        for node, paths in nodes.items():
            if not isinstance(paths, (list, tuple)):
                continue
            if len(port) >= NETPLAN_NODES_PER_PORT or total >= NETPLAN_NODES_TOTAL:
                dropped += 1
                continue
            merged = []
            for path in paths:
                if isinstance(path, (list, tuple)):
                    merged, _n, cut = netplan_merge(merged, [h for h in path if isinstance(h, str)])
                    dropped += cut
            port[node] = [merged]
            total += 1
        out[port_id] = port
    return out, dropped


class MH(MHList):
    conn_hist_nodb_max = CONN_HIST_NODB_MAX     # without database: most connection history entries kept
    conn_hist_in_worker = False     # core/conn_hist_worker writes the history: mh_task leaves it out (L1)

    def __init__(self, popt_handler):
        logger.info("MH: Init")
        self._mh_inp_buffer = FrameQueue()
        self._mh_dropped    = 0         # frames dropped by the bounded queue since the last backlog line
        self.port_statistic = PortStatistic()
        super().__init__(popt_handler)
        ##################
        # Connection History / Logbook
        logger.info("MH: loading Conn-History Data")
        self._init_conn_hist_state(POPT_CFG.get_conn_hist())
        ##################
        # Netplan Data
        self._path_data    = LockedDict()
        self._load_path_data()
        logger.info("MH: Init Complete")

    def set_DB(self, sql_db):
        """ called fm PoPTCore """
        self.port_statistic.set_DB(sql_db)
        self._init_conn_hist_db(sql_db)
        logger.info("MH: SQL-DB set")

    #########################
    # Frame input
    def mh_input(self, ax25frame_conf, port_id: int, tx: bool, primary_port_id=-1, copy: bool = False):
        """ Main Input from ax25Port.gui_monitor() (port threads).
        copy: second copy of a frame a port group already received on another port (DEV-AX25 D0/B5):
        counted in the port statistic (it was on this channel), not in the MH """
        if tx:
            return
        try:
            self.count_port_bytes(port_id, len(ax25frame_conf.get('ax25_raw', b'') or b''), tx=False)
        except AttributeError:
            pass
        self._mh_inp_buffer.buffer_write({
            'ax_frame': ax25frame_conf,
            'port_id': int(port_id),
            'primary_port_id': int(primary_port_id),
            'tx': bool(tx),
            'copy': bool(copy),
        })

    def mh_task(self, budget_s: float = MH_TASK_BUDGET_S):  # TASKER
        """ Called fm core tasker. Skips the round if save_mh_data() holds the lock.
            Frames within budget_s (checked between two frames, never inside one), the rest next round.
            The connection history goes to the database in core/conn_hist_worker when that runs (L1). """
        clock = time.monotonic
        t0 = clock()
        port_stat = getattr(self, 'port_statistic', None)      # partly built MH (tests): no statistic
        if port_stat is not None:
            port_stat.tick()                # run time heartbeat due? (one time compare, the writer does the rest)
        self.dx_alarm_timeout_task()
        t1 = clock()
        if not self.conn_hist_in_worker and not stat_batch_holding():   # PRIO 164 S3: else the StatBatch writes
            self.conn_hist_task()
        t2 = clock()
        n, t3 = 0, None
        try:
            if self._mh_inp_buffer.is_empty:
                return False
            backlog = self._mh_inp_buffer.length
            if backlog >= MH_BACKLOG_WARN:
                budget_s = max(budget_s, MH_TASK_BUDGET_BACKLOG_S)
            self._mh_backlog_log(backlog)
            if not self._lock.acquire(blocking=False):
                logger.debug('MH: Task, waiting for Lock')
                return False
            try:
                n = self._mh_frames(clock, t2 + budget_s)
                t3 = clock()
                self.mh_trim_task()             # retention: MH_MAX_ENTRIES, at most every MH_TRIM_EVERY_SEC
            finally:
                self._lock.release()
            return True
        finally:
            self._mh_task_timing(clock, t0, t1, t2, t3, n)

    def _mh_backlog_log(self, backlog: int):
        """ own throttled WARNING for a flood: frames waiting and frames dropped by the bounded queue """
        take = getattr(self._mh_inp_buffer, 'take_dropped', None)
        if callable(take):
            self._mh_dropped += take()
        if backlog < MH_BACKLOG_WARN and not self._mh_dropped:
            return
        if log_throttled(logger, logging.WARNING, 'mh_backlog',
                         f"MH: {backlog} frames waiting, {self._mh_dropped} oldest dropped "
                         f"(limit {MH_INP_MAX}, frame flood?)"):
            self._mh_dropped = 0

    def _mh_task_timing(self, clock, t0, t1, t2, t3, n):
        """ one throttled WARNING per cause when a round took longer than MH_TASK_SLOW_S """
        t_end = clock()
        total = t_end - t0
        if total < MH_TASK_SLOW_S:
            return
        t3 = t_end if t3 is None else t3
        parts = {'dx_alarm': t1 - t0, 'conn_hist': t2 - t1, 'frames': t3 - t2, 'trim': t_end - t3}
        cause = max(parts, key=parts.get)
        log_throttled(logger, logging.WARNING, ('mh_task_slow', cause),
                      f"MH: task took {total:.2f} s, mostly {cause}: "
                      + ', '.join(f"{k} {v:.2f} s" for k, v in parts.items())
                      + f", {n} frames, {self._mh_inp_buffer.length} still queued"
                      + (", history in the worker" if self.conn_hist_in_worker else ''),
                      throttle=_SLOW_THROTTLE)

    def _mh_frames(self, clock, deadline: float) -> int:
        """ under self._lock: frames until the buffer is empty or the deadline passed (the rest stays) """
        n = 0
        while not self._mh_inp_buffer.is_empty:
            if n and clock() >= deadline:
                break
            n += 1
            el = self._mh_inp_buffer.buffer_read
            if el.get('tx', False):
                continue
            self.port_statistic.add_frame(el.get('port_id', 0), el['ax_frame'])
            if el.get('copy'):
                continue                # port group copy: channel load only, no MH counts / last port
            try:
                self.process_frame(el)
            except Exception:
                logger.exception(f"MH: frame processing failed: "
                                 f"{el['ax_frame'].get('uid', '')} port {el.get('port_id')}")
        return n

    #########################
    # Port statistic (delegation, historic method names)
    def save_PortStat(self):
        self.port_statistic.save()

    def PortStat_get_data_by_port(self, port_id: int):
        return self.port_statistic.get_data_by_port(port_id)

    def PortStat_get_data_by_port_range(self, port_id: int, since_dt: datetime, to_dt: datetime = None):
        return self.port_statistic.get_data_by_port_range(port_id, since_dt, to_dt)

    def PortStat_reset(self):
        self.port_statistic.reset()

    def count_port_bytes(self, port_id: int, size: int, tx: bool):
        self.port_statistic.count_port_bytes(port_id, size, tx)

    def get_port_byte_counters(self) -> dict:
        return self.port_statistic.get_port_byte_counters()

    def get_bandwidth(self, port_id, baud=1200):
        return self.port_statistic.get_bandwidth(port_id, baud)

    def get_bandwidth_all(self, bauds: dict) -> tuple:
        """ (generation, {port_id: load % per 10 s, oldest first}), see PortStatistic.get_bandwidth_all """
        return self.port_statistic.get_bandwidth_all(bauds)

    #########################
    # Connection History (Autosave V2, S3b; table ConnHistory: sql_db/db_conn_hist.py, DEV-DB)
    def _init_conn_hist_state(self, entries: list):
        self._conn_hist_lock      = threading.Lock()
        self._conn_hist_run_lock  = threading.Lock()   # one conn_hist_task at a time (tasker / autosave)
        self._conn_hist           = list(entries)
        self._conn_hist_start     = 0           # sequence number of _conn_hist[0] (GUI: get_conn_hist_seq)
        self._conn_hist_gen       = 0           # +1 at every reset
        self._conn_hist_db        = None        # SQL_Database once it holds the history
        self._conn_hist_oldest_id = None        # ID of the oldest entry loaded at start (paging)
        self._conn_hist_pending   = []          # new entries not yet in the database
        self._conn_hist_flush     = []          # entries being written right now
        self._conn_hist_updates   = []          # PRIO 118b: (entry, image_typ) to set in the database
        self._conn_hist_unstorable = []         # entries the database cannot take: kept in popt_cfg.popt
        self._conn_hist_reset     = False       # reset asked: delete the table in the tasker
        self._conn_hist_fails     = 0           # failed writes in a row
        self._conn_hist_retry_at  = 0.0         # monotonic time of the next try after a failure
        self._conn_hist_nodb_dropped = 0        # L18: entries dropped by the cap without database (this run)
        self._conn_hist_nodb_first = None       # L18: time.time() of the first such drop

    def _init_conn_hist_db(self, sql_db):
        """ At start, before the ports: table, import of the pickled history (repeatable, duplicates
        skipped), newest entries into memory. Any database error: the history stays in memory and
        popt_cfg.popt as before. """
        if (not sql_db or getattr(sql_db, 'error', False) or getattr(sql_db, 'db', None) is None
                or not hasattr(sql_db, 'conn_hist_import')):
            logger.info("MH: Conn-History without database (kept in popt_cfg.popt)")
            return
        t_start = time.monotonic()
        with self._conn_hist_lock:
            pickled = list(self._conn_hist)
        storable, unstorable = _split_storable(pickled)
        if len(storable) > CONN_HIST_PICKLE_KEEP and not self._conn_hist_backup():
            return
        try:
            sql_db.check_tables_exists('conn_hist')
            imported = sql_db.conn_hist_import(storable)
            page = sql_db.conn_hist_page(limit=CONN_HIST_LOAD)
            if sql_db.db is None:
                raise ConnectionError('database not available')
        except Exception as ex:
            logger.error(f"MH: Conn-History database not usable, kept in popt_cfg.popt: {ex!r}", exc_info=True)
            return
        newest = [ent for _rid, ent in reversed(page)]
        with self._conn_hist_lock:
            # entries of connections made while the database was being set up
            known = {_conn_key(e) for e in newest}
            new = [e for e in self._conn_hist[len(pickled):] if _conn_key(e) not in known]
            self._conn_hist = newest + new
            self._conn_hist_start = 0
            self._conn_hist_pending = list(new)
            self._conn_hist_unstorable = unstorable
            self._conn_hist_oldest_id = page[-1][0] if page else None
            self._conn_hist_db = sql_db
        ms = round((time.monotonic() - t_start) * 1000)
        if imported:
            logger.info(f"MH: Conn-History: {imported} entries moved from popt_cfg.popt into the database")
        if unstorable:
            logger.warning(f"MH: Conn-History: {len(unstorable)} entries not storable in the database "
                           f"(no readable time), kept in popt_cfg.popt")
        logger.info(f"MH: Conn-History in database, {len(newest)} newest entries loaded ({ms} ms)")

    def conn_hist_store_state(self) -> dict:
        """ L18: where the connection history is kept, for the statistics area 'database' (any thread, cheap).
        in_db False = memory and popt_cfg.popt only, at most 'limit' entries; 'dropped' entries dropped by that
        cap in this run, the first at 'first_drop' (time.time() or None). """
        lock = getattr(self, '_conn_hist_lock', None)
        if lock is None:
            return {'in_db': False, 'count': 0, 'limit': 0, 'dropped': 0, 'first_drop': None}
        with lock:
            return {'in_db': self._conn_hist_db is not None, 'count': len(self._conn_hist),
                    'limit': int(getattr(self, 'conn_hist_nodb_max', CONN_HIST_NODB_MAX) or 0),
                    'dropped': int(getattr(self, '_conn_hist_nodb_dropped', 0)),
                    'first_drop': getattr(self, '_conn_hist_nodb_first', None)}

    @staticmethod
    def _conn_hist_backup() -> bool:
        """ More than CONN_HIST_PICKLE_KEEP entries in popt_cfg.popt: the first move into the database (or
        entries an older PoPT version added). popt_cfg.popt still holds all of them, so the copy of the config
        files is taken now, once per start (Autosave V2 migration, DEV-Config). No copy: no move. """
        try:
            backup_dir = POPT_CFG.backup_before_move()
        except Exception as ex:
            logger.error(f"MH: Conn-History: no backup of the config files, kept in popt_cfg.popt: {ex!r}")
            return False
        logger.info(f"MH: Conn-History: backup before the move into the database: {backup_dir}")
        return True

    def add_conn_hist(self, his_ent: dict):
        """ Thread of the connection: memory only, the tasker writes it to the database. """
        with self._conn_hist_lock:
            self._conn_hist.append(his_ent)
            if self._conn_hist_db is None:
                self._conn_hist_cap_nodb()
                return
            self._conn_hist_pending.append(his_ent)
            if len(self._conn_hist) > CONN_HIST_MEM_MAX:
                # the database holds them; GUI tables follow by sequence number (get_conn_hist_seq)
                drop = len(self._conn_hist) - CONN_HIST_LOAD
                del self._conn_hist[:drop]
                self._conn_hist_start += drop
            if len(self._conn_hist_pending) > CONN_HIST_PENDING_MAX:
                logger.error(f"MH: Conn-History: {len(self._conn_hist_pending)} entries could not be written "
                             f"to the database, history kept in popt_cfg.popt again")
                self._conn_hist_to_pickle_mode()

    def conn_hist_set_image(self, ent: dict, image_typ: str) -> bool:
        """ PRIO 118b (R82): a new icon type for an entry already in the history (an auto link claimed as a node
        interlink after its CONN entry). Memory at once - the same dict is in the list and in what waits for the
        database, so an entry not yet written goes in with it; one already written (or being written) gets an
        UPDATE in the tasker. GUI tables reload (gen). False: nothing to change. Any thread. """
        lock = getattr(self, '_conn_hist_lock', None)
        if lock is None or not isinstance(ent, dict) or ent.get('image_typ') == image_typ:
            return False
        with lock:
            ent['image_typ'] = image_typ
            self._conn_hist_gen += 1                    # the GUI tables (local and remote) read again
            if self._conn_hist_db is not None:
                updates = getattr(self, '_conn_hist_updates', None)
                if updates is None:
                    updates = self._conn_hist_updates = []
                updates.append((ent, image_typ))
                del updates[:-CONN_HIST_PENDING_MAX]
        return True

    def _conn_hist_to_pickle_mode(self):
        """ (lock held) No database any more: memory takes every entry not yet written, as before V2. """
        known = {_conn_key(e) for e in self._conn_hist}
        waiting = [e for e in self._conn_hist_flush + self._conn_hist_pending if _conn_key(e) not in known]
        if waiting or self._conn_hist_unstorable:
            self._conn_hist = _by_time(self._conn_hist_unstorable + self._conn_hist + waiting)
            self._conn_hist_gen += 1                    # list rebuilt: GUI tables reload
            self._conn_hist_start = 0
        self._conn_hist_db = None
        self._conn_hist_cap_nodb()

    def _conn_hist_cap_nodb(self):
        """ (lock held, no database) at most conn_hist_nodb_max entries: drop the oldest """
        limit = int(getattr(self, 'conn_hist_nodb_max', CONN_HIST_NODB_MAX) or 0)
        drop = len(self._conn_hist) - limit
        if limit <= 0 or drop <= 0:
            return
        del self._conn_hist[:drop]
        self._conn_hist_start += drop
        # L18 (gap audit T2): not only a log line - the statistics area 'database' shows it (conn_hist_store_state)
        self._conn_hist_nodb_dropped = getattr(self, '_conn_hist_nodb_dropped', 0) + drop
        if getattr(self, '_conn_hist_nodb_first', None) is None:
            self._conn_hist_nodb_first = time.time()
        if not _NODB_CAP_WARNED:
            _NODB_CAP_WARNED.append(True)
            logger.warning(f"MH: Conn-History without database holds at most {limit} entries; the oldest are "
                           f"dropped. With a database the whole history is kept.")
        self._conn_hist_pending = []
        self._conn_hist_unstorable = []
        self._conn_hist_reset = False

    def get_conn_hist(self):
        """ Entries in memory, oldest first: with database the newest CONN_HIST_LOAD..CONN_HIST_MEM_MAX,
        without database all, at most conn_hist_nodb_max. """
        with self._conn_hist_lock:
            return list(self._conn_hist)

    def get_conn_hist_seq(self, seq: int = 0) -> tuple:
        """ For GUI tables: (gen, next_seq, entries with sequence number >= seq, oldest first).
        Pass next_seq at the next call to get only new entries. gen changes at a reset (and when the list
        is rebuilt): then read again with seq 0. Entries dropped from memory meanwhile are skipped. """
        with self._conn_hist_lock:
            start = max(0, int(seq) - self._conn_hist_start)
            return (self._conn_hist_gen, self._conn_hist_start + len(self._conn_hist),
                    self._conn_hist[start:])

    def reset_conn_hist(self):
        """ Clears memory and (in the tasker) the database table; the GUI asks before. """
        with self._conn_hist_lock:
            self._conn_hist = []
            self._conn_hist_start = 0
            self._conn_hist_gen += 1
            self._conn_hist_pending = []
            self._conn_hist_unstorable = []
            self._conn_hist_oldest_id = None
            if self._conn_hist_db is not None:
                self._conn_hist_reset = True
                self._conn_hist_retry_at = 0.0

    def conn_hist_task(self, force=False):
        """ Tasker: write new entries (and a reset) to the database. After a failure the next try waits
        1, 2, 4 ... CONN_HIST_RETRY_MAX s (force: autosave / shutdown try at once). """
        if getattr(self, '_conn_hist_db', None) is None:
            return
        if not force and time.monotonic() < self._conn_hist_retry_at:
            return
        if not self._conn_hist_run_lock.acquire(blocking=force):
            return
        try:
            self._conn_hist_write()
        finally:
            self._conn_hist_run_lock.release()

    def _conn_hist_write(self):
        sql_db = self._conn_hist_db
        if sql_db is None:
            return
        with self._conn_hist_lock:
            reset, self._conn_hist_reset = self._conn_hist_reset, False
            todo, self._conn_hist_pending = self._conn_hist_pending, []
            self._conn_hist_flush = todo
            single = self._conn_hist_fails >= CONN_HIST_SINGLE_AFTER
            updates, self._conn_hist_updates = getattr(self, '_conn_hist_updates', []), []
        if not reset and not todo:
            self._conn_hist_apply_updates(sql_db, updates)
            return
        todo, unstorable = _split_storable(todo)
        if unstorable:
            logger.warning(f"MH: Conn-History: {len(unstorable)} entries without readable time, "
                           f"kept in popt_cfg.popt")
        error, bad = None, []
        try:
            if single:
                # a block failed several times: one by one, so one entry the database refuses does not block
                # the others
                if reset:
                    sql_db.conn_hist_delete_all()
                    reset = False
                todo, bad, error = self._conn_hist_write_single(sql_db, todo)
            else:
                with sql_db.transaction():
                    if reset:
                        sql_db.conn_hist_delete_all()
                    for ent in todo:
                        sql_db.conn_hist_insert(ent)
                if sql_db.db is not None:               # else: connection lost, nothing stored
                    todo = []
            ok = sql_db.db is not None and not todo
        except Exception as ex:
            ok, error, bad = False, ex, []              # all of todo is tried again
        with self._conn_hist_lock:
            self._conn_hist_flush = []
            if self._conn_hist_db is not sql_db:        # switched to popt_cfg.popt meanwhile (took todo)
                return
            if not self._conn_hist_reset:                # a reset asked meanwhile drops all of them
                self._conn_hist_unstorable = (self._conn_hist_unstorable + unstorable + bad)[-CONN_HIST_PENDING_MAX:]
            if ok:
                self._conn_hist_fails = 0
                self._conn_hist_retry_at = 0.0
            else:
                # keep them (and the reset) for the next try, newer entries after them
                if not self._conn_hist_reset:
                    self._conn_hist_pending = todo + self._conn_hist_pending
                self._conn_hist_reset = self._conn_hist_reset or reset
                self._conn_hist_fails += 1
                self._conn_hist_retry_at = time.monotonic() + min(
                    CONN_HIST_RETRY_MAX, 2 ** min(self._conn_hist_fails - 1, 10))
                if sql_db.db is None:
                    logger.error("MH: Conn-History: database gone, history kept in popt_cfg.popt again")
                    self._conn_hist_to_pickle_mode()
                    return
        self._conn_hist_apply_updates(sql_db, updates)  # after the inserts: a row written just now is there
        if bad:
            logger.error(f"MH: Conn-History: {len(bad)} entries refused by the database, kept in "
                         f"popt_cfg.popt: {error!r}")
        elif not ok:
            log_throttled(logger, logging.ERROR, 'mh_conn_hist_db',
                          f"MH: Conn-History: {len(todo)} entries not written to the database "
                          f"(try {self._conn_hist_fails}): {error!r}")

    @staticmethod
    def _conn_hist_apply_updates(sql_db, updates: list):
        """ PRIO 118b: the icon types changed in memory, in the database (a row not there: 0 rows, no error).
        A failure costs only the icon of the stored row (memory has it): logged, not tried again """
        for ent, image_typ in updates:
            try:
                sql_db.conn_hist_set_image_typ(ent, image_typ)
            except Exception as ex:     # noqa: BLE001  any SQL error: only the stored icon stays old
                log_throttled(logger, logging.ERROR, 'mh_conn_hist_image',
                              f"MH: Conn-History: icon of an entry not updated in the database: {ex!r}")

    @staticmethod
    def _conn_hist_write_single(sql_db, todo: list) -> tuple:
        """ Entry by entry: (entries to try again, entries the database refuses, last error).
        Refused while others went in: that entry is the problem, not the database. CONN_HIST_SINGLE_GIVE_UP
        failures in a row: stop (each failure is an ERROR line of the database layer), try again later. """
        streak, bad, written, error = [], [], 0, None
        for i, ent in enumerate(todo):
            try:
                sql_db.conn_hist_insert(ent)
            except Exception as ex:
                error = ex
                streak.append(ent)
                if len(streak) >= CONN_HIST_SINGLE_GIVE_UP:
                    return streak + todo[i + 1:], bad, error
                continue
            if sql_db.db is None:                       # database gone: this one is not stored either
                return streak + todo[i:], bad, error
            written += 1
            bad += streak
            streak = []
        if written:
            return [], bad + streak, error
        return streak, bad, error

    def _conn_hist_query(self, query, keep) -> list:
        """ Entries of query(sql_db) plus entries not yet in the database that pass keep(), oldest
        first. Without database: memory entries that pass keep(). """
        sql_db = self._conn_hist_db
        with self._conn_hist_lock:
            if sql_db is None:
                return [e for e in self._conn_hist if keep(e)]
            waiting = [e for e in self._conn_hist_flush + self._conn_hist_pending + self._conn_hist_unstorable
                       if keep(e)]
        try:
            rows = [ent for _rid, ent in query(sql_db)]
        except Exception as ex:
            logger.error(f"MH: Conn-History query failed: {ex!r}")
            with self._conn_hist_lock:
                return [e for e in self._conn_hist if keep(e)]
        known = {_conn_key(e) for e in rows}
        return _by_time(rows + [e for e in waiting if _conn_key(e) not in known])

    def get_conn_hist_since(self, since: datetime) -> list:
        """ All entries from `since` on (CLI CHIST/CSTAT), oldest first. """
        return self._conn_hist_query(
            lambda sql_db: sql_db.conn_hist_page(since=since, limit=CONN_HIST_ALL),
            lambda e: _time_of(e) >= since)

    def get_conn_hist_range(self, since: datetime, until: datetime) -> list:
        """ Entries with since <= time < until, oldest first (statistics KPIs connects_in/out). """
        return self._conn_hist_query(
            lambda sql_db: sql_db.conn_hist_page(since=since, until=until, limit=CONN_HIST_ALL),
            lambda e: since <= _time_of(e) < until)

    def get_conn_hist_route_stats(self, since: datetime, until: datetime, limit: int = 10000):
        """ Route audit E5: connects per way, grouped in the database (sql_db.conn_hist_route_stats), plus the
        entries not stored yet (pending / unstorable; a running flush may be missing for a moment).
        [dict(port_id, from_call, via 'D1,D2', connects, ok, last datetime)]; None without database or without
        E5 - the caller then groups get_conn_hist_range() itself. """
        sql_db = self._conn_hist_db
        getter = getattr(sql_db, 'conn_hist_route_stats', None)
        if sql_db is None or not callable(getter):
            return None
        with self._conn_hist_lock:
            waiting = [e for e in self._conn_hist_pending + self._conn_hist_unstorable
                       if since <= _time_of(e) < until]
        try:
            rows = getter(since, until, limit=limit) or []
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('conn-hist-route-stats',),
                          f"MH: Conn-History route query failed: {ex!r}")
            return None
        out = {}
        for row in rows:
            key = (int(row.get('port_id') or 0), str(row.get('from_call', '')), str(row.get('via') or ''))
            last = row.get('last')
            if not isinstance(last, datetime):
                try:
                    last = datetime.fromisoformat(str(last))
                except ValueError:
                    last = None
            out[key] = dict(port_id=key[0], from_call=key[1], via=key[2], connects=int(row.get('connects') or 0),
                            ok=int(row.get('ok') or 0), last=last)
        for ent in waiting:
            if ent.get('inter_connect'):
                continue
            key = (int(ent.get('port_id') or 0), str(ent.get('from_call', '')), ','.join(ent.get('via') or []))
            row = out.setdefault(key, dict(port_id=key[0], from_call=key[1], via=key[2], connects=0, ok=0,
                                           last=None))
            if ent.get('disco'):
                dur = ent.get('duration', 0)
                dur = dur.total_seconds() if hasattr(dur, 'total_seconds') else float(dur or 0)
                data = int(ent.get('rx_bytes_n', 0) or 0) + int(ent.get('tx_bytes_n', 0) or 0)
                row['ok'] += 1 if dur > 30 and data > 0 else 0
            else:
                row['connects'] += 1
            when = _time_of(ent)
            if row['last'] is None or when > row['last']:
                row['last'] = when
        if len(rows) >= limit:
            log_throttled(logger, logging.INFO, ('conn-hist-route-limit',),
                          f"MH: Conn-History route query cut at {limit} ways")
        return list(out.values())

    def get_conn_hist_by_call(self, call: str) -> list:
        """ All entries of a call, every SSID (UserDB window), oldest first. """
        base = str(call or '').split('-')[0].upper()
        if not base:
            return []
        return self._conn_hist_query(
            lambda sql_db: sql_db.conn_hist_page(call_base=base, limit=CONN_HIST_ALL),
            lambda e: str(e.get('from_call', '')).split('-')[0].upper() == base)

    def load_conn_hist(self, before_id=None, limit: int = CONN_HIST_PAGE) -> tuple:
        """ Older entries for loading more while scrolling (from a worker, not the Tk thread):
        (entries oldest first, ID for the next call or None when there is nothing older); conn_hist_older """
        page = self.conn_hist_older(before_id, limit)
        if not page:
            return [], None
        return [ent for _rid, ent in reversed(page)], page[-1][0]

    def conn_hist_older(self, before_id=None, limit: int = CONN_HIST_PAGE) -> list:
        """ [(ID, entry), ...] newest first, older than before_id - the database only, [] without it or on an
        error (logged). Query mh.conn_hist_page (R69).
        before_id None: older than the oldest entry in memory. R69: memory is cut back to CONN_HIST_LOAD above
        CONN_HIST_MEM_MAX (add_conn_hist), the entries cut then are newer than _conn_hist_oldest_id (the oldest
        of the start) - starting there skipped them. Now the start is the time of the oldest entry in memory,
        that time included (connect and disconnect of one QSO may share it, _conn_key) without the entries
        memory holds """
        sql_db = self._conn_hist_db
        if sql_db is None:
            return []
        known = set()
        until = None
        if before_id is None:
            with self._conn_hist_lock:
                hist, before_id = list(self._conn_hist), self._conn_hist_oldest_id
            rows = [(row[0], e) for row, e in ((conn_hist_to_row(e), e) for e in hist) if row is not None]
            if rows:
                first = min(text for text, _e in rows)
                known = {_conn_key(e) for text, e in rows if text == first}
                until, before_id = datetime.fromisoformat(first) + timedelta(microseconds=1), None
            elif before_id is None:
                return []
        try:
            if until is not None:
                page = sql_db.conn_hist_page(until=until, limit=limit + len(known))
            else:
                page = sql_db.conn_hist_page(before_id=before_id, limit=limit)
        except Exception as ex:
            logger.error(f"MH: Conn-History query failed: {ex!r}")
            return []
        return [(rid, ent) for rid, ent in page or () if _conn_key(ent) not in known][:limit]

    def save_conn_hist(self):
        """ Autosave and shutdown: database first, then popt_cfg.popt: with database the newest
        CONN_HIST_PICKLE_KEEP entries plus every entry not (yet) in the database, without the whole history. """
        self.conn_hist_task(force=True)
        with self._conn_hist_lock:
            if self._conn_hist_db is None:
                hist = list(self._conn_hist)
            else:
                hist = self._conn_hist[-CONN_HIST_PICKLE_KEEP:]
                known = {_conn_key(e) for e in hist}
                extra = [e for e in self._conn_hist_unstorable + self._conn_hist_flush + self._conn_hist_pending
                         if _conn_key(e) not in known]
                hist = _by_time(extra + hist) if extra else list(hist)
        POPT_CFG.set_conn_hist(hist)

    #########################
    # Netplan (the pacman paths per channel are the GUI's area gui_pacman since R57, CORE-104)
    def _load_path_data(self):
        logger.info("MH: loading Netplan Data")
        data, dropped = netplan_normalize(POPT_CFG.get_netplan_data())
        if dropped:
            logger.info(f"MH: netplan of an older version merged, {dropped} hops/nodes over the limits dropped")
        for port_id, nodes in data.items():
            self._path_data[port_id] = nodes

    def save_netplan_data(self):
        logger.info('MH: Save Netplan Data')
        POPT_CFG.set_netplan_data(dict(self._path_data))

    def reset_pacman_data(self):
        """ empties the netplan """
        self._path_data = LockedDict()

    def get_netplan_data(self):
        return copy.deepcopy(dict(self._path_data))

    def add_netplan_paths(self, port_id: int, node_tab: dict) -> dict:
        """ netplan (facade mh.netplan_add, GUI pacman): {node: [hop, ...]} merged into the one hop list of the node
            per port - each hop once, the newest NETPLAN_HOPS_PER_NODE; a new node only below the node limits.
            -> {'added': new hops, 'dropped': hops/nodes over the limits} """
        added = dropped = 0
        nodes = dict(self._path_data.get(port_id, {}) or {})
        total = sum(len(n or {}) for pid, n in self._path_data.items() if pid != port_id)
        for node, hops in node_tab.items():
            if node not in nodes:
                if len(nodes) >= NETPLAN_NODES_PER_PORT or total + len(nodes) >= NETPLAN_NODES_TOTAL:
                    dropped += 1
                    continue
                nodes[node] = [[]]
            merged, n_new, n_cut = netplan_merge(nodes[node][0] if nodes[node] else [], hops)
            nodes[node] = [merged]
            added += n_new
            dropped += n_cut
        self._path_data[port_id] = nodes
        return {'added': added, 'dropped': dropped}
