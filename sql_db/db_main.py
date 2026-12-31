import collections
import logging
import threading
import time
from datetime import datetime, timezone

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger, BBS_LOG
from cfg import constant
from cfg.constant import MYSQL, SQL_TIME_FORMAT
from fnc.sql_fnc import search_sql_injections
from fnc.str_fnc import convert_str_to_datetime
from fnc.line_end import to_cr
from sql_db.db_aprs_wx import AprsWxDBMixin
from sql_db.db_base import DBBase
from sql_db.db_bbs_read import BbsReadDBMixin
from sql_db.db_bbs_nntp import BbsNntpDBMixin
from sql_db.db_bbs_pop3 import BbsPop3DBMixin
from sql_db.db_bbs_search import BbsSearchDBMixin
from sql_db.db_bbs_mark import BbsMarkDBMixin
from sql_db.db_bbs_reroute import BbsRerouteDBMixin
from sql_db.db_migrate_backup import MigrationBackupMixin
from sql_db.db_bbs_hk import BbsHousekeepingDBMixin
from sql_db.db_bbs_bid import BbsBidDBMixin
from sql_db.db_bbs_net import BbsNetDBMixin, bbs_net_group_indexes, bbs_net_tables
from sql_db.db_checkpoint import CheckpointMixin
from sql_db.db_conn_hist import ConnHistDBMixin
from sql_db.db_export import MysqlMaintMixin
from sql_db.db_guestbook import GuestbookDBMixin
from sql_db.db_index_build import IndexBuildMixin
from sql_db.db_maint import sqlite_db_file
from sql_db.db_net_inventory import NetInventoryDBMixin, net_group_indexes, net_tables
from sql_db.db_peer_params import PeerParamsDBMixin, peer_params_group_indexes, peer_params_tables
from sql_db.db_bbs_hold import HOLD_REASON_MAX, BbsHoldMixin
from sql_db.db_size import DbSizeMixin
from sql_db.db_statistic import SCHEMA_TABLES, STAT_TX_COLS, StatisticDBMixin, stat_tables
from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError
from sql_db.sql_str import SQL_BBS_OUT_MAIL_TAB_IS_EMPTY, SQL_GET_LAST_MSG_ID, SQL_BBS_TABLES, \
    SQLITE_BBS_TABLES, USERDB_TABLES, SQLITE_USERDB_TABLES, APRS_TABLES, SQLITE_APRS_TABLES, PORT_STATISTIK_TAB, \
    SQLITE_PORT_STATISTIK_TAB, CONN_HIST_TABLES, SQLITE_CONN_HIST_TABLES, GROUP_INDEXES, \
    GUESTBOOK_TABLES, SQLITE_GUESTBOOK_TABLES, BBS_BID_TABLES, SQLITE_BBS_BID_TABLES


DEFAULT_MYSQL_PORT = 3306
SQLITE_DB_FILE = sqlite_db_file()          # keeps its name; 'name' of the database settings is the MySQL one
FWD_ID_MAX = 20                            # pms_fwd_q.FWDID VARCHAR(20)
WX_PENDING_MAX = 20000                     # PRIO 164 S3b: WX rows kept for the StatBatch at most (oldest go)
_WX_QUEUE_LOCK = threading.Lock()


def _stat_batch_holding() -> bool:
    """ PRIO 164 S3b: the StatBatch runs (core/stat_batch; late, sql_db needs no core module otherwise) """
    try:
        from core.stat_batch import holding
        return holding()
    except Exception:       # noqa: BLE001 - written at once as before
        return False
FWD_CALL_MAX = 10                          # pms_fwd_q.fwd_bbs_call VARCHAR(10)
FWD_MOVE_FLAGS = ('F',)                    # bbs_fwd_q_move: waiting in the table
FWD_MOVE_FLAGS_RESERVED = ('F', '$')       # ... with reserved=True: also loaded into the BBS queue (BBS>DB-18)
FWD_PATHS_DELETE_BATCH = 500               # P164 S6 / M8: fwdPaths/fwdNodes rows per lock hold



# learned forward ways (fwdPaths / fwdNodes), KOORDINATION>BBS-202 (JAGD_R_ZEILEN_R79 R5-R9): the bounds of the
# MySQL columns - node 10, Address 30, destR 10, path 300, hops TINYINT; at most FWD_HOPS hops (bbs_net_data.HOPS_MAX)
FWD_NODE_MAX, FWD_ADDR_MAX, FWD_REGION_MAX, FWD_PATH_MAX, FWD_HOPS = 10, 30, 10, 300, 30


def _fwd_hops(path) -> list:
    """ [(address, ts) | address, ...] -> [(call, address, ts|None)]: upper case, a call of 1-10 letters and
        digits, a box twice in a row once """
    out = []
    for el in list(path or ()):
        if isinstance(el, (tuple, list)):
            address, ts = (el[0] if el else ''), (el[1] if len(el) > 1 else None)
        else:
            address, ts = el, None
        address = str(address or '').strip().upper().strip('.')
        call = address.split('.')[0].split('-')[0]
        if not call.isalnum() or len(call) > FWD_NODE_MAX or (out and out[-1][0] == call):
            continue
        ts = ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
        out.append((call, address, ts))
        if len(out) >= FWD_HOPS:
            break
    return out


def _fwd_regions(address: str) -> list:
    """ the six regions destR1-6 of an H address: the last two always at the end (DEU.EU), the rest from the
        front; a short address ('MD7BBS.EU') never puts the call in a region (R5); a region over 10 characters
        gives none at all (R9) """
    parts = [p for p in str(address or '').split('.')[1:]]
    if parts and parts[-1] == 'WW':
        parts = parts[:-1]
    if any(not p or len(p) > FWD_REGION_MAX for p in parts):
        return [''] * 6
    if len(parts) > 6:
        parts = parts[:4] + parts[-2:]
    if len(parts) >= 2:
        return parts[:-2] + [''] * (6 - len(parts)) + parts[-2:]
    return [''] * (6 - len(parts)) + parts


def _fwd_time(ts) -> str:
    """ R6: the time of the R: line (never later than now); without one the arrival """
    now = time.time()
    when = now if ts is None else min(float(ts), now)
    return datetime.fromtimestamp(when).strftime(SQL_TIME_FORMAT)


def _fwd_rows_merged(rows) -> list:
    """ R8: rows of older versions may hold the same way in lower case - read as one (first one wins: the order
        of the query), nothing is deleted """
    out, seen = [], set()
    for row in rows or ():
        if not isinstance(row, (tuple, list)) or len(row) < 3:
            out.append(row)
            continue
        row = list(row)
        row[0] = str(row[0] or '').upper()
        row[2] = str(row[2] or '').upper()
        key = (row[0], row[2])
        if key in seen:
            continue
        seen.add(key)
        out.append(tuple(row))
    return out


class _FwdMoveAbort(Exception):
    """ bbs_fwd_q_move: the check after the UPDATE failed - roll the transaction back """


def db_settings() -> dict:
    """
    Database settings, read once at start (B14, data plan S1): POPT_CFG.get_db_cfg() of DEV-Config when this
    PoPT has it, else the constants of cfg/constant.py as before. Contains the password: never log it.
    """
    try:
        from cfg.popt_config import POPT_CFG
        getter = getattr(POPT_CFG, 'get_db_cfg', None)
        if callable(getter):
            settings = getter()
            if isinstance(settings, dict) and settings.get('backend') in ('sqlite', 'mysql'):
                return settings
            logger.warning("Database: database settings of the config not usable, using cfg/constant.py")
    except Exception as e:
        logger.warning(f"Database: database settings of the config not readable ({type(e).__name__}), "
                       f"using cfg/constant.py")
    return {
        'backend': 'mysql' if MYSQL else 'sqlite',
        'host': getattr(constant, 'MYSQL_HOST', ''),
        'port': int(getattr(constant, 'MYSQL_PORT', DEFAULT_MYSQL_PORT)),
        'name': getattr(constant, 'MYSQL_DB', ''),
        'user': getattr(constant, 'MYSQL_USER', ''),
        'password': getattr(constant, 'MYSQL_PASS', ''),
    }


def popt_schema(mysql: bool) -> dict:
    """
    {table: [CREATE TABLE, CREATE INDEX ...]} of every table PoPT creates (all groups of check_tables_exists, the
    statistics tables, popt_schema), for the given backend. The import of a neutral export creates only these
    tables, with this DDL, never with DDL from the export (SECURITY>DB-1 M1, sql_db/db_export.py).
    """
    if mysql:
        groups = (SQL_BBS_TABLES, USERDB_TABLES, APRS_TABLES, PORT_STATISTIK_TAB, CONN_HIST_TABLES, GUESTBOOK_TABLES,
                  BBS_BID_TABLES, net_tables(True), bbs_net_tables(True), stat_tables(True), peer_params_tables(True),
                  SCHEMA_TABLES)
    else:
        groups = (SQLITE_BBS_TABLES, SQLITE_USERDB_TABLES, SQLITE_APRS_TABLES, SQLITE_PORT_STATISTIK_TAB,
                  SQLITE_CONN_HIST_TABLES, SQLITE_GUESTBOOK_TABLES, SQLITE_BBS_BID_TABLES, net_tables(False),
                  bbs_net_tables(False), stat_tables(False), peer_params_tables(False), SCHEMA_TABLES)
    out = {}
    for group in groups:
        for table, ddl in group.items():
            out.setdefault(table, [ddl])
    indexes = [ix for group in GROUP_INDEXES.values() for ix in group]
    indexes += list(net_group_indexes()) + list(bbs_net_group_indexes()) + list(peer_params_group_indexes())
    for table, _name, sqlite_ddl, mysql_ddl in indexes:
        ddl = mysql_ddl if mysql else sqlite_ddl
        if ddl and table in out and ddl not in out[table]:
            out[table].append(ddl)
    return out


