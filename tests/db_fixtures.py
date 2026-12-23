""" Test helpers for sql_db: SQL_Database on in-memory SQLite with the real PoPT schema, and a MySQL stand-in.

No files are opened, no port handler and no GUI are needed. All calls, BIDs and texts are invented.
"""
import sqlite3
import threading

from sql_db.db_main import SQL_Database
from sql_db.sql_str import SQLITE_APRS_TABLES, SQLITE_BBS_TABLES, SQLITE_CONN_HIST_TABLES, SQLITE_PORT_STATISTIK_TAB
from sql_db.sqlite import SQL_DB

OWN, OTHER = 'MD1ABC', 'MD2VIC'
OWN_BBS = 'MD1NOD'
DEST_BBS = 'MD3BBS'
STAT_TIME = '2026-12-19 05:00:00'


def _bare_database(backend, mysql=False) -> SQL_Database:
    """ SQL_Database without running __init__ (no config, no connection attempt). """
    db = SQL_Database.__new__(SQL_Database)
    db._logTag = "Database: "
    db._init_base()
    db.error = False
    db._port_handler = None
    db.MYSQL = mysql
    db._db_config = {}
    db.db = backend
    return db


def make_sqlite_backend(with_tables=True) -> SQL_DB:
    """ sql_db.sqlite.SQL_DB on ':memory:' (same object type PoPT uses, without the data path). """
    sql = SQL_DB.__new__(SQL_DB)
    sql.database_name = ':memory:'
    sql.conn = sqlite3.connect(':memory:', check_same_thread=False)
    if with_tables:
        for create in (list(SQLITE_BBS_TABLES.values()) + list(SQLITE_APRS_TABLES.values()) +
                       list(SQLITE_PORT_STATISTIK_TAB.values()) + list(SQLITE_CONN_HIST_TABLES.values())):
            sql.conn.execute(create)
        sql.conn.commit()
    return sql


def seed(conn):
    """ Small invented data set: 1 bulletin, 3 personal mails, 2 out mails with forward entries, 1 fwd path. """
    ins = ("INSERT INTO pms_in_msg (MSGID, BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, "
           "path, time, rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    conn.executemany(ins, [
        (1, 'B1', 'MD1XYZ', DEST_BBS, 'ALL', 'WW', 10, 'bulletin', b'h', b'm', '[]',
         '2026-12-18 10:00:00', '2026-12-18 10:00:01', 0, 'E', 'B'),
        (2, 'P1', 'MD1XYZ', DEST_BBS, OWN, OWN_BBS, 10, 'own mail', b'h', b'm', '[]',
         '2026-12-18 11:00:00', '2026-12-18 11:00:01', 1, 'E', 'P'),
        (3, 'P2', 'MD1XYZ', DEST_BBS, OTHER, OWN_BBS, 10, 'other mail', b'h', b'm', '[]',
         '2026-12-18 12:00:00', '2026-12-18 12:00:01', 1, 'E', 'P'),
        (4, 'P3', 'MD1XYZ', DEST_BBS, OTHER, OWN_BBS, 10, 'other old', b'h', b'm', '[]',
         '2026-12-18 13:00:00', '2026-12-18 13:00:01', 0, 'E', 'P'),
    ])
    out = ("INSERT INTO pms_out_msg (MID, BID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, to_bbs_call, "
           "size, subject, header, msg, time, utctime, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    conn.executemany(out, [
        (1, 'O1', OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, 5, 'o1', b'h1', b'm1',
         '2026-12-18 14:00:00', '2026-12-18 13:00:00', 'P', 'F'),
        (2, 'O2', OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, 5, 'o2', b'h2', b'm2',
         '2026-12-18 15:00:00', '2026-12-18 14:00:00', 'P', 'F'),
    ])
    fwd = ("INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, "
           "to_bbs_call, fwd_bbs_call, size, subject, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    conn.executemany(fwd, [
        ('O1-' + DEST_BBS, 'O1', 1, OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, DEST_BBS, 5, 'o1', 'P', 'F'),
        ('O2-' + DEST_BBS, 'O2', 2, OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, DEST_BBS, 5, 'o2', 'P', 'F'),
    ])
    conn.execute("INSERT INTO fwdPaths (path, destBBS, fromBBS, hops, lastUpdate) VALUES (?,?,?,?,?)",
                 (DEST_BBS + '>' + OWN_BBS, DEST_BBS, DEST_BBS, 1, '2026-12-19 05:00:00'))
    conn.commit()


