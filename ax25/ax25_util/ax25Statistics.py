"""
    PoPT - MH / statistics facade

    ``MH`` is the object PoPTCore creates and hands out via ``get_MH()``. It keeps
    the historic interface but the responsibilities are split:

      ax25MHList.MHList              heard stations, DX alarm, AXIP lookup  (MH inherits)
      ax25PortStatistic.PortStatistic  per minute port statistics, bandwidth, byte counters
      this module                    frame input queue + tasker, connection history,
                                     Pacman/Netplan path data

    Connection history (Autosave V2, S3): kept in the SQL database (table ConnHistory, sql_db/db_conn_hist.py).
    In memory: the newest CONN_HIST_LOAD entries of the start plus all entries of this session
    (the GUI tables find new entries by the growing list). New entries are written by the
    tasker (conn_hist_task), never in the thread of the connection. popt_cfg.popt keeps only
    the newest CONN_HIST_PICKLE_KEEP entries for older PoPT versions. Without a database
    everything stays as before: the whole history in memory and in popt_cfg.popt.

    MyHeard and get_dx_tx_alarm_his_pack are re-exported: older pickled MH files
    reference ``ax25.ax25_util.ax25Statistics.MyHeard``.
"""
import copy
import logging
import random
import threading
import time
from datetime import datetime

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer, LockedDict
from ax25.ax25_util.ax25MHList import MHList, MyHeard, get_dx_tx_alarm_his_pack  # noqa: F401 (re-export)
from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct  # noqa: F401 (re-export)

CONN_HIST_LOAD        = 2000    # entries loaded at start (MH window shows 2000, conn_hist_model.MH_MAX_ROWS)
CONN_HIST_PICKLE_KEEP = 500     # entries kept in popt_cfg.popt while the database holds the history
CONN_HIST_PENDING_MAX = 10000   # entries waiting for the database (database gone: oldest dropped)
CONN_HIST_PAGE        = 500     # rows per database page
CONN_HIST_ALL         = 10 ** 9  # "no limit" for conn_hist_page


def _conn_key(ent: dict) -> tuple:
    """ Identity of an entry, as the UNIQUE key of table ConnHistory (time, port_id, ch_id, from_call, disco):
    connect and disconnect of one QSO may share the time. """
    return (ent.get('time'), int(ent.get('port_id') or 0), int(ent.get('ch_id') or 0),
            str(ent.get('from_call', ''))[:15], bool(ent.get('disco')))