class SQL_Database(DBBase, ConnHistDBMixin, GuestbookDBMixin, BbsBidDBMixin, BbsNetDBMixin, BbsReadDBMixin,
                   AprsWxDBMixin, StatisticDBMixin, NetInventoryDBMixin, BbsHoldMixin, DbSizeMixin,
                   IndexBuildMixin, MysqlMaintMixin, CheckpointMixin, PeerParamsDBMixin, BbsSearchDBMixin,
                   BbsMarkDBMixin, BbsPop3DBMixin, BbsNntpDBMixin, BbsRerouteDBMixin,
                   MigrationBackupMixin, BbsHousekeepingDBMixin):
    _wx_pending = None          # PRIO 164 S3b: deque of (query, data) while the StatBatch holds (_wx_queue)

    def __init__(self, port_handler, db_cfg: dict = None):
        """ db_cfg: backend/host/port/name/user/password; None: db_settings() (config, else cfg/constant.py). """
        self._logTag = "Database: "
        self._init_base()
        self.background_indexes = True      # SOLL S2: a missing index is built in the background
        logger.info("Database: Init")
        # ##########
        self.error = False
        self._port_handler = port_handler  # TODO delete when UserDB is SQL
        # self.cfg_mysql = True
        settings = db_cfg if isinstance(db_cfg, dict) else db_settings()
        self.MYSQL = settings.get('backend') == 'mysql'
        if self.MYSQL:
            logger.info("Database: set to MYSQL-Server")
            try:
                from sql_db.my_sql import SQL_DB
            except ImportError:
                self.MYSQL = False
                # L13: shown to the user (db_state()['fallback'], string db_fallback_msg): the data is split now
                self._fallback = 'mysql_connector_missing'
                logger.warning("Database: Python mysql_connector not installed !!\n"
                               "pip install mysql-connector-python~=8.1.0")
                logger.info("Database: fallback to SQLite")
                from sql_db.sqlite import SQL_DB
        else:
            logger.info("Database: set to SQLite")
            from sql_db.sqlite import SQL_DB

        if self.MYSQL:
            self._db_config = {
                'user': settings.get('user', ''),
                'password': settings.get('password', ''),       # never log _db_config
                'host': settings.get('host', ''),
                'port': int(settings.get('port') or DEFAULT_MYSQL_PORT),
                'database': settings.get('name', ''),
                'raise_on_warnings': False,     # warnings are logged throttled by my_sql (KOORDINATION 21.12.)
                'get_warnings': True,
            }
        else:
            self._db_config = {'database': SQLITE_DB_FILE}
        self.db = None
        self.init_error = ''                # why the database could not be opened (L1: shown at start by the core)
        try:
            self.db = SQL_DB(self._db_config)
            logger.info("Database: Init complete")
        except SQLConnectionError as e:
            self.error = True
            self.init_error = str(e) or type(e).__name__
            logger.error(f"Database: Init Error ! {e or ''}")
        self.start_checkpointer()           # SQLite: WAL checkpoints outside the commits (DB>CORE-9)


        # DEV
        """
        if self.db:
            # self._drope_tabel()
            self.bbs_get_fwdPaths()
        """

    def __del__(self):
        if self.db:
            self.db.close()

    def _db_cleanup(self):
        logger.info(self._logTag + 'wird aufgeräumt')
        self._bbs_trash_fwdQ()

    def close_db(self):
        if not self.stop_checkpointer():
            logger.warning(self._logTag + 'checkpoint thread still running, closing anyway')
        if not self.stop_index_build():
            logger.warning(self._logTag + 'index build still running, closing anyway')
        if self.db:
            logger.info(self._logTag + 'wird beendet')
            try:
                self._db_commit()
                time.sleep(0.1)
                self._db_cleanup()
                time.sleep(0.1)
            except (SQLSyntaxError, SQLConnectionError) as ex:
                # read-only or full storage: the connections are closed all the same (bug hunt DB 22.12.)
                logger.error(self._logTag + f'Aufräumen beim Beenden fehlgeschlagen: {ex}')
            logger.info(self._logTag + 'wird geschlossen')
            self._close_reader()
            with self._lock:
                if self.db:
                    self.db.close()
                    self.db = None
            logger.info(self._logTag + 'geschlossen')

    def check_tables_exists(self, tables: str):
        group = tables
        if not self.error:
            logger.info(self._logTag + f'überprüfe Tabellen: {tables}')
            ret = self._call_backend(lambda db: db.get_all_tables())
            if ret is not None:
                if self.MYSQL:
                    tables = {
                        'bbs': SQL_BBS_TABLES,
                        'user_db': USERDB_TABLES,
                        'aprs': APRS_TABLES,
                        'port_stat': PORT_STATISTIK_TAB,
                        'conn_hist': CONN_HIST_TABLES,
                        'guestbook': GUESTBOOK_TABLES,
                        'bbs_bid': BBS_BID_TABLES,
                        'net_inventory': net_tables(True),
                        'bbs_net': bbs_net_tables(True),
                        'peer_params': peer_params_tables(True),
                        # 'mh': MH_TABLES,
                    }.get(tables, {})
                else:
                    tables = {
                        'bbs': SQLITE_BBS_TABLES,
                        'user_db': SQLITE_USERDB_TABLES,
                        'aprs': SQLITE_APRS_TABLES,
                        'port_stat': SQLITE_PORT_STATISTIK_TAB,
                        'conn_hist': SQLITE_CONN_HIST_TABLES,
                        'guestbook': SQLITE_GUESTBOOK_TABLES,
                        'bbs_bid': SQLITE_BBS_BID_TABLES,
                        'net_inventory': net_tables(False),
                        'bbs_net': bbs_net_tables(False),
                        'peer_params': peer_params_tables(False),
                        # 'mh': SQLITE_MH_TABLES,
                    }.get(tables, {})
                # S2b: hour/day/run-time/station tables with the port statistics; popt_schema with any group
                tables = dict(tables, **(stat_tables(self.MYSQL) if group == 'port_stat' else {}), **SCHEMA_TABLES)
                for tab in tables.keys():
                    if tab not in ret:
                        # Expected after an update; a failing CREATE is logged as ERROR by the query layer
                        logger.info(self._logTag + f"Table {tab} missing, creating it")
                        self.create_db_tables(tables[tab])
                if group == 'port_stat':
                    self._stat_migrate()            # S2c: tx columns in hour/day tables of older states
                if group == 'bbs':
                    self._fwd_migrate()             # PRIO 185 G: fwdPaths.lastPN in an older table
                if group == 'guestbook':
                    self._gb_migrate()              # R82: pinned column in an older cli_guestbook
                if group == 'peer_params':
                    self._peer_migrate()            # R47: modulo 128 (TINYINT UNSIGNED) in an older MySQL table
                indexes = {'net_inventory': net_group_indexes, 'bbs_net': bbs_net_group_indexes,
                           'peer_params': peer_params_group_indexes}.get(
                    group, lambda: GROUP_INDEXES.get(group, ()))()
                for table, name, sqlite_ddl, mysql_ddl in indexes:
                    ddl = mysql_ddl if self.MYSQL else sqlite_ddl
                    if ddl:
                        self._want_index(table, name, ddl)
                # self.create_db_var()

    def _stat_migrate(self):
        """ S2c: adds missing tx columns; a failure is logged, the TX sums then stay out of hours/days. """
        try:
            for col in self.stat_migrate_columns():
                logger.info(self._logTag + f"column {col} added")
        except SQLSyntaxError as e:
            logger.error(self._logTag + f"tx columns not added: {e}")

    def _fwd_migrate(self):
        """ PRIO 185 G: adds fwdPaths.lastPN; a failure is logged, the PN-only ways are then empty (BBS falls back). """
        try:
            for col in self.fwd_paths_migrate_columns():
                logger.info(self._logTag + f"column {col} added")
        except SQLSyntaxError as e:
            logger.error(self._logTag + f"fwdPaths.lastPN not added: {e}")

    def _gb_migrate(self):
        """ R82: adds cli_guestbook.pinned; a failure is logged, the guestbook then works without pins. """
        try:
            for col in self.gb_migrate_columns():
                logger.info(self._logTag + f"column {col} added")
        except SQLSyntaxError as e:
            logger.error(self._logTag + f"cli_guestbook.pinned not added: {e}")

    def _peer_migrate(self):
        """ R47: widens peer_params.modulo; a failure is logged, rows of modulo-128 peers then fail to write. """
        try:
            for col in self.peer_params_migrate():
                logger.info(self._logTag + f"column {col} widened to TINYINT UNSIGNED")
        except SQLSyntaxError as e:
            logger.error(self._logTag + f"peer_params.modulo not widened: {e}")

    def _index_exists(self, table: str, name: str) -> bool:
        if self.MYSQL:
            ret = self._send_query_bin("SELECT COUNT(*) FROM information_schema.statistics "
                                       "WHERE table_schema = DATABASE() AND table_name = %s AND index_name = %s;",
                                       (table, name))
        else:
            ret = self._send_query_bin("SELECT COUNT(*) FROM sqlite_master WHERE type = 'index' AND tbl_name = %s "
                                       "AND name = %s;", (table, name))
        return bool(ret and ret[0][0])

    def _ensure_index(self, table: str, name: str, ddl: str):
        """ Creates the index if it is missing. A failure is logged; PoPT runs on without the index. """
        try:
            if self._index_exists(table, name):
                return
            logger.info(self._logTag + f"Index {name} on {table} missing, creating it (may take a while) ...")
            start = time.monotonic()
            self._commit_query(ddl)
            logger.info(self._logTag + f"Index {name} on {table} created in {time.monotonic() - start:.1f} s")
        except SQLSyntaxError as e:
            logger.warning(self._logTag + f"Index {name} on {table} not created: {e}")

    def create_db_tables(self, query):
        if self.db:
            self._commit_query(query)

    # columns of pms_in_msg filled from the old mail tables pms_pn_msg / pms_bl_msg (before 2.117.0)
    OLD_MAIL_COLUMNS = ('BID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'size', 'subject', 'header', 'msg',
                        'path', 'time', 'rx_time', 'new', 'flag')

    def _table_columns(self, table: str) -> set:
        if self.MYSQL:
            ret = self._run("SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() "
                            "AND table_name = %s;", (table,))
            return {str(r[0]) for r in ret or ()}
        return {str(r[1]) for r in self._run(f"PRAGMA table_info({table});") or ()}

    def update_db_tables(self):
        """
        DBs before 2.117.0: moves the mails of pms_pn_msg (typ 'P') and pms_bl_msg (typ 'B') into pms_in_msg,
        oldest rx_time first, then drops the old tables.
        Bug hunt DB migration (22.12.): the old code read the rows by position as if they began with MSGID; the old
        tables have none, so every start with such a DB ended in an IndexError (PoPT did not start) and nothing was
        moved. Now by column name, both tables or either one, in ONE transaction (SQLite: the copy and the DROP
        together; MySQL commits at DROP, so a mail already moved (same BID and typ) is never copied twice).
        """
        if not self.db:
            return
        if self.MYSQL:
            query = "SHOW TABLES;"
        else:
            query = "SELECT name FROM sqlite_master WHERE type ='table' AND  name NOT LIKE 'sqlite_%';"
        ret = self._commit_query(query) or ()
        names = {str(tab[0]) for tab in ret}
        old = [(tab, typ) for tab, typ in (('pms_pn_msg', 'P'), ('pms_bl_msg', 'B')) if tab in names]
        if not old:
            return
        logger.info("Database: Table pms_pn_msg and pms_bl_msg get modified")
        cols = ', '.join(self.OLD_MAIL_COLUMNS)
        parts, data = [], []
        for tab, typ in old:
            have = self._table_columns(tab)
            sel = ', '.join(f"o.{c}" if c in have else 'NULL' for c in self.OLD_MAIL_COLUMNS)
            parts.append(f"SELECT {sel}, %s AS typ FROM {tab} o WHERE NOT EXISTS "
                         f"(SELECT 1 FROM pms_in_msg i WHERE i.BID = o.BID AND i.typ = %s)")
            data += [typ, typ]
        with self.transaction():
            # MySQL needs a derived table to order a UNION before the INSERT
            self._run(f"INSERT INTO pms_in_msg ({cols}, typ) SELECT * FROM ({' UNION ALL '.join(parts)}) m "
                      f"ORDER BY m.rx_time, m.typ DESC;", tuple(data), commit=True)
            for tab, _typ in old:
                self._run(f"DROP TABLE {tab};", commit=True)
        logger.info("Database: Table pms_pn_msg and pms_bl_msg get modified. Done !")

    def _drope_tabel(self):
        if self.db:
            query = "DROP TABLE PortStatistik;"
            self._commit_query(query)

    def db_commit(self):
        self._db_commit()

    ############################################################
    # BBS - PMS
    def bbs_check_mid_exists(self, bid_mid: str):

        # parameterised query: a pattern hit is logged only (A8 / N2/7)
        search_sql_injections(bid_mid)
        # query = f"SELECT EXISTS(SELECT pms_pn_msg.BID FROM pms_pn_msg WHERE BID = 'MD2SAW');"
        query = "SELECT EXISTS(SELECT pms_in_msg.BID FROM pms_in_msg WHERE BID = %s);"
        ret = self._send_query_bin(query, (bid_mid,))
        return bool(ret and ret[0][0])

    def bbs_check_fwdID_exists(self, fwd_id: str):
        query = "SELECT EXISTS(SELECT FWDID FROM pms_fwd_q WHERE FWDID = %s);"
        ret = self._send_query_bin(query, (fwd_id,))
        return bool(ret and ret[0][0])

    def bbs_insert_msg_fm_fwd(self, msg_struc: dict):
        bid = msg_struc.get('bid_mid', '')
        from_call = msg_struc.get('sender', '')
        from_bbs = msg_struc.get('sender_bbs', '')
        flag = msg_struc.get('flag', '')
        typ = msg_struc.get('message_type', '')
        to_bbs = msg_struc.get('recipient_bbs', '')
        to_call = msg_struc.get('receiver', '')
        subject = msg_struc.get('subject', '')
        path = str(msg_struc.get('path', []))
        # GCV-68 (KOORDINATION>BBS-311, doc/protokolle/zeilenende.md): a new mail is stored with CR line ends (CR LF,
        # LF CR, LF -> CR); before CR LF became LF. Stored mails stay as they are - every reader takes both
        msg = to_cr(msg_struc.get('msg', b''))
        header = to_cr(msg_struc.get('header', b''))
        msg_size = msg_struc.get('message_size', '')
        msg_time = msg_struc.get('time', '')
        rx_time = datetime.now().strftime(SQL_TIME_FORMAT)
        try:
            msg_size = int(msg_size)
        except ValueError:
            msg_size = 0

        if not bid or \
                not from_call or \
                not to_call or \
                not msg_size or \
                typ not in ['B', 'P']:
            return False
        # KOORDINATION>BBS-244 (audit A8, N2/7): the INSERT is parameterised, so a pattern hit
        # never drops the mail; the log names the fields only, never their text.
        hits = [name for name, val in (('from_call', from_call), ('from_bbs', from_bbs), ('to_call', to_call),
                                       ('to_bbs', to_bbs), ('subject', subject), ('msg', msg))
                if search_sql_injections(val)]
        if hits:
            log_throttled(logger, logging.WARNING, ('sqlinj_fwd',),
                          f"SQL injection pattern in mail {str(bid)[:16]!r} ({', '.join(hits)}), stored anyway")
        """
        table = {
            'P': 'pms_in_msg',
            'B': 'pms_in_msg',
            'T': 'pms_in_msg'  # TODO
        }[typ]
        """
        query = ("INSERT INTO pms_in_msg "
                 "(BID, from_call, from_bbs, to_call, to_bbs, size, subject, path, msg, header, time, rx_time, flag, typ)"
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);")
        query_data = (bid,
                      from_call,
                      from_bbs,
                      to_call,
                      to_bbs,
                      msg_size,
                      subject,
                      path,
                      msg,
                      header,
                      msg_time,
                      rx_time,
                      flag,
                      typ)
        if flag == 'H' and self._hold_tables():
            # held mail (R41, BBS>DB-20): mail, reason and 'hold' log entry in one transaction
            reason = str(msg_struc.get('hold_reason', '') or '')[:HOLD_REASON_MAX]
            with self.transaction():
                msgid = self._insert(query, query_data)
                if msgid:
                    self._hold_note(msgid, bid, reason, time.time())
            if not msgid:
                return False
        else:
            res = self._commit_query_bin(query, query_data)
            if res is None:
                return False
        self._fwd_paths_insert(msg_struc.get('fwd_path', []), msg_struc.get('message_type', ''))  # TODO don't like accessing DB so many times
        self._fwd_path_node_insert(msg_struc.get('fwd_path', []))  # TODO don't like accessing DB so many times
        return True

    def bbs_get_MID(self):
        ret = self._send_query(SQL_BBS_OUT_MAIL_TAB_IS_EMPTY)
        if not ret or ret[0][0]:
            return 0
        ret = self._send_query(SQL_GET_LAST_MSG_ID)
        return ret[0][0] if ret else 0

    def bbs_insert_new_msg(self, msg_struc: dict):
        # _bid = msg_struc.get('bid_mid', '')
        # R:231101/0101Z @:MD2BBS.#SAW.SAA.DEU.EU #:18445 [Salzwedel] $:18445-MD2BBS
        query = ("INSERT INTO `pms_out_msg` "
                 "(from_call, "
                 "from_bbs, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs, "
                 "to_bbs_call, "
                 "size, "
                 "subject, "
                 "msg, "
                 "header, "
                 "time, "
                 "utctime, "
                 "type) "
                 f"VALUES ({', '.join(['%s'] * 13)});")
        query_data = (
            msg_struc.get('sender', ''),
            msg_struc.get('sender_bbs', ''),
            msg_struc.get('sender_bbs', '').split('.')[0],
            msg_struc.get('receiver', ''),
            msg_struc.get('recipient_bbs', ''),
            msg_struc.get('recipient_bbs', '').split('.')[0],
            msg_struc.get('message_size', 0),
            msg_struc.get('subject', ''),
            msg_struc.get('msg', b''),
            msg_struc.get('header') or None,    # BBS-151: the R: lines of an imported mail (bbs_forward.md 3.15)
            datetime.now().strftime(SQL_TIME_FORMAT),
            datetime.now(timezone.utc).strftime(SQL_TIME_FORMAT),
            msg_struc.get('message_type', ''),
        )
        # the MID of THIS row (bug hunt DB 22.12.): 'last MID' read afterwards was another mail's when a second
        # thread (GUI new mail, core system mail, forward) inserted in between
        return self._insert(query, query_data) or 0

    def bbs_insert_incoming_msg_to_fwd(self, msg_struc: dict):
        # _bid = msg_struc.get('bid_mid', '')
        # R:231101/0101Z @:MD2BBS.#SAW.SAA.DEU.EU #:18445 [Salzwedel] $:18445-MD2BBS
        query = ("INSERT INTO `pms_out_msg` "
                 "(BID, "
                 "from_call, "
                 "from_bbs, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs, "
                 "to_bbs_call, "
                 "size, "
                 "subject, "
                 "header, "
                 "msg, "
                 "time, "
                 "utctime, "
                 "flag, "
                 "type) "
                 f"VALUES ({', '.join(['%s'] * 15)});")
        query_data = (
            msg_struc.get('bid_mid', ''),
            msg_struc.get('sender', ''),
            msg_struc.get('sender_bbs', ''),
            msg_struc.get('sender_bbs', '').split('.')[0],
            msg_struc.get('receiver', ''),
            msg_struc.get('recipient_bbs', ''),
            msg_struc.get('recipient_bbs', '').split('.')[0],
            msg_struc.get('message_size', 0),
            msg_struc.get('subject', ''),
            msg_struc.get('header', b''),
            msg_struc.get('msg', b''),
            datetime.now().strftime(SQL_TIME_FORMAT),
            datetime.now(timezone.utc).strftime(SQL_TIME_FORMAT),
            msg_struc.get('flag', 'E'),
            msg_struc.get('message_type', ''),
        )
        # the MID of THIS row (bug hunt DB 22.12.): 'last MID' read afterwards was another mail's when a second
        # thread (GUI new mail, core system mail, forward) inserted in between
        return self._insert(query, query_data) or 0

    OUT_EDIT_FLAGS = ('E', 'VL')    # what bbs_update_out_msg may overwrite: a draft, a template

    def bbs_update_out_msg(self, msg_struc: dict, flags=OUT_EDIT_FLAGS):
        """ flags: the flags the row may have (a subset of OUT_EDIT_FLAGS; bbs.msg_save: ('E',) only, R55) """
        flags = tuple(flags or ())
        if not flags or any(f not in self.OUT_EDIT_FLAGS for f in flags):
            raise ValueError(f'flags: a subset of {self.OUT_EDIT_FLAGS}')
        flag_in = ', '.join(['%s'] * len(flags))
        mid = msg_struc.get('mid', '')
        from_call = msg_struc.get('sender', '')
        from_bbs = msg_struc.get('sender_bbs', '')
        from_bbs_call = msg_struc.get('sender_bbs', '').split('.')[0]
        to_call = msg_struc.get('receiver', '')
        to_bbs = msg_struc.get('recipient_bbs', '')
        to_bbs_call = msg_struc.get('recipient_bbs', '').split('.')[0]
        subject = msg_struc.get('subject', '')
        msg = msg_struc.get('msg', b'')
        typ = msg_struc.get('message_type', '')
        msg_size = msg_struc.get('message_size', 0)
        msg_time = datetime.now().strftime(SQL_TIME_FORMAT)
        utctime = datetime.now(timezone.utc).strftime(SQL_TIME_FORMAT)
        query = ("UPDATE pms_out_msg SET "
                 "from_call=%s, "
                 "from_bbs=%s, "
                 "from_bbs_call=%s, "
                 "to_call=%s, "
                 "to_bbs=%s, "
                 "to_bbs_call=%s, "
                 "size=%s, "
                 "subject=%s, "
                 "msg=%s, "
                 "time=%s, "
                 "utctime=%s, "
                 f"type=%s WHERE MID=%s AND flag IN ({flag_in});"       # a draft or template only
                 )
        query_data = (from_call,
                      from_bbs,
                      from_bbs_call,
                      to_call,
                      to_bbs,
                      to_bbs_call,
                      msg_size,
                      subject,
                      msg,
                      msg_time,
                      utctime,
                      typ,
                      mid) + flags
        # KOORDINATION>BBS-105: never a mail in the forward or a received one's number (the callers check before,
        # the WHERE closes the time between); False when no draft / template has this MID
        if not mid:
            return False
        self._commit_query_bin(query, query_data)
        rows = self._send_query_bin(f"SELECT COUNT(*) FROM pms_out_msg WHERE MID=%s AND flag IN ({flag_in});",
                                    (mid,) + flags)
        return bool(rows) and rows[0][0] > 0

    def bbs_insert_local_msg_to_fwd(self, msg_struc: dict):
        bid = msg_struc.get('bid_mid', '')
        mid = msg_struc.get('mid', 0)
        typ = msg_struc.get('message_type', '')
        flag = msg_struc.get('flag', '')
        if any((
                not bid,
                not mid,
                not typ,
                flag not in ['E', 'F'],  # TODO just 'E' for local ??
        )):
            return False
        flag = str(msg_struc['flag'])
        msg_struc['flag'] = 'F'  # MSG flagged for forward
        fwd_id = bid + '-' + msg_struc.get('fwd_bbs_call', '')
        if self.bbs_check_fwdID_exists(fwd_id):
            logger.error(f"BBS Warning: FWD-ID {fwd_id} exists!")
            BBS_LOG.error(f"BBS Warning: FWD-ID {fwd_id} exists!")
            return False
        # R:231101/0101Z @:MD2BBS.#SAW.SAA.DEU.EU #:18445 [Salzwedel] $:18445-MD2BBS
        # path = str(msg_struc.get('path', []))
        header = msg_struc.get('header', b'')
        tx_time = msg_struc.get('tx-time', '')
        # utctime = msg_struc.get('utctime', '')

        query = ("UPDATE pms_out_msg SET "
                 "BID=%s, "
                 "header=%s, "
                 "tx_time=%s, "
                 "flag=%s WHERE MID=%s;"
                 )
        query_data = (
            bid,
            header,
            tx_time,
            flag,
            mid,
        )
        self._commit_query_bin(query, query_data)

        query = ("INSERT INTO `pms_fwd_q` "
                 "(FWDID, "
                 "BID, "
                 "MID, "
                 "from_call, "
                 "from_bbs, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "subject, "
                 "size, "
                 "type) "
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);")
        query_data = (fwd_id,
                      bid,
                      mid,
                      msg_struc.get('sender'),
                      msg_struc.get('sender_bbs'),
                      msg_struc.get('sender_bbs_call'),
                      msg_struc.get('receiver'),
                      msg_struc.get('recipient_bbs'),
                      msg_struc.get('recipient_bbs_call'),
                      msg_struc.get('fwd_bbs_call'),
                      msg_struc.get('subject'),
                      msg_struc.get('message_size'),
                      typ,
                      )
        self._commit_query_bin(query, query_data)
        self.bbs_insert_msg_fm_fwd(msg_struc=msg_struc)
        return True

    def bbs_insert_msg_to_fwd(self, msg_struc: dict):
        bid = msg_struc.get('bid_mid', '')
        mid = msg_struc.get('mid', 0)
        typ = msg_struc.get('message_type', '')
        flag = msg_struc.get('flag', '')
        if any((
                not bid,
                not mid,
                not typ,
                flag not in ['E', 'F'],
        )):
            return False
        flag = str(msg_struc['flag'])
        msg_struc['flag'] = 'F'  # MSG flagged for forward
        fwd_id = bid + '-' + msg_struc.get('fwd_bbs_call', '')
        if self.bbs_check_fwdID_exists(fwd_id):
            logger.error(f"BBS Warning: FWD-ID {fwd_id} exists!")
            BBS_LOG.error(f"BBS Warning: FWD-ID {fwd_id} exists!")
            return False
        # R:231101/0101Z @:MD2BBS.#SAW.SAA.DEU.EU #:18445 [Salzwedel] $:18445-MD2BBS
        # path = str(msg_struc.get('path', []))
        header = msg_struc.get('header', b'')
        tx_time = msg_struc.get('tx-time', '')
        # utctime = msg_struc.get('utctime', '')

        query = ("UPDATE pms_out_msg SET "
                 "BID=%s, "
                 "header=%s, "
                 "tx_time=%s, "
                 "flag=%s WHERE MID=%s;"
                 )
        query_data = (
            bid,
            header,
            tx_time,
            flag,
            mid,
        )
        self._commit_query_bin(query, query_data)

        query = ("INSERT INTO `pms_fwd_q` "
                 "(FWDID, "
                 "BID, "
                 "MID, "
                 "from_call, "
                 "from_bbs, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "subject, "
                 "size, "
                 "type) "
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);")
        query_data = (fwd_id,
                      bid,
                      mid,
                      msg_struc.get('sender'),
                      msg_struc.get('sender_bbs'),
                      msg_struc.get('sender_bbs_call'),
                      msg_struc.get('receiver'),
                      msg_struc.get('recipient_bbs'),
                      msg_struc.get('recipient_bbs_call'),
                      msg_struc.get('fwd_bbs_call'),
                      msg_struc.get('subject'),
                      msg_struc.get('message_size'),
                      typ,
                      )
        self._commit_query_bin(query, query_data)
        return True

    def bbs_get_msg_fm_outTab_by_mid(self, mid: int):
        query = "SELECT * FROM pms_out_msg WHERE MID=%s;"
        query_data = (mid,)
        res = self._commit_query_bin(query, query_data)
        if not res:
            return {}
        res = res[0]
        # [(12, None, 'MD2SAW', '', 'MD2SAW', 'MD2BBS', 9, 'TEST-MAIL', None, b'TEST 1234', None, None, 'P', 'E')]
        return {
            'mid': res[0],
            'bid_mid': res[1],
            'sender': res[2],
            'sender_bbs': res[3],
            'sender_bbs_call': res[4],
            'receiver': res[5],
            'recipient_bbs': res[6],
            'recipient_bbs_call': res[7],
            'message_size': res[8],
            'subject': res[9],
            'header': res[10],
            'msg': res[11],
            'time': res[12],
            'tx-time': res[13],
            'utctime': res[14],
            'message_type': res[15],
            'flag': res[16],
        }

    """
    def bbs_get_fwd_out_Tab(self):
        query = "SELECT * FROM pms_out_msg WHERE flag='F';"
        res = self._commit_query(query)
        return res
    """

    #######################
    # FWD
    def pms_get_active_fwd_q_for_GUI(self):
        query = ("SELECT FWDID, "
                 "BID, "
                 "from_call, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "type, "
                 "subject, "
                 "size, "
                 "flag, "
                 "tx_time "
                 # "FROM pms_fwd_q WHERE flag='F';")
                 # "FROM pms_fwd_q WHERE flag IN ('F', 'S=', '$');")
                 "FROM pms_fwd_q;")
        res = self._commit_query(query)
        return res

    # R46 (KOORDINATION>BBS-71): the forward queue window asked for the whole table every second; it filters by flag
    # here now (placeholders, read path).
    FWD_Q_GUI_ACTIVE_FLAGS = ('F', 'S=', 'SW', '$')

    def pms_get_fwd_q_for_GUI(self, active_only: bool = True):
        """ rows like pms_get_active_fwd_q_for_GUI; active_only: flags F, S=, SW, $ only, else all but DL """
        if active_only:
            marks, data = self._in_list(self.FWD_Q_GUI_ACTIVE_FLAGS)
            where = f"WHERE flag IN {marks}"
        else:
            where, data = "WHERE flag <> %s", ('DL',)
        query = ("SELECT FWDID, BID, from_call, from_bbs_call, to_call, to_bbs_call, fwd_bbs_call, type, subject, "
                 f"size, flag, tx_time FROM pms_fwd_q {where};")
        return self._send_query_bin(query, data)        # read path, placeholders (DB>BBS-23, B-0047)

    def pms_get_active_fwd_q(self):
        query = ("SELECT * FROM pms_fwd_q "
                 "WHERE flag='F' or flag='S=';")
        res = self._commit_query(query)
        return res

    def bbs_fwd_q_move(self, fwd_id: str, new_fwd_call: str, reserved=False):
        """
        58d stage 2 (BBS>DB-16): hands a waiting forward entry (flag 'F') over to another partner. ONE transaction
        under the DB lock: FWDID becomes BID + '-' + new_fwd_call, fwd_bbs_call the new call, try 0, tx_time NULL;
        all other columns stay. Either the old row is gone and the new one there, or nothing changed.
        reserved=True (BBS>DB-18) also moves a row with flag '$' (loaded into the BBS's forward queue in memory);
        the caller guarantees that no session to the old partner runs and has taken the entry out of its queue.
        The moved row always gets flag 'F', so the BBS loads it for the new partner. Sent, held or running rows
        ('S=', 'SW', 'S+', 'S-', 'H', 'DL', ...) are never moved.
        Returns the new FWDID; '' if not moved (no row with a movable flag, same partner, or the new FWDID exists:
        the partner has the mail already); None if the DB is off. A new FWDID longer than the column (20): ValueError (never cut: two targets could share one).
        """
        new_call = str(new_fwd_call or '').strip().upper()
        if not fwd_id or not new_call or len(new_call) > FWD_CALL_MAX:
            raise ValueError(f"bbs_fwd_q_move: bad target {new_fwd_call!r}")
        try:
            with self.transaction():
                flags = FWD_MOVE_FLAGS_RESERVED if reserved else FWD_MOVE_FLAGS
                flag_sql = ', '.join(['%s'] * len(flags))
                row = self._send_query_bin("SELECT BID, fwd_bbs_call FROM pms_fwd_q "
                                           f"WHERE FWDID = %s AND flag IN ({flag_sql});", (str(fwd_id),) + flags)
                if not row:
                    return None if self.db is None else ''
                bid, old_call = row[0]
                if str(old_call or '').upper() == new_call:
                    return ''
                new_id = f"{bid}-{new_call}"
                if len(new_id) > FWD_ID_MAX:
                    raise ValueError(f"bbs_fwd_q_move: FWDID longer than {FWD_ID_MAX}: {new_id!r}")
                if self._send_query_bin("SELECT 1 FROM pms_fwd_q WHERE FWDID = %s;", (new_id,)):
                    return ''
                self._commit_query_bin("UPDATE pms_fwd_q SET FWDID = %s, fwd_bbs_call = %s, flag = 'F', try = 0, "
                                       f"tx_time = NULL WHERE FWDID = %s AND flag IN ({flag_sql});",
                                       (new_id, new_call, str(fwd_id)) + flags)
                check = self._send_query_bin("SELECT FWDID FROM pms_fwd_q WHERE FWDID IN (%s, %s);",
                                             (str(fwd_id), new_id))
                if self.db is None:
                    return None
                if [r[0] for r in check or ()] != [new_id]:
                    raise _FwdMoveAbort()       # rolls the block back
                return new_id
        except _FwdMoveAbort:
            logger.warning(self._logTag + f"BBS fwd queue: move of {fwd_id} to {new_call} rolled back")
            return ''

    def bbs_set_fwd_q_fwdActive(self, fwd_id_list: list):
        temp, temp_data = self._in_list(fwd_id_list)
        query = ("UPDATE pms_fwd_q SET flag='$' "
                 f"WHERE FWDID IN {temp};")
        self._commit_query_bin(query, temp_data)

    def bbs_get_msg_fwd_check(self):
        """ The mails waiting for the forward check (flag '$'), marked 'F' as taken. P164 S6 / M6: one transaction,
            and only the rows read are marked (a mail stored between SELECT and UPDATE stayed unchecked as 'F');
            no UPDATE and so no empty commit when nothing waits (the check runs every minute). """
        with self.transaction():
            res = self._send_query_bin("SELECT * FROM pms_in_msg WHERE flag='$' ORDER BY MSGID;", ())
            if res:
                marks, data = self._in_list(row[0] for row in res)
                self._commit_query_bin(f"UPDATE pms_in_msg SET flag='F' WHERE flag='$' AND MSGID IN {marks};", data)
        return res

    # LL #######################
    def bbs_get_ll(self, call: str):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID,"
                 "typ "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' "
                 "and NOT flag='H' "
                 "and (to_call=%s or typ='B') "
                 "ORDER BY MSGID DESC ;")
        res = self._commit_query_bin(query, (call,))
        return res

    # L< #######################
    def bbs_get_l_from(self, from_call: str):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID,"
                 "typ "
                 "FROM pms_in_msg "
                 f"WHERE NOT flag='DL' "
                 f"and NOT flag='H' "
                 "and from_call=%s AND typ='B' "
                 "ORDER BY MSGID DESC ;")
        res = self._commit_query_bin(query, (from_call,))
        return res

    # L> #######################
    def bbs_get_l_to(self, to_call: str, own_call: str):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID,"
                 "typ "
                 "FROM pms_in_msg "
                 f"WHERE NOT flag='DL' "
                 f"and NOT flag='H' "
                 f"and ("
                 "(to_call=%s AND from_call=%s AND typ='P') or "
                 "(to_call=%s AND typ='B')"
                 ") "
                 "ORDER BY MSGID DESC ;")
        res = self._commit_query_bin(query, (to_call, own_call, to_call))
        return res

    # L@ #######################
    def bbs_get_l_at(self, to_bbs: str, own_call: str):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID,"
                 "typ "
                 "FROM pms_in_msg "
                 f"WHERE NOT flag='DL' "
                 f"and NOT flag='H' "
                 f"and "
                 # f"and ("
                 # f"(to_bbs LIKE '%{to_bbs}%' AND from_call='{own_call}' AND typ='P') or "
                 "to_bbs=%s AND typ='B' "
                 # f") "
                 "ORDER BY MSGID DESC ;")
        res = self._commit_query_bin(query, (to_bbs,))
        return res

    # PN #######################
    def bbs_get_pn_msg_Tab_by_call(self, call: str):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID "
                 "FROM pms_in_msg "
                 f"WHERE NOT flag='DL' "
                 f"and NOT flag='H' "
                 "and to_call=%s and typ='P' ORDER BY MSGID;")
        res = self._commit_query_bin(query, (call,))
        return res

    def bbs_get_pn_msg_Tab_for_GUI(self):
        query = ("SELECT MSGID, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "subject, "
                 "time, "
                 "new, "
                 "flag "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and typ='P' ORDER BY MSGID;")
        res = self._commit_query(query)
        return res

    def bbs_get_pn_msg_Tab_for_PMS(self, pms_user: list):
        user_str, user_data = self._in_list([str(x) for x in pms_user])
        query = ("SELECT BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "subject, "
                 "rx_time, "
                 "new, "
                 "flag,"
                 "time "
                 "FROM pms_in_msg "
                 f"WHERE to_call IN {user_str} "
                 "AND NOT flag='DL' "
                 "AND typ='P' ORDER BY MSGID;")
        res = self._commit_query_bin(query, user_data)
        return res

    def bbs_get_in_msg_by_BID(self, bid: str):
        if not bid:
            return []
        query = ("SELECT * "
                 "FROM pms_in_msg "
                 "WHERE BID=%s;")
        return self._commit_query_bin(query, (bid,))

    def bbs_get_in_msg_by_MID(self, mid: str):
        if not mid:
            return []
        query = ("SELECT typ, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "size, "
                 "subject, "
                 "header, "
                 "msg, "
                 "path, "  #####
                 "time, "
                 "rx_time, "  ##
                 "new, "  ##
                 "flag "
                 "FROM pms_in_msg "
                 "WHERE MSGID=%s;")
        return self._commit_query_bin(query, (mid,))

    def bbs_get_out_msg_by_MID(self, mid: str):
        if not mid:
            return []
        query = ("SELECT type, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "size, "
                 "subject, "
                 "header, "
                 "msg, "
                 # "path, "  #####
                 "time, "
                 "tx_time, "  ##
                 # "new, "   ##
                 "flag "
                 "FROM pms_out_msg "
                 "WHERE MID=%s;")
        return self._commit_query_bin(query, (mid,))

    def bbs_set_in_msg_notNew(self, bid: str):
        query = ("UPDATE pms_in_msg SET new=0 "
                 "WHERE BID=%s;")
        self._commit_query_bin(query, (bid,))

    def bbs_set_all_pn_msg_notNew(self):
        query = "UPDATE pms_in_msg SET new=0 WHERE typ='P';"
        self._commit_query(query)

    def bbs_set_all_pn_msg_notNew_for_call(self, call: str):
        # BBS hunt R65: a held mail (H) is not the user's yet - MR leaves it unread (the sysop reads it with RH)
        query = "UPDATE pms_in_msg SET new=0 WHERE typ='P' and NOT flag='H' and to_call=%s;"
        self._commit_query_bin(query, (call,))

    def bbs_get_new_pn_msgCount_for_Call(self, call: str):
        query = ("SELECT MSGID, "
                 "COUNT(*) "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and NOT flag='H' and to_call=%s and typ='P' and new=1;")   # H: no oracle
        res = self._send_query_bin(query, (call,))
        if not res:             # DB off or connection lost: _run returns None (was a TypeError for the caller)
            return 0
        try:
            return int(res[0][1])
        except (IndexError, ValueError, TypeError):
            return 0

        # return self.commit_query(query)

    def bbs_get_pn_msg_by_msg_id(self, msg_id: int, call: str):
        query = ("SELECT * "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and "
                 "NOT flag='H' and "            # BBS hunt R65: a held mail reads as 'not found' (sysop: RH)
                 "typ='P' and "
                 "MSGID=%s and "
                 "to_call=%s;")
        res = self._commit_query_bin(query, (msg_id, call))
        return res

    # BL #############################
    def bbs_get_bl_msg_by_msg_id(self, msg_id: int):
        query = ("SELECT * "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and "
                 "NOT flag='H' and "            # BBS hunt R65: as the lists (LB, L): a held bulletin is not there
                 "typ='B' and "
                 "MSGID=%s;")
        res = self._send_query_bin(query, (msg_id,))
        return res

    def bbs_get_bl_msg_Tab_for_GUI(self):
        query = ("SELECT MSGID, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "subject, "
                 "rx_time, "
                 "new, "
                 "flag "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and typ='B' ORDER BY MSGID;")
        res = self._send_query(query)
        return res

    def bbs_get_bl_msg_Tab_for_CLI(self):
        query = ("SELECT MSGID, "
                 "size, "
                 "to_call, "
                 "to_bbs, "
                 "from_call, "
                 "time, "
                 "subject, "
                 "new, "
                 "BID "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' "
                 "and NOT flag='H' "
                 "and typ='B' ORDER BY MSGID;")
        res = self._send_query(query)
        return res

    def bbs_get_bl_msg_for_GUI(self, bid: str):
        return self.bbs_get_in_msg_by_BID(bid=bid)

    def bbs_set_all_bl_msg_notNew(self):
        query = "UPDATE pms_in_msg SET new=0 WHERE typ='B';"
        self._commit_query(query)

    def bbs_get_fwd_q_Tab_for_GUI(self):
        query = ("SELECT BID, "
                 "from_call, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "subject, "
                 "size, "
                 "type, "
                 "flag, "
                 "tx_time "
                 "FROM pms_fwd_q WHERE NOT flag='DL';")
        res = self._send_query(query)
        return res

    def bbs_get_out_Tab_for_GUI(self):
        query = ("SELECT BID, "
                 "from_call, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs_call, "
                 # "fwd_bbs_call, "
                 "subject, "
                 "size, "
                 "type, "
                 "flag, "
                 "tx_time "
                 "FROM pms_out_msg WHERE NOT flag='DL';")
        res = self._send_query(query)
        return res

    def bbs_get_fwd_q_Tab_for_PMS(self, pms_user: list):
        user_str, user_data = self._in_list([str(x) for x in pms_user])
        query = ("SELECT BID, "
                 "from_call, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "subject, "
                 "size, "
                 "type, "
                 "flag, "
                 "tx_time "
                 "FROM pms_fwd_q "
                 f"WHERE from_call in {user_str} "
                 "AND NOT flag='DL';")
        res = self._send_query_bin(query, user_data)
        return res

    def bbs_get_fwd_q_Tab_for_BBS_gui(self):
        query = ("SELECT MID, "
                 "BID, "
                 "from_call, "
                 "from_bbs_call, "
                 "to_call, "
                 "to_bbs_call, "
                 "fwd_bbs_call, "
                 "type, "
                 "subject, "
                 "size, "
                 "flag, "
                 "try, "
                 "FWDID "
                 # "FROM pms_fwd_q WHERE flag='F';")
                 "FROM pms_fwd_q WHERE flag!='DL';")
        res = self._send_query(query)
        return res

    def bbs_get_hold_Tab_for_BBS_gui(self):
        query = ("SELECT MSGID, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 # "from_bbs, "   # fwd bbs
                 "typ, "
                 "subject, "
                 "size, "
                 "flag "
                 "FROM pms_in_msg "
                 "WHERE flag='H' ORDER BY MSGID;")

        res = self._send_query(query)
        return res

    def bbs_get_trash_inTab_for_BBS_gui(self):
        query = ("SELECT MSGID, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 # "from_bbs, "   # fwd bbs
                 "typ, "
                 "subject, "
                 "size, "
                 "flag "
                 "FROM pms_in_msg "
                 "WHERE flag IN ('DL', 'X') ORDER BY MSGID;")      # A7: expired mails (X) too

        res = self._send_query(query)
        return res

    def bbs_get_trash_outTab_for_BBS_gui(self):
        query = ("SELECT MID, "
                 "BID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 # "from_bbs, "   # fwd bbs
                 "type, "
                 "subject, "
                 "size, "
                 "flag "
                 "FROM pms_out_msg "
                 "WHERE flag='DL';")

        res = self._send_query(query)
        return res

    EMPTY_AT_MAX = 500      # BBS-106 repair: rows of one preview / one apply

    def bbs_in_empty_at(self, own_call: str):
        """ BBS-106 repair, preview (read only): bulletins with an empty @BBS that did not start here - received
            by forward before the fix (stored as 'WP@', counted as local, never forwarded). Own local bulletins
            (from_bbs is this BBS) stay out. -> [(MSGID, BID, from_call, from_bbs, to_call, subject, rx_time, flag)],
            at most EMPTY_AT_MAX, oldest first. """
        own = str(own_call or '').upper().split('-')[0]
        query = ("SELECT MSGID, BID, from_call, from_bbs, to_call, subject, rx_time, flag FROM pms_in_msg "
                 "WHERE typ='B' AND (to_bbs='' OR to_bbs IS NULL) AND NOT flag='DL' ORDER BY MSGID;")
        rows = self._commit_query_bin(query, ()) or []
        out = []
        for row in rows:
            from_bbs_call = str(row[3] or '').upper().split('.')[0].split('-')[0]
            if own and from_bbs_call == own:
                continue
            out.append(tuple(row))
            if len(out) >= self.EMPTY_AT_MAX:
                break
        return out

    def bbs_in_set_empty_at(self, mids: list, to_bbs: str):
        """ BBS-106 repair, apply: the @BBS the sysop chose for these bulletins; only rows still without @BBS
            change. A mail the forward check had already taken as local ('F') is checked again ('$'), a held one
            ('H') keeps its flag and is routed after its release. -> [MSGID changed] """
        mids = [int(m) for m in mids][:self.EMPTY_AT_MAX]
        if not mids or not to_bbs:
            return []
        id_str, id_data = self._in_list(mids)
        guard = f"typ='B' AND (to_bbs='' OR to_bbs IS NULL) AND NOT flag='DL' AND MSGID IN {id_str}"
        with self.transaction():
            rows = self._commit_query_bin(f"SELECT MSGID FROM pms_in_msg WHERE {guard};", id_data) or []
            changed = [int(r[0]) for r in rows]
            if changed:
                ch_str, ch_data = self._in_list(changed)
                self._commit_query_bin("UPDATE pms_in_msg SET to_bbs=%s, "
                                       "flag=CASE WHEN flag='F' THEN '$' ELSE flag END "
                                       f"WHERE MSGID IN {ch_str};", (to_bbs,) + tuple(ch_data))
        return changed

    def bbs_unhold_msg_by_BID(self, bid_list: list):
        # id_str = "('" + "','".join(bid_list) + "')"
        id_str, id_str_data = self._in_list(bid_list)
        query = ("UPDATE pms_in_msg SET flag='$' "
                 f"WHERE BID in {id_str};")
        self._commit_query_bin(query, id_str_data)
        return True

    """
    def bbs_get_outMsg_by_BID(self, bid: str):
        query = "SELECT subject, header, msg FROM pms_out_msg WHERE BID=%s LIMIT 5;"
        query_data = (bid,)
        res = self._commit_query_bin(query, query_data)
        return res
    """

    def bbs_get_outMsg_by_BID(self, bid_list: list):
        if not bid_list:
            return []
        id_str, id_data = self._in_list(bid_list)
        query = (f"SELECT BID, subject, header, msg FROM pms_out_msg "
                 f"WHERE BID IN {id_str};")
        """
        query = "SELECT BID, subject, header, msg FROM pms_out_msg WHERE BID IN %s;"
        query_data = (self._convert_str_list(bid_list),)

        res = self._commit_query_bin(query, query_data)

        return res
        """
        res = self._send_query_bin(query, id_data)
        return res

    def bbs_get_sv_msg_Tab_for_GUI(self):
        query = ("SELECT MID, "
                 "from_call, "
                 "from_bbs, "
                 "to_call, "
                 "to_bbs, "
                 "subject, "
                 "time, "
                 "type "
                 "FROM pms_out_msg "
                 "WHERE flag='E';")
        res = self._send_query(query)
        return res

    def bbs_get_sv_msg_for_GUI(self, mid: str):
        if not mid:
            return []
        query = ("SELECT * "
                 "FROM pms_out_msg "
                 "WHERE MID=%s;")
        return self._send_query_bin(query, (mid,))

    def bbs_get_out_msg_for_GUI(self, bid: str):
        query = "SELECT * FROM pms_out_msg WHERE BID=%s;"
        return self._send_query_bin(query, (bid,))

    def bbs_ack_fwdQ_by_FWD_ID(self, fwd_id: str, flag: str):
        tx_time = datetime.now().strftime(SQL_TIME_FORMAT)
        # pms_fwd_q
        query = "UPDATE pms_fwd_q SET flag=%s, tx_time=%s WHERE FWDID=%s;"
        query_data = (flag, tx_time, fwd_id)
        self._commit_query_bin(query, query_data)
        query = ("SELECT BID, fwd_bbs_call "
                 "FROM pms_fwd_q "
                 "WHERE FWDID=%s;")
        return self._send_query_bin(query, (fwd_id,))

    def bbs_ack_outMsg_by_BID(self, bid: str, flag: str):
        """
        Forward answer of a partner BBS for one BID: the flag goes to pms_out_msg and to the incoming copy in
        pms_in_msg - except 'H': the partner holds the mail, that is no local hold here (BBS>DB-7, review BBS-23).
        """
        with self.transaction():
            self._commit_query_bin("UPDATE pms_out_msg SET flag=%s WHERE BID=%s;", (flag, bid))
            if flag != 'H':
                self._commit_query_bin("UPDATE pms_in_msg SET flag=%s WHERE BID=%s;", (flag, bid))

    def bbs_outMsg_wait_by_FWD_ID(self, fwd_id: str):
        query = "UPDATE pms_fwd_q SET flag='SW', try = try + 1 WHERE FWDID=%s;"
        query_data = (fwd_id,)
        self._commit_query_bin(query, query_data)

    def bbs_fwd_q_tries(self, fwd_id: str) -> int:
        """ R83 (BBS): the column try of one forward entry (the '=' / missing answers so far); 0 if none """
        res = self._send_query_bin("SELECT try FROM pms_fwd_q WHERE FWDID=%s;", (str(fwd_id),))
        try:
            return int(res[0][0] or 0)
        except (IndexError, TypeError, ValueError):
            return 0

    def bbs_fwd_q_reoffer(self, fwd_ids: list, flags: tuple) -> list:
        """ R83 (BBS 'Offer again'): forward entries with one of the given-up flags get 'F', try 0, tx_time NULL in
            one transaction. -> [(FWDID, BID, fwd_bbs_call)] of the rows changed; other flags stay untouched """
        ids, ids_data = self._in_list([str(f) for f in fwd_ids])
        marks, flag_data = self._in_list(list(flags))
        with self.transaction():
            rows = self._send_query_bin("SELECT FWDID, BID, fwd_bbs_call FROM pms_fwd_q "
                                        f"WHERE FWDID IN {ids} AND flag IN {marks};", ids_data + flag_data) or []
            if rows:
                done, done_data = self._in_list([r[0] for r in rows])
                self._commit_query_bin(f"UPDATE pms_fwd_q SET flag='F', try=0, tx_time=NULL WHERE FWDID IN {done};",
                                       done_data)
        return [tuple(r) for r in rows]

    def bbs_outMsg_release_wait_by_list(self, fwd_id_list: list):
        # fwd_id_list = ['000784MD2BOX-DBO527', '000784MD2BOX-MD2BBS']
        # id_list = [str(x) for x in fwd_id_list]
        # id_str = "('" + "','".join(id_list) + "')"
        id_str, id_str_data = self._in_list(fwd_id_list)
        query = f"UPDATE pms_fwd_q SET flag='S=' WHERE FWDID in {id_str};"
        self._commit_query_bin(query, id_str_data)

    def bbs_outMsg_release_all_wait(self):
        query = f"UPDATE pms_fwd_q SET flag='S=' WHERE flag='SW';"
        self._commit_query(query)
        query = f"UPDATE pms_fwd_q SET flag='F' WHERE flag='$';"
        self._commit_query(query)

    def pms_save_outMsg_by_MID(self, mid: str):
        if not mid:
            return False
        """
        _q = (
            "SELECT flag FROM pms_out_msg "
            f"WHERE MID='{mid}';"
              )

        msg_flag = self.commit_query(_q)
        if not msg_flag:
            return False
        if not msg_flag[0]:
            return False
        if not msg_flag[0][0]:
            return False
        flag = msg_flag[0][0]
        if flag == 'F':
            self.pms_setFlag_outMsg_by_MID(mid, 'E')
            self.pms_setFlag_fwdQ_by_MID(mid, 'E')
            return True
        """
        self.pms_copy_outMsg_by_MID(mid)
        return True

    def pms_setFlag_outMsg_by_MID(self, mid: str, flag: str):
        query = ("UPDATE pms_out_msg "
                 "SET flag=%s "
                 "WHERE MID=%s;")
        self._commit_query_bin(query, (flag, mid))
        return True

    def pms_setFlag_fwdQ_by_MID(self, mid: str, flag: str):
        query = ("UPDATE pms_fwd_q "
                 "SET flag=%s "
                 "WHERE MID=%s;")
        self._commit_query_bin(query, (flag, mid))

    def pms_copy_outMsg_by_MID(self, mid: str):
        if not mid:
            return []
        q = ("INSERT INTO `pms_out_msg` "
             "(from_call, "
             "from_bbs, "
             "from_bbs_call, "
             "to_call, "
             "to_bbs, "
             "to_bbs_call, "
             "size, "
             "subject, "
             "msg, "
             "time, "
             "utctime, "
             "type) "
             ""
             "SELECT "
             "from_call, "
             "from_bbs, "
             "from_bbs_call, "
             "to_call, "
             "to_bbs, "
             "to_bbs_call, "
             "size, "
             "subject, "
             "msg, "
             "time, "
             "utctime, "
             "type "
             ""
             "FROM pms_out_msg "
             "WHERE MID=%s;")

        return self._commit_query_bin(q, (mid,))

    def bbs_del_old_pn_msg_by_call(self, call: str):
        query = ("SELECT MSGID "
                 "FROM pms_in_msg "
                 "WHERE NOT flag='DL' and NOT flag='H' and to_call=%s and typ='P' and new=0 ORDER BY MSGID;")
        res = self._send_query_bin(query, (call,))
        if not res:
            return []

        id_list = [str(x[0]) for x in res]
        id_str, id_data = self._in_list([x[0] for x in res])

        query = ("UPDATE pms_in_msg SET flag='DL' "
                 f"WHERE MSGID in {id_str};")
        self._commit_query_bin(query, id_data)
        return id_list

    def bbs_del_in_msg_by_BID(self, bid: str):
        query = ("UPDATE pms_in_msg SET flag='DL' "
                 "WHERE BID=%s;")
        self._commit_query_bin(query, (bid,))
        return True

    def bbs_del_in_msg_by_BID_list(self, bid_list: list):
        # id_str = "('" + "','".join(bid_list) + "')"
        id_str, id_str_data = self._in_list(bid_list)
        query = ("UPDATE pms_in_msg SET flag='DL' "
                 f"WHERE BID IN {id_str};")
        self._commit_query_bin(query, id_str_data)
        return True

    def bbs_del_out_msg_by_BID_list(self, bid_list: list):
        # id_str = "('" + "','".join(bid_list) + "')"
        id_str, id_str_data = self._in_list(bid_list)
        query = ("UPDATE pms_fwd_q SET flag='DL' "
                 f"WHERE BID IN {id_str};")
        self._commit_query_bin(query, id_str_data)
        query = ("UPDATE pms_out_msg SET flag='DL' "
                 f"WHERE BID IN {id_str};")
        self._commit_query_bin(query, id_str_data)
        return True

    def bbs_add_in_marks(self, bid: str, marks: list) -> bool:
        """ BBS (R37 passive forward): marks for an incoming mail by its BID in pms_in_mark (one row per mark,
            a mark set twice stays one row). Removed with the mail (bbs_trash_in_msg_by_MID). """
        marks = [str(m)[:30] for m in (marks or []) if m]
        if not bid or not marks:
            return False
        ret = self._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (str(bid),))
        if not ret:
            return False
        msg_id = ret[0][0]
        ts = datetime.now().strftime(SQL_TIME_FORMAT)
        query = f"{self._insert_ignore()} pms_in_mark (MSGID, BID, mark, ts) VALUES (%s, %s, %s, %s);"
        with self.transaction():
            for mark in marks:
                self._commit_query_bin(query, (msg_id, str(bid), mark, ts))
        return True

    def bbs_get_in_marks(self, bid: str) -> list:
        """ Marks of an incoming mail by its BID (pms_in_mark), [] if none or no DB. """
        if not bid:
            return []
        ret = self._send_query_bin("SELECT mark FROM pms_in_mark WHERE BID = %s ORDER BY mark;", (str(bid),))
        out = []
        for row in ret or []:
            mark = row[0]
            out.append(mark.decode('utf-8', 'replace') if isinstance(mark, (bytes, bytearray)) else str(mark))
        return out

    def bbs_trash_in_msg_by_MID(self, msg_ids: list):
        id_str, id_data = self._in_list(msg_ids)
        with self.transaction():
            self._commit_query_bin(f"DELETE FROM pms_in_mark WHERE MSGID IN {id_str};", id_data)
            self._commit_query_bin(f"DELETE FROM pms_in_msg WHERE MSGID IN {id_str};", id_data)
        return True

    def bbs_trash_out_msg_by_MID(self, msg_ids: list):
        id_str, id_data = self._in_list(msg_ids)
        query = ("DELETE FROM pms_out_msg "
                 f"WHERE MID IN {id_str};")
        self._commit_query_bin(query, id_data)
        return True

    def _bbs_trash_fwdQ(self):
        query = ("DELETE FROM pms_fwd_q "
                 f"WHERE flag='DL';")
        self._commit_query(query)
        return True

    def bbs_del_pn_in_msg_by_IDs(self, msg_ids: list, call: str):
        # id_str = convert_list(msg_ids)
        id_str, id_data = self._in_list(msg_ids)

        query = ("SELECT MSGID FROM pms_in_msg "
                 f"WHERE MSGID in {id_str} "
                 f"and typ='P' "
                 f"and NOT flag='DL' "
                 f"and NOT flag='H' "           # BBS hunt R65: K never deletes a held mail (past the hold log)
                 "and to_call=%s "
                 " ORDER BY MSGID;")
        ret = self._send_query_bin(query, id_data + (call,))
        query = ("UPDATE pms_in_msg SET flag='DL' "
                 f"WHERE MSGID in {id_str} "
                 f"and typ='P' "
                 f"and NOT flag='DL' "
                 f"and NOT flag='H' "           # BBS hunt R65: K never deletes a held mail (past the hold log)
                 "and to_call=%s "
                 ";")
        self._commit_query_bin(query, id_data + (call,))
        return ret

    def bbs_del_out_msg_by_BID(self, bid: str):
        query = ("UPDATE pms_fwd_q SET flag='DL' "
                 "WHERE BID=%s;")
        self._commit_query_bin(query, (bid,))
        query = ("UPDATE pms_out_msg SET flag='DL' "
                 "WHERE BID=%s;")
        self._commit_query_bin(query, (bid,))
        return True

    def bbs_del_sv_msg_by_MID(self, mid: str):
        query = ("UPDATE pms_out_msg SET flag='DL' "
                 "WHERE MID=%s;")
        self._commit_query_bin(query, (mid,))
        return True

    def bbs_del_fwdQ_by_FWDID(self, fdwid_list: list):
        temp, temp_data = self._in_list(fdwid_list)
        query = ("UPDATE pms_fwd_q SET flag='DL' "
                 f"WHERE FWDID IN {temp};")
        self._commit_query_bin(query, temp_data)
        return True

    def pms_set_bid(self, bid: int):
        ret = self._call_backend(lambda db: db.set_bid(bid), commit=True)
        return ret is not None

    def pms_get_bid(self):
        bid = self._call_backend(lambda db: db.get_bid())
        if bid:
            bid = bid[0]
            if type(bid) is tuple:
                if bid[0]:
                    return bid[0]
        return 1

    ############################################
    # BBS/PMS Forward Path Ana
    def bbs_get_fwdPaths(self):
        """ All learned ways: (path, destBBS, fromBBS, hops, destR1..destR6, lastUpdate); the 11 columns named, so
            lastPN (PRIO 185 G) does not change the shape the readers take by position. """
        q = ("SELECT `path`, destBBS, fromBBS, hops, destR1, destR2, destR3, destR4, destR5, destR6, lastUpdate "
             "FROM fwdPaths;")
        return self._send_query(q)

    def _fwd_columns(self) -> set:
        if self.MYSQL:
            ret = self._run("SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() "
                            "AND table_name = %s;", ('fwdPaths',))
            return {str(r[0]) for r in ret or ()}
        return {str(r[1]) for r in self._run("PRAGMA table_info(fwdPaths);") or ()}

    def fwd_paths_migrate_columns(self) -> list:
        """ PRIO 185 G (BBS>DB-37): adds lastPN (varchar(30) NULL, at the end; old rows NULL = no PN seen) to an
            older fwdPaths after the migration backup. Returns the columns added; a second call adds nothing.
            Called by check_tables_exists('bbs'). """
        self.__dict__.pop('_fwd_pn_have', None)
        have = self._fwd_columns()
        if not have or 'lastPN' in have:
            return []                       # DB off, or created / migrated with the column
        if not self._before_migration('fwdPaths.lastPN'):
            return []                       # no backup: nothing changed, tried again at the next start
        self._run("ALTER TABLE fwdPaths ADD COLUMN lastPN varchar(30) NULL;", commit=True)
        self.__dict__.pop('_fwd_pn_have', None)
        return ['fwdPaths.lastPN']

    def _fwd_pn(self) -> bool:
        """ fwdPaths has lastPN (cached). False only for an older table whose migration was skipped (no backup). """
        if '_fwd_pn_have' not in self.__dict__:
            cols = self._fwd_columns()
            self.__dict__['_fwd_pn_have'] = not cols or 'lastPN' in cols
        return self.__dict__['_fwd_pn_have']

    def _fwd_ways(self, destBBS, order: str, pn_since):
        """ The ways to destBBS; pn_since (datetime or 'YYYY-MM-DD HH:MM:SS'): only ways a PN came over since then
            (PRIO 185 G); without lastPN (migration skipped) none, so the BBS falls back to all ways. """
        args = [str(destBBS or '').upper()]
        cond = ''
        if pn_since is not None:
            if not self._fwd_pn():
                return []
            if isinstance(pn_since, datetime):
                pn_since = pn_since.strftime(SQL_TIME_FORMAT)
            cond = "AND lastPN IS NOT NULL AND lastPN >= %s "
            args.append(str(pn_since)[:19])
        q = ("SELECT fromBBS, hops, path "
             "FROM fwdPaths "
             f"WHERE UPPER(destBBS)=%s {cond}"
             f"ORDER BY {order};")
        return _fwd_rows_merged(self._send_query_bin(q, tuple(args)))

    def bbs_get_fwdPaths_lowHop(self, destBBS: str, pn_since=None):
        """ Ways to destBBS, fewest hops first; pn_since: only PN ways (see _fwd_ways). """
        return self._fwd_ways(destBBS, "hops", pn_since)

    def bbs_get_fwdPaths_mostCurrent(self, destBBS: str, pn_since=None):
        """ Ways to destBBS, newest first; with pn_since only PN ways, the newest PN first (lastPN DESC). """
        return self._fwd_ways(destBBS, "lastUpdate DESC" if pn_since is None else "lastPN DESC, lastUpdate DESC",
                              pn_since)

    def bbs_fwd_paths_delete_older(self, before, should_stop=None, batch=FWD_PATHS_DELETE_BATCH):
        """ P164 S6 / M8 (CORE>BBS-26): retention of the learned forward ways for the night job. Deletes fwdPaths
            rows with lastUpdate < before (datetime or 'YYYY-MM-DD HH:MM:SS'; text compare in SQL_TIME_FORMAT) and
            fwdNodes rows not updated since before, in portions of `batch` rows, one short lock each, should_stop()
            between them. Returns the rows deleted (both tables), None if the DB is off or before is None. """
        if before is None or not self.db:
            return None
        if isinstance(before, datetime):
            before = before.strftime(SQL_TIME_FORMAT)
        before, batch, total = str(before)[:19], max(1, int(batch)), 0
        for table, key in (('fwdPaths', 'path'), ('fwdNodes', 'node')):
            while not (should_stop and should_stop()):
                with self.transaction():
                    rows = self._send_query_bin(f"SELECT `{key}` FROM `{table}` WHERE `lastUpdate` < %s LIMIT %s;",
                                                (before, batch))
                    if rows is None:
                        return None if not total else total
                    if rows:
                        marks, data = self._in_list(row[0] for row in rows)
                        self._commit_query_bin(f"DELETE FROM `{table}` WHERE `{key}` IN {marks};", data)
                        total += len(rows)
                if len(rows or ()) < batch:
                    break
                self._pace(should_stop)         # the WAL is copied back before the next portion (R44)
        return total

    def _fwd_paths_insert(self, path: list, typ: str = ''):
        """ one learned way (KOORDINATION>BBS-202, JAGD_R_ZEILEN_R79).
            :param path: [(address, ts|None), ...] newest R: line first (bbs_fnc.parse_fwd_paths); a plain address
            string counts too. fromBBS = the newest hop (our partner), destBBS = the lowest (origin). Calls in upper
            case (R8), a box stamped twice in a row once (R7), at most FWD_HOPS hops; lastUpdate = the time of the
            newest R: line, never later than now, and never moves back (R6); every value fits its MySQL column (R9).
            typ 'P' (PRIO 185 G): lastPN = that time too, never moving back; a bulletin leaves lastPN as it is.
        """
        hops = _fwd_hops(path)
        if not hops:
            return False
        path_k = '>'.join(h[0] for h in hops)[:FWD_PATH_MAX]
        regions = _fwd_regions(hops[-1][1])
        time_stamp = _fwd_time(hops[0][2])
        pn = str(typ or '').upper() == 'P' and self._fwd_pn()
        big = 'GREATEST' if self.MYSQL else 'MAX'
        sets = [f"`lastUpdate` = {big}(`lastUpdate`, %s)"]
        if pn:
            sets.append(f"`lastPN` = {big}(COALESCE(`lastPN`, %s), %s)")
        if self.MYSQL:
            update = "ON DUPLICATE KEY UPDATE " + ", ".join(sets) + ";"
        else:
            update = "ON CONFLICT(path) DO UPDATE SET " + ", ".join(sets) + ";"
        cols = ("`path`, `destBBS`, `fromBBS`, `hops`, `destR1`, `destR2`, `destR3`, `destR4`, `destR5`, `destR6`, "
                "`lastUpdate`" + (", `lastPN`" if pn else ""))
        query = (f"INSERT INTO `fwdPaths` ({cols}) "
                 f"VALUES ({', '.join(['%s'] * (12 if pn else 11))}) " + update)
        query_data = (path_k, hops[-1][0], hops[0][0], len(hops), *regions, time_stamp) + \
                     ((time_stamp, time_stamp, time_stamp, time_stamp) if pn else (time_stamp,))
        res = self._commit_query_bin(query, query_data)
        if res is None:
            log_throttled(BBS_LOG, logging.WARNING, 'fwd_path_insert', f'BBS: forward way {path_k[:60]} not stored')
            return False
        return True

    def _fwd_path_node_insert(self, path: list):
        """ the boxes of a learned way (fwdNodes) and their H address for the user DB (only a whole address) """
        hops = _fwd_hops(path)
        if not hops:
            return False
        ok = True
        for call, address, ts in hops:
            whole = len(address) <= FWD_ADDR_MAX
            time_stamp = _fwd_time(ts)
            if self.MYSQL:
                update = " ON DUPLICATE KEY UPDATE `lastUpdate` = GREATEST(`lastUpdate`, %s);"
            else:
                update = " ON CONFLICT(node) DO UPDATE SET `lastUpdate` = MAX(`lastUpdate`, %s);"
            query = ("INSERT INTO `fwdNodes` "
                     "(`node`, `Address`, `destR1`, `destR2`, `destR3`, `destR4`, `destR5`, `destR6`, `locator`, "
                     "`lastUpdate`) "
                     f"VALUES ({', '.join(['%s'] * 10)})" + update)
            query_data = (call, address if whole else call, *(_fwd_regions(address) if whole else [''] * 6), '',
                          time_stamp, time_stamp)
            if self._commit_query_bin(query, query_data) is None:
                ok = False
                log_throttled(BBS_LOG, logging.WARNING, 'fwd_node_insert', f'BBS: forward node {call} not stored')
                continue
            if whole and '.' in address:
                self._insert_BBS_in_UserDB(address)
        return ok

    def fwd_node_get(self):
        q = f"SELECT * FROM `fwdNodes`;"
        return self._send_query(q)

    ############################################
    # USER-DB
    def _insert_BBS_in_UserDB(self, address=''):
        if self._port_handler:
            userDB = self._port_handler.get_userDB()
            # userDB.set_typ(call, 'BBS')
            userDB.set_PRmail_BBS_address(address)

    ############################################
    # APRS - WX
    def aprsWX_insert_data(self, data_struc: dict):
        """
        {'raw': 'CH79FL-13>APRS,TCPIP*,qAC,EIFEL-CB:@080807z4734.49N/00834.84E_258/000g000t034h99b10465P015L000www.wasnlos.ch - Wetterstation Flaach',
        'from': 'CH79FL-13',
        'to': 'APRS',
        'path': ['TCPIP*', 'qAC', 'EIFEL-CB'],
        'via': 'EIFEL-CB',
        'messagecapable': True,
        'raw_timestamp': '080807z',
        'timestamp': 1702022820,
        'format': 'uncompressed',
        'posambiguity': 0,
        'symbol': '_',
        'symbol_table': '/',
        'latitude': 47.57483333333333,
        'longitude': 8.580666666666668,
        'course': 258,
        'comment': 'www.waSnlos.ch - Wetterstation Flaach',

        'weather': {
            'wind_gust': 0.0,
            'temperature': 1.1111111111111112,
            'humidity': 99,
            'pressure': 1046.5,
            'rain_since_midnight': 3.81,
            'luminosity': 0
        },
        'port_id': APRS_INET_PORT_ID,
        'rx_time': datetime.datetime(2023, 12, 8, 8, 7, 1, 574225),
        'locator': 'JN47gn98',
        'distance': 614.6}

        """
        if not data_struc:
            return None
        if data_struc.get('distance', False):
            data_struc['distance'] = round(float(data_struc['distance']), 1)
        if data_struc.get('weather', {}).get('pressure', False):
            data_struc['weather']['pressure'] = round(float(data_struc['weather']['pressure']), 1)
        if data_struc.get('weather', {}).get('humidity', False):
            data_struc['weather']['humidity'] = int(data_struc['weather']['humidity'])
        if data_struc.get('weather', {}).get('rain_1h', False):
            data_struc['weather']['rain_1h'] = round(float(data_struc['weather']['rain_1h']), 2)
        if data_struc.get('weather', {}).get('rain_24h', False):
            data_struc['weather']['rain_24h'] = round(float(data_struc['weather']['rain_24h']), 2)
        if data_struc.get('weather', {}).get('rain_since_midnight', False):
            data_struc['weather']['rain_since_midnight'] = round(float(data_struc['weather']['rain_since_midnight']), 2)
        if data_struc.get('weather', {}).get('temperature', False):
            data_struc['weather']['temperature'] = round(float(data_struc['weather']['temperature']), 1)
        if data_struc.get('weather', {}).get('wind_direction', False):
            data_struc['weather']['wind_direction'] = round(float(data_struc['weather']['wind_direction']), 1)
        if data_struc.get('weather', {}).get('wind_gust', False):
            data_struc['weather']['wind_gust'] = round(float(data_struc['weather']['wind_gust']), 1)
        if data_struc.get('weather', {}).get('wind_speed', False):
            data_struc['weather']['wind_speed'] = round(float(data_struc['weather']['wind_speed']), 1)
        if data_struc.get('weather', {}).get('luminosity', False):
            data_struc['weather']['luminosity'] = round(float(data_struc['weather']['luminosity']), 1)

        now = datetime.now().strftime(SQL_TIME_FORMAT)
        query = ("INSERT INTO `APRSwx` "
                 "(`from_call`, "
                 "`to_call`, "
                 "`via`, "
                 "`path`, "
                 "`port_id`, "
                 "`symbol`, "
                 "`symbol_table`, "
                 "`locator`, "
                 "`distance`, "
                 "`latitude`, "
                 "`longitude`, "
                 "`pressure`, "
                 "`humidity`, "
                 "`rain_1h`, "
                 "`rain_24h`, "
                 "`rain_since_midnight`, "
                 "`temperature`, "
                 "`wind_direction`, "
                 "`wind_gust`, "
                 "`wind_speed`, "
                 "`luminosity`, "
                 "`raw_timestamp`, "
                 "`rx_time`, "
                 "`comment`) "
                 f"VALUES ({', '.join(['%s'] * 24)});")
        query_data = (
            str(data_struc.get('from', ''))[:9],
            str(data_struc.get('to', ''))[:9],
            str(data_struc.get('via', ''))[:9],
            str(data_struc.get('path', ''))[:100],
            str(data_struc.get('port_id', ''))[:6],
            str(data_struc.get('symbol', ''))[:1],
            str(data_struc.get('symbol_table', ''))[:1],
            str(data_struc.get('locator', ''))[:8],
            data_struc.get('distance', ''),
            str(data_struc.get('latitude', ''))[:9],
            str(data_struc.get('longitude', ''))[:9],
            data_struc.get('weather', {}).get('pressure', ''),
            data_struc.get('weather', {}).get('humidity', ''),
            data_struc.get('weather', {}).get('rain_1h', ''),
            data_struc.get('weather', {}).get('rain_24h', ''),
            data_struc.get('weather', {}).get('rain_since_midnight', ''),
            data_struc.get('weather', {}).get('temperature', ''),
            data_struc.get('weather', {}).get('wind_direction', ''),
            data_struc.get('weather', {}).get('wind_gust', ''),
            data_struc.get('weather', {}).get('wind_speed', ''),
            data_struc.get('luminosity', {}).get('luminosity', ''),
            str(data_struc.get('raw_timestamp', ''))[:10],
            str(now)[:19],
            str(data_struc.get('comment', ''))[:200],
        )
        if _stat_batch_holding():
            # PRIO 164 S3b: kept until the StatBatch's block (aprsWX_flush_pending); rx_time is taken now
            self._wx_queue().append((query, query_data))
            return True
        return self._commit_query_bin(query, query_data)

    def _wx_queue(self):
        pend = self._wx_pending
        if pend is None:
            with _WX_QUEUE_LOCK:
                if self._wx_pending is None:
                    self._wx_pending = collections.deque(maxlen=WX_PENDING_MAX)
                pend = self._wx_pending
        return pend

    def aprsWX_flush_pending(self) -> int:
        """ PRIO 164 S3b: the WX rows kept while the StatBatch holds, in one transaction (inside the batch's own
        block it joins it); every WX read and delete calls it first, so a reader (WX window, CLI, statistics) sees
        them at once. Rows written; nothing to do: 0 without touching the database """
        pend = self._wx_pending
        if not pend:
            return 0
        written = 0
        with self.transaction():
            while True:
                try:
                    query, data = pend.popleft()
                except IndexError:
                    break
                try:
                    self._commit_query_bin(query, data)
                    written += 1
                except Exception as ex:     # noqa: BLE001 - one bad row (logged by the layer) never stops the rest
                    log_throttled(logger, logging.ERROR, 'aprs_wx_pending', f'APRS-WX: row not written: {ex!r}')
        return written

    def aprsWX_get_data_f_wxTree(self, last_rx_days=0):
        self.aprsWX_flush_pending()           # PRIO 164 S3b: kept rows first
        ids = self._aprsWX_get_ids_fm_last_ent(last_rx_days)
        if not ids:
            return []
        id_str, id_data = self._in_list(ids)
        query = ("SELECT "
                 "`rx_time`, "
                 "`from_call`, "
                 "`port_id`, "
                 "`locator`, "
                 "`distance`, "
                 "`pressure`, "
                 "`humidity`, "
                 "`rain_1h`, "
                 "`rain_24h`, "
                 "`rain_since_midnight`, "
                 "`temperature`, "
                 "`wind_direction`, "
                 "`wind_gust`, "
                 "`wind_speed`, "
                 "`luminosity`, "
                 "`comment` "
                 "FROM APRSwx "
                 f"WHERE `ID` in {id_str};")
        res = self._send_query_bin(query, id_data)
        if not res:
            return []
        return res

    def aprsWX_get_data_f_call(self, call: str):
        """ WX Plot"""
        self.aprsWX_flush_pending()           # PRIO 164 S3b: kept rows first
        if not call:
            return []
        query = ("SELECT "
                 "pressure, "
                 "humidity, "
                 "rain_1h, "
                 "rain_24h, "
                 "rain_since_midnight, "
                 "temperature, "
                 "wind_direction, "
                 "wind_gust, "
                 "wind_speed, "
                 "luminosity, "
                 "from_call, "
                 "comment, "
                 "locator, "
                 "latitude, "
                 "longitude, "
                 "rx_time, "
                 "distance, "
                 "port_id "
                 "FROM APRSwx WHERE `from_call`=%s ORDER BY rx_time, ID;")
        ret = self._send_query_bin(query, (call,))
        if not ret:
            return []
        return ret

    def aprsWX_get_data_f_CLItree(self, last_rx_days=3):
        self.aprsWX_flush_pending()           # PRIO 164 S3b: kept rows first
        ids = self._aprsWX_get_ids_fm_last_ent(last_rx_days)
        if not ids:
            return []
        id_str, id_data = self._in_list(ids)
        query = ("SELECT "
                 "`rx_time`, "
                 "`from_call`, "
                 "`port_id`, "
                 "`locator`, "
                 "CAST(`distance` as FLOAT), "
                 "`pressure`, "
                 "`humidity`, "
                 "`rain_24h`, "
                 "`temperature`, "
                 "`luminosity`, "
                 "`comment` "
                 "FROM APRSwx "
                 f"WHERE `ID` in {id_str} "
                 f"ORDER BY CAST(distance as FLOAT) ASC;")
        res = self._send_query_bin(query, id_data)
        if not res:
            return []
        return res

    def _aprsWX_get_ids_fm_last_ent(self, last_rx_days=0):
        """
        Gather last Entry from Each Station in DB
        :last_rx_days: int # Filter for old entry's

        :return: [()]
        """

        # query = "SELECT `ID`,MAX(rx_time) FROM APRSwx GROUP BY `from_call`;"
        query = "SELECT MAX(`ID`),MAX(rx_time) FROM APRSwx GROUP BY `from_call`;"
        ent_list = self._send_query(query)
        if not ent_list:
            return []
        if not last_rx_days:
            return [str(el[0]) for el in ent_list]
        ids = []
        now = datetime.now()
        for el in ent_list:
            dt_ts: datetime.now = convert_str_to_datetime(el[1])
            t_delta = now - dt_ts
            if t_delta.days < last_rx_days:
                ids.append(str(el[0]))
        return ids

    def aprsWX_delete_data(self):
        self.aprsWX_flush_pending()           # PRIO 164 S3b: kept rows first
        if self.MYSQL:
            self._commit_query("TRUNCATE TABLE APRSwx;")
        else:
            self._commit_query("DELETE FROM APRSwx;")

    ############################################
    # Port Statistic
    def PortStat_insert_data(self, data_struc: dict):
        if not data_struc:
            return None
        if not data_struc.get('time', ''):
            return None

        _query = ("INSERT INTO `PortStatistic` "
                  "(`time`, "
                  "`port_id`, "
                  "`N_pack`, "
                  "`I`, "
                  "`SABM`, "
                  "`DM`, "
                  "`DISC`, "
                  "`REJ`, "
                  "`SREJ`, "
                  "`RR`, "
                  "`RNR`, "
                  "`UI`, "
                  "`UA`, "
                  "`FRMR`, "

                  "`n_I`, "
                  "`n_SABM`, "
                  "`n_DM`, "
                  "`n_DISC`, "
                  "`n_REJ`, "
                  "`n_SREJ`, "
                  "`n_RR`, "
                  "`n_RNR`, "
                  "`n_UI`, "
                  "`n_UA`, "
                  "`n_FRMR`, "

                  "`DATA_W_HEADER`, "
                  "`DATA`) "
                  f"VALUES ({', '.join(['%s'] * 27)});")
        query_data = (
            data_struc.get('time', ''),
            data_struc.get('port_id', 0),
            data_struc.get('N_pack', 0),
            data_struc.get('I', 0),
            data_struc.get('SABM', 0),
            data_struc.get('DM', 0),
            data_struc.get('DISC', 0),
            data_struc.get('REJ', 0),
            data_struc.get('SREJ', 0),
            data_struc.get('RR', 0),
            data_struc.get('RNR', 0),
            data_struc.get('UI', 0),
            data_struc.get('UA', 0),
            data_struc.get('FRMR', 0),

            data_struc.get('n_I', 0),
            data_struc.get('n_SABM', 0),
            data_struc.get('n_DM', 0),
            data_struc.get('n_DISC', 0),
            data_struc.get('n_REJ', 0),
            data_struc.get('n_SREJ', 0),
            data_struc.get('n_RR', 0),
            data_struc.get('n_RNR', 0),
            data_struc.get('n_UI', 0),
            data_struc.get('n_UA', 0),
            data_struc.get('n_FRMR', 0),

            data_struc.get('DATA_W_HEADER', 0),
            data_struc.get('DATA', 0),
        )
        if not any(data_struc.get(c) for c in STAT_TX_COLS):
            return self._commit_query_bin(_query, query_data)
        with self.transaction():            # S2c: TX of the minute in PortStatTx (PortStatistic keeps its columns)
            ret = self._commit_query_bin(_query, query_data)
            self.stat_tx_add(data_struc['time'], data_struc.get('port_id', 0), data_struc.get('tx_bytes', 0),
                             data_struc.get('tx_frames', 0))
        return ret

    def PortStat_get_data_f_port(self, port_id=None):
        if port_id is None:
            return []
        query = ("SELECT * "
                 "FROM PortStatistic "
                 "WHERE port_id=%s;")
        ret = self._read(query, (port_id,))
        if not ret:
            return []
        return ret

    def PortStat_get_data_f_port_range(self, port_id=None, since_dt=None, to_dt=None, limit=None):
        if port_id is None or since_dt is None:
            return []
        since_str = since_dt.strftime(SQL_TIME_FORMAT)
        query = ("SELECT * FROM PortStatistic "
                 "WHERE port_id = %s AND time >= %s")
        params = [port_id, since_str]
        if to_dt is not None:
            query += " AND time < %s"
            params.append(to_dt.strftime(SQL_TIME_FORMAT))
        query += " ORDER BY time ASC"
        if limit is not None:
            query += " LIMIT %s"
            params.append(limit)
        ret = self._read(query, tuple(params))
        if not ret:
            return []
        return ret

    def PortStat_delete_data(self):
        if self.MYSQL:
            self._commit_query("TRUNCATE TABLE PortStatistic;")
        else:
            self._commit_query("DELETE FROM PortStatistic;")

    ############################################
    # MH
    """
    def mh_get_entry(self, call: str):
        _query = ("SELECT * "
                  f"FROM `MH` WHERE `call`='{call}';")
        res = self.commit_query(_query)
        return res

    def mh_set_entry(self, mh_struc):

        call = mh_struc.get('own_call', '')
        if not call:
            return False

        _query = ("SELECT * "
                  f"FROM `MH` WHERE `call`='{call}';")
        res = self.commit_query(_query)
        if not res:
            return self._mh_insert_new_entry(mh_struc)

        # return self._mh_update_new_entry(mh_struc)
        return False

        # return self._mh_insert_new_entry(mh_struc)

    def _mh_insert_new_entry(self, mh_struc):
        _query = ("INSERT INTO `MH` "
                  "(`call`, "
                  "to_call, "
                  "route, "
                  "port_id, "
                  "`pack_len`, "
                  "`header_len`, "
                  "frame_typ, "
                  "frame_pid, "
                  "`rx_tx`, "
                  "axip_add, "
                  "locator, "
                  "distance,  "
                  "first_seen,"
                  "last_seen) "
                  f"VALUES ({', '.join(['%s'] * 14)});")
        _query_data = (
            str(mh_struc.get('own_call', '')),
            str(mh_struc.get('to_call', '')),
            str(list([str(x.call_str) for x in mh_struc.get('route', [])])),
            int(mh_struc.get('port_id', 0)),
            str(mh_struc.get('byte_n', 0)),
            str(mh_struc.get('h_byte_n', 0)),
            str(mh_struc.get('type', '')),
            str(mh_struc.get('pid', '')),
            str({True: 'rx', False: 'tx'}.get(mh_struc.get('RX', True), True)),
            str(mh_struc.get('axip_add', ('', 0))),
            str(mh_struc.get('locator', '')),
            int(mh_struc.get('distance', -1)),
            str(mh_struc.get('first_seen', '')),
            str(mh_struc.get('last_seen', '')),
        )

        return self.commit_query_bin(_query, _query_data)

    def _mh_update_new_entry(self, mh_struc):
        """
    """
        rx = mh_struc.get('RX', True)
        to_call = mh_struc.get('to_calls', [])
        route = mh_struc.get('route', [])
        routes_ids = mh_struc.get('routes_ids', [])
        port = mh_struc.get('port', '')
        port_id = mh_struc.get('port_id', 0)
        first_seen = mh_struc.get('first_seen', 0)
        last_seen = mh_struc.get('last_seen', 0)
        pac_n = mh_struc.get('pac_n', 0)
        byte_n = mh_struc.get('byte_n', 0)
        h_byte_n = mh_struc.get('h_byte_n', 0)
        pac_type = mh_struc.get('type', '')
        pid = mh_struc.get('pid', '')
        axip_add = mh_struc.get('axip_add', ('', 0))
        axip_fail = mh_struc.get('axip_fail', 0)
        locator = mh_struc.get('locator', '')
        distance = mh_struc.get('distance', -1)
        """
    """
        route = mh_struc.get('route', [])
        byte_n = mh_struc.get('byte_n', 0)
        h_byte_n = mh_struc.get('h_byte_n', 0)
        rej_n = mh_struc.get('rej_n', 0)
        pac_type = mh_struc.get('type', '')

        rx_pac_n = 0
        tx_pac_n = 0
        rx_rej_n = 0
        tx_rej_n = 0
        rx_U_n = 0
        rx_I_n = 0
        rx_S_n = 0
        tx_U_n = 0
        tx_I_n = 0
        tx_S_n = 0
        rx_byte_n = 0
        rx_h_byte_n = 0
        tx_byte_n = 0
        tx_h_byte_n = 0
        if mh_struc.get('RX', True):
            rx_pac_n = 1
            rx_rej_n = rej_n
            rx_byte_n = byte_n
            rx_h_byte_n = h_byte_n
            if pac_type == 'I':
                rx_I_n = 1
            elif pac_type == 'S':
                rx_S_n = 1
            elif pac_type == 'U':
                rx_U_n = 1
        else:
            tx_pac_n = 1
            tx_rej_n = rej_n
            tx_byte_n = byte_n
            tx_h_byte_n = h_byte_n
            if pac_type == 'I':
                tx_I_n = 1
            elif pac_type == 'S':
                tx_S_n = 1
            elif pac_type == 'U':
                tx_U_n = 1
        print(mh_struc.get('pid', ''))
        _query = ("UPDATE `MH` SET "
                  "`call`=%s, "       # TODO Add to Ent
                  "route=%s, "
                  "routes_ids=%s, "
                  "port=%s, "
                  "port_id=%s, "
                  "first_seen=%s, "
                  "last_seen=%s, "
                  "rx_rej_n=%s, "
                  "rx_U_n=%s, "
                  "rx_I_n=%s, "
                  "rx_S_n=%s, "
                  "rx_pac_n=%s, "
                  "rx_byte_n=%s, "
                  "rx_h_byte_n=%s, "
                  "tx_rej_n=%s, "
                  "tx_U_n=%s, "
                  "tx_I_n=%s, "
                  "tx_S_n=%s, "
                  "tx_pac_n=%s, "
                  "tx_byte_n=%s, "
                  "tx_h_byte_n=%s, "
                  "last_frame_typ=%s, "
                  "last_frame_pid=%s, "
                  "axip_add=%s, "
                  "axip_fail=%s, "
                  "locator=%s, "
                  "distance=%s "
                  f"WHERE own_call = '{mh_struc.get('own_call')};")
        _query_data = (
            str(mh_struc.get('to_calls', [])),  # Max 30 Calls in List
            str(route),
            str(mh_struc.get('routes_ids', [])),  # TODO
            str(mh_struc.get('port', '')),
            int(mh_struc.get('port_id', 0)),
            mh_struc.get('first_seen', ''),
            mh_struc.get('last_seen', ''),
            rx_rej_n,
            rx_U_n,
            rx_I_n,
            rx_S_n,
            rx_pac_n,
            rx_byte_n,
            rx_h_byte_n,
            tx_rej_n,
            tx_U_n,
            tx_I_n,
            tx_S_n,
            tx_pac_n,
            tx_byte_n,
            tx_h_byte_n,
            pac_type,
            str(mh_struc.get('pid', '')),
            str(mh_struc.get('axip_add', ('', 0))),
            int(mh_struc.get('axip_fail', 0)),
            str(mh_struc.get('locator', '')),
            int(mh_struc.get('distance', -1))
        )

        return self.commit_query_bin(_query, _query_data)
    """

# DB = SQL_Database()