def seed_states(conn):
    """ More rows in the remaining states: bulletin at own BBS, deleted bulletin, held mail, mail from own call,
    saved and deleted out mails, one fwd node, one port statistic minute. """
    ins = ("INSERT INTO pms_in_msg (MSGID, BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, "
           "path, time, rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    conn.executemany(ins, [
        (5, 'B2', 'MD1XYZ', DEST_BBS, 'ALL', OWN_BBS, 10, 'local bulletin', b'h', b'm', '[]',
         '2026-12-18 14:00:00', '2026-12-18 14:00:01', 1, 'E', 'B'),
        (6, 'B3', 'MD1XYZ', DEST_BBS, 'ALL', 'WW', 10, 'deleted bulletin', b'h', b'm', '[]',
         '2026-12-18 15:00:00', '2026-12-18 15:00:01', 0, 'DL', 'B'),
        (7, 'P4', 'MD1XYZ', DEST_BBS, OWN, OWN_BBS, 10, 'held mail', b'h', b'm', '[]',
         '2026-12-18 16:00:00', '2026-12-18 16:00:01', 1, 'H', 'P'),
        (8, 'P5', OWN, OWN_BBS, OTHER, OWN_BBS, 10, 'from own', b'h', b'm', '[]',
         '2026-12-18 17:00:00', '2026-12-18 17:00:01', 1, '$', 'P'),
    ])
    out = ("INSERT INTO pms_out_msg (MID, BID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, to_bbs_call, "
           "size, subject, header, msg, time, utctime, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    conn.executemany(out, [
        (3, '', OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, 5, 'saved', b'h3', b'm3',
         '2026-12-18 16:00:00', '2026-12-18 15:00:00', 'P', 'E'),
        (4, 'O4', OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, 5, 'deleted', b'h4', b'm4',
         '2026-12-18 17:00:00', '2026-12-18 16:00:00', 'P', 'DL'),
    ])
    conn.execute("INSERT INTO fwdNodes (node, Address, lastUpdate) VALUES (?,?,?)",
                 (DEST_BBS, DEST_BBS + '.#XX.DEU.EU', '2026-12-19 05:00:00'))
    conn.execute("INSERT INTO PortStatistic (time, port_id, N_pack, I, DATA) VALUES (?,?,?,?,?)",
                 (STAT_TIME, 1, 3, 2, 40))
    conn.commit()


def make_memory_db(with_data=True, all_states=False) -> SQL_Database:
    """ SQL_Database (SQLite path) on an in-memory DB with all PoPT tables; optional invented seed data. """
    backend = make_sqlite_backend()
    if with_data:
        seed(backend.conn)
    if all_states:
        seed_states(backend.conn)
    return _bare_database(backend, mysql=False)


class FakeMySQL:
    """ Stand-in for sql_db/my_sql.SQL_DB: records queries; checks the MySQL placeholder style when a case is given. """

    def __init__(self, case=None, result=None):
        self.case = case
        self.queries = []
        self.commits = 0
        self.result = [(0, 0)] if result is None else result

    def execute_query(self, query):
        self.queries.append((query, None))
        return self.result

    def execute_query_bin(self, query, data):
        if self.case is not None:
            self.case.assertNotIn('?', query)
            self.case.assertEqual(query.count('%s'), len(data), query)
        self.queries.append((query, tuple(data)))
        return self.result

    def execute_insert(self, query, data):
        self.execute_query_bin(query, data)
        return 1

    def commit_query(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks = getattr(self, 'rollbacks', 0) + 1

    def get_all_tables(self):
        return []

    def close(self):
        pass


def pace_spy(db):
    """ R44: wal_pace() between the portions of a delete, never under the DB lock; returns the list of calls """
    calls = []
    db.wal_pace = lambda should_stop=None: calls.append((should_stop, lock_is_free(db, 0.5))) or 0.0
    return calls


def lock_is_free(db, timeout=1.0) -> bool:
    """ True if another thread can take the DB lock (the RLock is reentrant, so this thread cannot tell). """
    got = []

    def probe():
        ok = db._lock.acquire(timeout=timeout)
        got.append(ok)
        if ok:
            db._lock.release()

    worker = threading.Thread(target=probe, daemon=True)
    worker.start()
    worker.join(timeout + 1)
    return got == [True]


def make_mysql_db(case=None, result=None):
    """ SQL_Database (MySQL path) on FakeMySQL. Returns (db, fake). """
    fake = FakeMySQL(case, result)
    return _bare_database(fake, mysql=True), fake
