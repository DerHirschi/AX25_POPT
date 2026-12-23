"""
Data plan S2-S4 on the tables of today (PRIO package d, check on R42): a SQLite file with every table group PoPT
creates (bbs with held mails, aprs, port_stat, conn_hist, guestbook, bbs_bid, net_inventory, bbs_net,
peer_params) goes through
online backup while PoPT writes, check and offline restore; the content of every table survives. Invented data.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import hashlib
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime

from db_fixtures import _bare_database
from sql_db.db_maint import backup_online, check, restore_offline, storage_info
from sql_db.sqlite import SQL_DB
from test_db_bbs_hold import mail

GROUPS = ('bbs', 'aprs', 'port_stat', 'conn_hist', 'guestbook', 'bbs_bid', 'net_inventory', 'bbs_net', 'peer_params')
T0 = 1_798_000_000


def open_db(path):
    backend = SQL_DB.__new__(SQL_DB)
    backend.database_name = path
    backend.conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    backend.conn.execute("PRAGMA journal_mode=WAL;")
    db = _bare_database(backend, mysql=False)
    for group in GROUPS:
        db.check_tables_exists(group)
    return db


def dump(path) -> dict:
    """ {table: sha256 of all rows in a fixed order} """
    conn = sqlite3.connect(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                             "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {t: hashlib.sha256(repr(sorted(conn.execute(f"SELECT * FROM `{t}`").fetchall(), key=repr))
                                  .encode()).hexdigest() for t in tables}
    finally:
        conn.close()


def fill(db):
    """ invented rows in every table group (also used by test_db_export and the live MySQL tests) """
    for n in range(40):
        mail(db, f'A{n:05d}MD1BBS', flag='H' if n % 2 else '$')
    db.bbs_hold_apply(['A00001MD1BBS'], 'discard', 'MD1ABC', 'GUI')
    db.bbs_bid_add_foreign('B00001MD9XYZ')
    db.gb_add('MD2ABC', 'hello', datetime(2026, 12, 22, 10, 0))
    db.bbs_net_node_upsert('MD3BBS', address='MD3BBS.#TST.DEU.EU', src='R', now=T0)
    db.net_station_upsert([dict(callsign=f'MD{n % 9}N{n:02d}', first_seen=T0, last_seen=T0, seen_n_add=1)
                           for n in range(50)])
    db.net_seen_day_add([dict(day='2026-12-22', callsign=f'MD{n % 9}N{n:02d}', src='MH', port_id=1, n=1,
                              first_ts=T0, last_ts=T0) for n in range(50)])
    db._commit_query_bin("INSERT INTO PortStatistic (time, port_id, N_pack) VALUES (%s, %s, %s);",
                         ('2026-12-22 10:00:00', 0, 1))    # varchar(19) on MySQL
    db.peer_params_put([dict(callsign=f'MD{n}PEE-{n}', port_id=n, ver=1, first_seen=T0, last_seen=T0 + n, links=1,
                             t1_med=4.0, modulo=8, dama=0, sw='MD-Soft',
                             data='{"samples":{"t1":[[4.0,1.0,%d,0]]},"xid":{}}' % T0) for n in range(5)])


class TestMaintAllGroups(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_maint_all_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.bak = os.path.join(self.dir, 'backup')
        self.db = open_db(self.path)
        self.addCleanup(self.db.close_db)
        fill(self.db)

    def test_every_table_group_survives_backup_and_restore(self):
        tables = set(storage_info(self.path)['tables'])
        for t in ('pms_in_msg', 'pms_in_hold', 'pms_hold_log', 'bbs_bid', 'cli_guestbook', 'ConnHistory', 'APRSwx',
                  'PortStatistic', 'net_station', 'net_seen_day', 'net_node_profile', 'bbs_net_node', 'peer_params',
                  'popt_schema'):
            self.assertIn(t, tables)
        stop = threading.Event()

        def writer():                                   # PoPT goes on writing during the backup
            n = 0
            while not stop.is_set():
                self.db.net_seen_day_add([dict(day='2026-12-23', callsign='MD1W', src='MH', port_id=n, n=1,
                                               first_ts=T0, last_ts=T0)])
                n += 1

        t = threading.Thread(target=writer)
        t.start()
        try:
            res = backup_online(self.path, self.bak, step_pages=1, pause=0.001, verify_rows=True,
                                now=datetime(2026, 12, 22, 3, 30))
        finally:
            stop.set()
            t.join(30)
        self.assertTrue(res.ok, res)
        self.assertTrue(check(res.file, full=True).ok)
        saved = dump(res.file)
        self.assertEqual(set(saved), set(dump(self.path)))
        # damage after the backup, then restore with PoPT stopped
        self.db.bbs_hold_apply(['A00003MD1BBS'], 'release', 'MD1ABC', 'GUI')
        self.db._commit_query("DELETE FROM net_station;")
        self.db.close_db()
        back = restore_offline(self.path, res.file, self.bak, now=datetime(2026, 12, 22, 9, 0))
        self.assertTrue(back.ok, back)
        self.assertEqual(dump(self.path), saved)
        self.assertTrue(check(self.path, full=True).ok)
        db = open_db(self.path)                         # next start on the restored file
        self.addCleanup(db.close_db)
        self.assertEqual(db.bbs_hold_counts()[0], 19)    # 20 held, 1 discarded before the backup
        self.assertEqual(db.bbs_hold_log_list(1)[0][3], 'discard')
        self.assertEqual(len(db.net_station_get([f'MD{n % 9}N{n:02d}' for n in range(50)])), 50)


if __name__ == '__main__':
    unittest.main()