class MH(MHList):
    def __init__(self, popt_handler):
        logger.info("MH: Init")
        self._mh_inp_buffer = ListBuffer()
        self.port_statistic = PortStatistic()
        super().__init__(popt_handler)
        ##################
        # Connection History / Logbook
        logger.info("MH: loading Conn-History Data")
        self._init_conn_hist_state(POPT_CFG.get_conn_hist())
        ##################
        # Pacman/Netplan Data
        self._path_ch_data = LockedDict()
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

    def mh_task(self):  # TASKER
        """ Called fm core tasker. Skips the round if save_mh_data() holds the lock. """
        self.dx_alarm_timeout_task()
        self.conn_hist_task()
        if self._mh_inp_buffer.is_empty:
            return False
        if not self._lock.acquire(blocking=False):
            logger.debug('MH: Task, waiting for Lock')
            return False
        try:
            while not self._mh_inp_buffer.is_empty:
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
        finally:
            self._lock.release()
        return True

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

    #########################
    # Connection History (Autosave V2, S3b; table ConnHistory: sql_db/db_conn_hist.py, DEV-DB)
    def _init_conn_hist_state(self, entries: list):
        self._conn_hist_lock      = threading.Lock()
        self._conn_hist           = list(entries)
        self._conn_hist_db        = None        # SQL_Database once it holds the history
        self._conn_hist_oldest_id = None        # ID of the oldest entry loaded at start (paging)
        self._conn_hist_pending   = []          # new entries not yet in the database
        self._conn_hist_flush     = []          # entries being written right now
        self._conn_hist_reset     = False       # reset asked: delete the table in the tasker
        self._conn_hist_dropped   = 0

    def _init_conn_hist_db(self, sql_db):
        """ At start, before the ports: table, import of the pickled history (repeatable, duplicates
        skipped), newest entries into memory. Any database error: the history stays in memory and
        popt_cfg.popt as before. """
        if (not sql_db or getattr(sql_db, 'error', False) or getattr(sql_db, 'db', None) is None
                or not hasattr(sql_db, 'conn_hist_import')):
            logger.info("MH: Conn-History without database (kept in popt_cfg.popt)")
            return
        t_start = time.monotonic()
        try:
            sql_db.check_tables_exists('conn_hist')
            with self._conn_hist_lock:
                pickled = list(self._conn_hist)
            imported = sql_db.conn_hist_import(pickled)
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
            self._conn_hist_pending = list(new)
            self._conn_hist_oldest_id = page[-1][0] if page else None
            self._conn_hist_db = sql_db
        ms = round((time.monotonic() - t_start) * 1000)
        if imported:
            logger.info(f"MH: Conn-History: {imported} entries moved from popt_cfg.popt into the database")
        logger.info(f"MH: Conn-History in database, {len(newest)} newest entries loaded ({ms} ms)")

    def add_conn_hist(self, his_ent: dict):
        """ Thread of the connection: memory only, the tasker writes it to the database. """
        with self._conn_hist_lock:
            self._conn_hist.append(his_ent)
            if self._conn_hist_db is None:
                return
            self._conn_hist_pending.append(his_ent)
            if len(self._conn_hist_pending) > CONN_HIST_PENDING_MAX:
                del self._conn_hist_pending[0]
                self._conn_hist_dropped += 1

    def get_conn_hist(self):
        """ Newest entries (start: CONN_HIST_LOAD, plus this session), oldest first. """
        with self._conn_hist_lock:
            return list(self._conn_hist)

    def reset_conn_hist(self):
        """ Clears memory and (in the tasker) the database table; the GUI asks before. """
        with self._conn_hist_lock:
            self._conn_hist = []
            self._conn_hist_pending = []
            self._conn_hist_oldest_id = None
            if self._conn_hist_db is not None:
                self._conn_hist_reset = True

    def conn_hist_task(self):
        """ Tasker: write new entries (and a reset) to the database. """
        sql_db = getattr(self, '_conn_hist_db', None)
        if sql_db is None:
            return
        with self._conn_hist_lock:
            reset, self._conn_hist_reset = self._conn_hist_reset, False
            todo, self._conn_hist_pending = self._conn_hist_pending, []
            self._conn_hist_flush = todo
            dropped, self._conn_hist_dropped = self._conn_hist_dropped, 0
        if dropped:
            logger.warning(f"MH: Conn-History: {dropped} entries not written to the database (queue full)")
        if not reset and not todo:
            return
        ok = False
        try:
            with sql_db.transaction():
                if reset:
                    sql_db.conn_hist_delete_all()
                for ent in todo:
                    sql_db.conn_hist_insert(ent)
            ok = sql_db.db is not None
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'mh_conn_hist_db',
                          f"MH: Conn-History: {len(todo)} entries not written to the database: {ex!r}")
        with self._conn_hist_lock:
            self._conn_hist_flush = []
            if ok:
                return
            # keep them (and the reset) for the next round, newer entries after them;
            # a reset asked meanwhile drops them
            if not self._conn_hist_reset:
                self._conn_hist_pending = (todo + self._conn_hist_pending)[-CONN_HIST_PENDING_MAX:]
            self._conn_hist_reset = self._conn_hist_reset or reset
            if sql_db.db is None:
                logger.error("MH: Conn-History: database gone, history kept in popt_cfg.popt again")
                self._conn_hist_db = None
                self._conn_hist_pending = []
                self._conn_hist_reset = False

    def _conn_hist_query(self, query, keep) -> list:
        """ Entries of query(sql_db) plus entries not yet in the database that pass keep(), oldest
        first. Without database: memory entries that pass keep(). """
        sql_db = self._conn_hist_db
        with self._conn_hist_lock:
            if sql_db is None:
                return [e for e in self._conn_hist if keep(e)]
            waiting = [e for e in self._conn_hist_flush + self._conn_hist_pending if keep(e)]
        try:
            rows = query(sql_db)
        except Exception as ex:
            logger.error(f"MH: Conn-History query failed: {ex!r}")
            with self._conn_hist_lock:
                return [e for e in self._conn_hist if keep(e)]
        known = {_conn_key(e) for e in rows}
        rows += [e for e in waiting if _conn_key(e) not in known]
        rows.sort(key=lambda e: e.get('time') or datetime.min)
        return rows

    def get_conn_hist_since(self, since: datetime) -> list:
        """ All entries from `since` on (CLI CHIST/CSTAT), oldest first. """
        def query(sql_db):
            # pages go by ID; IDs follow the time (import sorted, then appended), but a page that is
            # partly older does not end the search - only a page without any entry in the period
            out, before_id = [], None
            while True:
                page = sql_db.conn_hist_page(before_id=before_id, limit=CONN_HIST_PAGE)
                hits = [ent for _rid, ent in page if (ent.get('time') or datetime.min) >= since]
                out += hits
                if not hits or len(page) < CONN_HIST_PAGE:
                    return out
                before_id = page[-1][0]
        return self._conn_hist_query(query, lambda e: (e.get('time') or datetime.min) >= since)

    def get_conn_hist_by_call(self, call: str) -> list:
        """ All entries of a call, every SSID (UserDB window), oldest first. """
        base = str(call or '').split('-')[0].upper()
        if not base:
            return []

        def query(sql_db):
            out = []
            for c in [base] + [f'{base}-{ssid}' for ssid in range(1, 16)]:     # AX.25 SSID 0..15, index each
                out += [ent for _rid, ent in sql_db.conn_hist_page(limit=CONN_HIST_ALL, call=c)]
            return out
        return self._conn_hist_query(query, lambda e: str(e.get('from_call', '')).split('-')[0].upper() == base)

    def load_conn_hist(self, before_id=None, limit: int = CONN_HIST_PAGE) -> tuple:
        """ Older entries for loading more while scrolling (from a worker, not the Tk thread):
        (entries oldest first, ID for the next call or None when there is nothing older).
        before_id None: older than the entries loaded at start. """
        sql_db = self._conn_hist_db
        if before_id is None:
            before_id = self._conn_hist_oldest_id
        if sql_db is None or before_id is None:
            return [], None
        try:
            page = sql_db.conn_hist_page(before_id=before_id, limit=limit)
        except Exception as ex:
            logger.error(f"MH: Conn-History query failed: {ex!r}")
            return [], None
        if not page:
            return [], None
        return [ent for _rid, ent in reversed(page)], page[-1][0]

    def save_conn_hist(self):
        """ Autosave and shutdown: database first, then the newest entries into popt_cfg.popt
        (with database) or the whole history (without). """
        self.conn_hist_task()
        with self._conn_hist_lock:
            hist = list(self._conn_hist)
            in_db = self._conn_hist_db is not None
        POPT_CFG.set_conn_hist(hist[-CONN_HIST_PICKLE_KEEP:] if in_db else hist)

    #########################
    # Pacman/Netplan
    def _load_path_data(self):
        logger.info("MH: loading Pacman Data")
        for ch_id, ch_data in POPT_CFG.get_pacman_data().items():
            try:
                path_data, last_hop, seed = ch_data
                self._path_ch_data[ch_id] = path_data, 'HOME', seed
            except ValueError:
                pass
        logger.info("MH: loading Netplan Data")
        for node, path_data in POPT_CFG.get_netplan_data().items():
            self._path_data[node] = path_data

    def save_pacman_data(self):
        logger.info('MH: Save Pacman Data')
        POPT_CFG.set_pacman_data(dict(self._path_ch_data))

    def save_netplan_data(self):
        logger.info('MH: Save Netplan Data')
        POPT_CFG.set_netplan_data(dict(self._path_data))

    def reset_pacman_data(self):
        self._path_data = LockedDict()

    def reset_pacman_ch_data(self, ch_id: int):
        self._path_ch_data[ch_id] = ({}, 'HOME', int(random.randint(1, 10000)))

    def pacman_new_ch_seed_(self, ch_id: int):
        path_data, last_hop, seed = self.get_pacman_ch_data(ch_id)
        seed = random.randint(1, 10000)
        self._path_ch_data[ch_id] = dict(path_data), str(last_hop), int(seed)

    def get_pacman_ch_data(self, ch_id: int):
        return tuple(self._path_ch_data.get(ch_id, ({}, 'HOME', int(random.randint(1, 10000)))))

    def get_netplan_data(self):
        return copy.deepcopy(dict(self._path_data))

    def set_pacman_ch_data(self, ch_id: int, data: tuple, port_id: int or None = None):
        self._path_ch_data[ch_id] = data
        # NetPlan Data
        if port_id is None:
            return
        node_tab: dict = data[0]
        for node, path in node_tab.items():
            old_data: list = self._path_data.get(port_id, {}).get(node, [])
            if path not in old_data:
                old_data.append(path)
                if port_id not in self._path_data:
                    self._path_data[port_id] = {}
                self._path_data[port_id][node] = old_data
