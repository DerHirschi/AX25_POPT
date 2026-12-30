"""
Live acceptance of the MySQL path against a real MariaDB/MySQL (PRIO 14 S3, plan DEV-DB TESTPLAN_MYSQL_ABNAHME).

Skips itself unless all of this holds: the password file exists (POPT_TEST_MYSQL_PWFILE, default ~/.popt_mysql_test),
mysql.connector can be imported and a connection to the database popt_test works (host/port from
POPT_TEST_MYSQL_HOST/_PORT, default 127.0.0.1:3306, user popt_test). In the normal suite it is always skipped.

Each test empties popt_test before and after (DROP TABLE of every table in it, never DROP DATABASE). The password is
read from the file only and is never printed or logged. All data is invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta

from sql_db import sql_str
from sql_db.db_aprs_wx import wx_time
from sql_db.db_conn_hist import conn_hist_purge_old
from sql_db.db_export import MANIFEST, check_mysql, export_neutral, import_neutral, verify_export
from sql_db.db_main import SQL_Database
from sql_db.db_statistic import SCHEMA_TABLES, stat_tables
from db_fixtures import lock_is_free
from test_db_characterization import FWD_MSG, WX
from test_db_bbs_bid import BidCases
from test_db_bbs_hk import HkCases
from test_db_net_inventory import NetCases
from test_db_bbs_net import BbsNetCases
from test_db_guestbook import GuestbookCases
from test_db_guestbook_pin import PinCases
from test_db_fwdpaths_lastpn import LastPnCases
from test_db_conn_hist import RouteStatsCases, T0, entry
from test_db_bbs_fwd_move import FwdMoveCases
from test_db_bbs_reroute import RerouteCases
from test_db_bbs_hold import HoldCases
from test_db_bbs_search import SearchCases
from test_db_bbs_mark import MarkCases
from test_db_size import SizeCases, add_mails
from test_db_statistic import minute
from test_db_maint_all_groups import dump as sqlite_dump, fill, open_db as open_sqlite

HOST = os.environ.get('POPT_TEST_MYSQL_HOST', '127.0.0.1')
PORT = int(os.environ.get('POPT_TEST_MYSQL_PORT', '3306'))
USER = NAME = 'popt_test'
PWFILE = os.environ.get('POPT_TEST_MYSQL_PWFILE', os.path.expanduser('~/.popt_mysql_test'))
GROUPS = ('bbs', 'aprs', 'port_stat', 'conn_hist')
GROUP_TABLES = {'bbs': sql_str.SQL_BBS_TABLES, 'aprs': sql_str.APRS_TABLES, 'port_stat': sql_str.PORT_STATISTIK_TAB,
                'conn_hist': sql_str.CONN_HIST_TABLES}


def _password():
    try:
        with open(PWFILE, encoding='utf-8') as f:
            return f.read().strip() or None
    except OSError:
        return None


def _raw_connection():
    import mysql.connector
    return mysql.connector.connect(host=HOST, port=PORT, user=USER, password=_password(), database=NAME,
                                   autocommit=True, connection_timeout=5)


def _skip_reason():
    if not _password():
        return 'no MySQL test password file'
    try:
        import mysql.connector  # noqa: F401
    except ImportError:
        return 'mysql.connector not installed'
    try:
        _raw_connection().close()
    except Exception as e:
        return f'no connection to the MySQL test database ({type(e).__name__})'
    return ''


SKIP = _skip_reason()


def drop_all_tables():
    conn = _raw_connection()
    try:
        cur = conn.cursor()
        cur.execute("SET FOREIGN_KEY_CHECKS = 0;")
        cur.execute("SHOW TABLES;")
        for (table,) in cur.fetchall():
            cur.execute(f"DROP TABLE `{table}`;")
    finally:
        conn.close()


def db_cfg() -> dict:
    return {'backend': 'mysql', 'host': HOST, 'port': PORT, 'name': NAME, 'user': USER, 'password': _password()}


@unittest.skipIf(SKIP, SKIP)
class LiveCase(unittest.TestCase):
    groups = GROUPS

    def setUp(self):
        drop_all_tables()
        self.db = self.open_db()
        for group in self.groups:
            self.db.check_tables_exists(group)

    def tearDown(self):
        self.close(self.db)
        drop_all_tables()

    def open_db(self):
        db = SQL_Database(None, db_cfg=db_cfg())
        self.assertTrue(db.MYSQL)
        self.assertFalse(db.error)
        return db

    @staticmethod
    def close(db):
        with db._lock:
            if db.db:
                db.db.close()
                db.db = None

    def tables(self):
        return {r[0] for r in self.db._send_query("SHOW TABLES;")}

    def count(self, table):
        return self.db._send_query(f"SELECT COUNT(*) FROM {table};")[0][0]


class TestSchema(LiveCase):
    """ L1/L2: new database, second start, update from an older schema. """

    def test_all_tables_and_indexes(self):
        want = set(SCHEMA_TABLES) | set(stat_tables(True))
        for group in self.groups:
            want |= set(GROUP_TABLES[group])
        self.assertTrue(want <= self.tables(), sorted(want - self.tables()))
        for group in self.groups:
            for table, name, _sqlite, mysql_ddl in sql_str.GROUP_INDEXES.get(group, ()):
                if mysql_ddl:
                    self.assertTrue(self.db._index_exists(table, name), f"{table}.{name}")

    def test_second_start_changes_nothing(self):
        db = self.open_db()
        try:
            with self.assertLogs('PoPT', 'INFO') as logs:
                for group in self.groups:
                    db.check_tables_exists(group)
        finally:
            self.close(db)
        self.assertFalse([line for line in logs.output if 'missing' in line or 'ERROR' in line], logs.output)

    def test_update_adds_missing_tables_as_info(self):
        self.db._commit_query("DROP TABLE ConnHistory;")
        self.db._commit_query("DROP TABLE popt_schema;")
        db = self.open_db()
        try:
            with self.assertLogs('PoPT', 'INFO') as logs:
                db.check_tables_exists('conn_hist')
        finally:
            self.close(db)
        created = [r for r in logs.records if 'Table ' in r.getMessage() and 'missing' in r.getMessage()]
        self.assertEqual(len(created), 2)
        self.assertEqual({r.levelname for r in created}, {'INFO'})
        self.assertFalse([r for r in logs.records if r.levelno >= 30], logs.output)
        self.assertIn('ConnHistory', self.tables())


class TestSizeLive(SizeCases, LiveCase):
    """ bbs_db_size on a real server (information_schema). """
    groups = ('bbs',)

    def test_mysql_estimate(self):
        add_mails(self.db, 10)
        res = self.db.bbs_db_size(max_age=0)
        self.assertFalse(res['exact'])
        self.assertGreater(res['total'], 0)
        self.assertGreater(res['mail'], 0)


class TestFwdPathsLastPnLive(LastPnCases, LiveCase):
    """ PRIO 185 G fwdPaths.lastPN (GREATEST/COALESCE, pn_since) on a real server. """
    groups = ('bbs',)


class TestFwdMoveLive(FwdMoveCases, LiveCase):
    """ 58d stage 2 bbs_fwd_q_move on a real server. """
    groups = ('bbs',)


class TestHkLive(HkCases, LiveCase):
    """ A7 housekeeping (pms_in_hk, X, purge) on a real server. """
    groups = ('bbs', 'bbs_bid')


class TestRerouteLive(RerouteCases, LiveCase):
    """ R80 T3 pms_fwd_reroute on a real server. """
    groups = ('bbs',)


class TestHoldLive(HoldCases, LiveCase):
    """ R41 held mails on a real server. """
    groups = ('bbs',)


class TestSearchLive(SearchCases, LiveCase):
    """ PRIO 86 mail search on a real server (BLOB subjects, LIKE-free matching, SUBSTR on LONGBLOB). """
    groups = ('bbs',)


class TestMarkLive(MarkCases, LiveCase):
    """ PRIO 86 message center marks (pms_in_mark) on a real server. """
    groups = ('bbs',)


class TestRouteStatsLive(RouteStatsCases, LiveCase):
    """ E5 conn_hist_route_stats on a real server. """
    groups = ('conn_hist',)


class TestConnHistLive(LiveCase):
    """ L3-L5: connection history on a real server. """
    groups = ('conn_hist',)

    def test_round_trip_keeps_format(self):
        for ent in (entry(1), entry(2, disco=False)):
            self.assertIsInstance(self.db.conn_hist_insert(dict(ent)), int)
        got = sorted((dict(e) for _i, e in self.db.conn_hist_page(limit=5)), key=lambda e: e['time'])
        self.assertEqual(got, [entry(1), entry(2, disco=False)])

    def test_duplicates_are_skipped(self):
        self.assertTrue(self.db.conn_hist_insert(entry(1)))
        self.assertFalse(self.db.conn_hist_insert(entry(1)))           # INSERT IGNORE: 0, no error
        self.db.conn_hist_import([entry(n) for n in range(60)])
        self.db.conn_hist_import([entry(n) for n in range(60)])
        self.assertEqual(self.db.conn_hist_count(), 60)
        self.assertTrue(lock_is_free(self.db))

    def test_big_import_and_rollback(self):
        start = time.monotonic()
        self.db.conn_hist_import([entry(n, call=f'MD{n % 9}A{n % 26:02d}') for n in range(21000)])
        secs = time.monotonic() - start
        self.assertEqual(self.db.conn_hist_count(), 21000)
        self.assertLess(secs, 120)
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.conn_hist_insert(entry(30000))
                raise RuntimeError('abort')
        self.assertEqual(self.db.conn_hist_count(), 21000)

    def test_pages_filters_and_case(self):
        self.db.conn_hist_import([entry(1, call='MD1ABC'), entry(2, call='MD1ABC-7'), entry(3, call='MD2XYZ'),
                                  entry(4, call='MD1ABC', port_id=2)])
        self.assertEqual([e['from_call'] for _i, e in self.db.conn_hist_page(call='md1abc', port_id=1)], ['MD1ABC'])
        self.assertEqual(sorted(e['from_call'] for _i, e in self.db.conn_hist_page(call_base='Md1Abc')),
                         ['MD1ABC', 'MD1ABC', 'MD1ABC-7'])
        page = self.db.conn_hist_page(limit=2)
        self.assertEqual([e['time'] for _i, e in page], [entry(4)['time'], entry(3)['time']])
        older = self.db.conn_hist_page(before_id=page[-1][0], limit=5)
        self.assertEqual([e['time'] for _i, e in older], [entry(2)['time'], entry(1)['time']])

    def test_retention_in_windows(self):
        self.db.conn_hist_import([dict(entry(n), time=T0 - timedelta(days=n)) for n in range(30)])
        self.assertEqual(self.db.conn_hist_delete_older(T0 - timedelta(days=9, hours=12), batch=7), 20)
        self.assertEqual(self.db.conn_hist_count(), 10)
        self.assertEqual(conn_hist_purge_old(self.db, keep_days=5, now=T0 + timedelta(hours=1)), 5)
        self.assertTrue(lock_is_free(self.db))

    def test_too_long_texts_strict_and_loose(self):
        long_call, long_via = 'MD1' + 'X' * 30, ['MD2DIG-%d' % n for n in range(20)]
        self.assertTrue(self.db.conn_hist_insert(entry(1, call=long_call, via=long_via)))
        cur = self.db.db.conn.cursor()
        cur.execute("SET SESSION sql_mode = '';")
        self.assertTrue(self.db.conn_hist_insert(entry(2, call=long_call, via=long_via)))
        for _i, ent in self.db.conn_hist_page():
            self.assertLessEqual(len(ent['from_call']), 15)

    def test_writer_runs_during_delete(self):
        self.db.conn_hist_import([dict(entry(n), time=T0 - timedelta(days=400, seconds=n)) for n in range(3000)])
        errors = []

        def writer():
            try:
                for n in range(200):
                    self.db.conn_hist_insert(entry(n))
            except Exception as e:
                errors.append(e)
        thread = threading.Thread(target=writer)
        thread.start()
        deleted = self.db.conn_hist_delete_older(T0 - timedelta(days=365), batch=50)
        thread.join(60)
        self.assertEqual((deleted, errors), (3000, []))
        self.assertEqual(self.db.conn_hist_count(), 200)
        self.assertTrue(lock_is_free(self.db))


class TestConnectionLost(LiveCase):
    """ L6: the server drops the connection; the next calls reconnect and the lock is free. """
    groups = ('conn_hist',)

    def test_killed_connection_reconnects(self):
        self.db.conn_hist_insert(entry(1))
        cid = self.db._send_query("SELECT CONNECTION_ID();")[0][0]
        other = _raw_connection()
        try:
            other.cursor().execute("KILL %s;" % int(cid))
        finally:
            other.close()
        results = []
        for _n in range(3):
            results.append(self.db.conn_hist_count())
            if results[-1] == 1:
                break
        self.assertEqual(results[-1], 1, results)
        self.assertTrue(lock_is_free(self.db))


class TestOtherTablesLive(LiveCase):
    """ L7-L9: statistics upserts, schema marker, APRS-WX, BBS writes with umlauts. """

    def test_schema_marker(self):
        self.assertTrue(self.db.schema_marker_set('live', '1'))
        self.assertTrue(self.db.schema_marker_set('live', '2'))
        self.assertEqual(self.db.schema_marker_get('live'), '2')
        self.assertEqual(self.count('popt_schema'), 1)

    def test_stat_roll_up_upsert(self):
        minute(self.db, '2026-12-01 10:00:00')
        minute(self.db, '2026-12-01 10:59:00', n_pack=5, dwh=300)
        minute(self.db, '2026-12-01 11:00:00')
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        minute(self.db, '2026-12-01 10:30:00')                          # same hour again: upsert adds
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        first = self.db.stat_rows('hour', port_id=1)[0]
        self.assertEqual((first['time'], first['minutes'], first['N_pack']), ('2026-12-01 10:00:00', 3, 9))

    def test_aprs_wx(self):
        self.db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        self.db.db_commit()
        self.assertEqual(len(self.db.aprsWX_get_data_f_call('MD1WX')), 1)
        self.assertEqual({len(r) for r in self.db.aprsWX_get_data_f_wxTree()}, {16})
        self.assertEqual({len(r) for r in self.db.aprsWX_get_data_f_CLItree()}, {11})
        self.assertEqual(self.db.aprsWX_delete_older(wx_time(datetime.now() + timedelta(days=1))), 1)

    def test_bbs_fwd_mail_with_umlauts(self):
        msg = dict(FWD_MSG, subject='Grüße aus Köln', msg='Zeile 1 äöü\r\nZeile 2 ß'.encode('utf-8'),
                   header=b'R:261219/0500Z @:MD4BBS.#XX.DEU.EU\r\n',
                   fwd_path=[('MD4BBS.#XX.DEU.EU', ''), ('MD1NOD.#YY.DEU.EU', '')])
        self.assertTrue(self.db.bbs_insert_msg_fm_fwd(msg))
        self.assertEqual(self.count('fwdPaths'), 1)                       # MySQL branch of _fwd_paths_insert
        row = self.db._send_query_bin("SELECT subject, msg FROM pms_in_msg WHERE BID = %s;", ('F1',))[0]
        self.assertEqual(row[0], 'Grüße aus Köln')
        self.assertEqual(bytes(row[1]).decode('utf-8'), 'Zeile 1 äöü\nZeile 2 ß')

    def test_port_stat_insert(self):
        self.db.PortStat_insert_data({'time': '2026-12-19 05:01:00', 'port_id': 2, 'N_pack': 7, 'DATA': 99})
        self.assertEqual(self.count('PortStatistic'), 1)



class TestGuestbookLive(GuestbookCases, PinCases, LiveCase):
    """ CLI>DB-1: guestbook on a real server (table created at the first use). """
    groups = ()

    def test_table_and_indexes(self):
        self.db.gb_total()
        self.assertIn('cli_guestbook', self.tables())
        for name in ('idx_gb_ts', 'idx_gb_call'):
            self.assertTrue(self.db._index_exists('cli_guestbook', name), name)



class TestBidLive(BidCases, LiveCase):
    """ PRIO 58a: BID table and counter on a real server (created at the first use; pms tables for the backfill). """
    groups = ('bbs',)


class TestNetInventoryLive(NetCases, LiveCase):
    """ PRIO 63 A1: network inventory tables on a real server (created at the first use). """
    groups = ()



class TestBbsNetLive(BbsNetCases, LiveCase):
    """ PRIO 58c: BBS network data on a real server (created at the first use; pms tables for the paths). """
    groups = ('bbs',)


class TestExportLive(LiveCase):
    """ data plan S7: neutral export while PoPT writes, way back into an empty database, move SQLite <-> MySQL. """
    groups = ('bbs', 'aprs', 'port_stat', 'conn_hist', 'guestbook', 'bbs_bid', 'net_inventory', 'bbs_net', 'peer_params')

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix='popt_export_live_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.out = os.path.join(self.dir, 'export')

    @staticmethod
    def raw():
        import mysql.connector
        return mysql.connector.connect(host=HOST, port=PORT, user=USER, password=_password(), database=NAME,
                                       connection_timeout=5)

    def export(self, **kw):
        conn = self.raw()
        try:
            return export_neutral(conn, True, self.out, now=datetime(2026, 12, 22, 3, 30), **kw)
        finally:
            conn.close()

    def import_(self, src, mode='create'):
        conn = self.raw()
        try:
            return import_neutral(conn, True, src, mode, chunk=7)
        finally:
            conn.close()

    def test_round_trip_while_popt_writes(self):
        fill(self.db)
        self.db._commit_query("ALTER TABLE pms_out_msg AUTO_INCREMENT=5000;")     # the BID counter
        stop, written = threading.Event(), [0]

        def writer():
            conn = _raw_connection()
            try:
                cur = conn.cursor()
                while not stop.is_set():
                    cur.execute("INSERT INTO net_seen_day (day, callsign, src, port_id, n, first_ts, last_ts) "
                                "VALUES ('2026-12-23', 'MD1W', 'MH', %s, 1, 1, 1);", (written[0],))
                    written[0] += 1
            finally:
                conn.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            res = self.export(chunk=5, pause=0.002)
        finally:
            stop.set()
            t.join(30)
        self.assertTrue(res.ok, res)
        self.assertGreater(written[0], 0)
        with open(os.path.join(res.file, MANIFEST)) as f:
            manifest = json.load(f)
        self.assertEqual(manifest['tables']['pms_out_msg']['auto_increment'], 5000)
        self.assertLess(manifest['tables']['net_seen_day']['rows'], 50 + written[0])
        self.close(self.db)
        drop_all_tables()
        back = self.import_(res.file)
        self.assertTrue(back.ok, back)
        self.assertTrue(back.details['checksum'])
        self.db = self.open_db()
        create = self.db._send_query("SHOW CREATE TABLE pms_out_msg;")[0][1]
        self.assertIn('AUTO_INCREMENT=5000', create)
        self.assertEqual(self.db.bbs_hold_counts()[0], 19)
        self.assertEqual(self.import_(res.file).reason, 'not_empty')

    def test_move_sqlite_to_mysql_and_back(self):
        path = os.path.join(self.dir, 'popt_db')
        src = open_sqlite(path)
        fill(src)
        src.close_db()
        conn = sqlite3.connect(path)
        try:
            res = export_neutral(conn, False, os.path.join(self.dir, 'from_sqlite'))
        finally:
            conn.close()
        self.assertTrue(res.ok, res)
        to_mysql = self.import_(res.file, 'existing')
        self.assertTrue(to_mysql.ok, to_mysql)
        self.assertFalse(to_mysql.details['checksum'])
        self.assertEqual(self.db.bbs_hold_counts()[0], 19)
        self.assertEqual(len(self.db.net_station_get([f'MD{n % 9}N{n:02d}' for n in range(50)])), 50)
        res2 = self.export()
        self.assertTrue(res2.ok, res2)
        back_path = os.path.join(self.dir, 'popt_back')
        open_sqlite(back_path).close_db()
        conn = sqlite3.connect(back_path)
        try:
            back = import_neutral(conn, False, res2.file, 'existing')
        finally:
            conn.close()
        self.assertTrue(back.ok, back)
        before, after = sqlite_dump(path), sqlite_dump(back_path)
        self.assertEqual({t for t in before if before[t] != after.get(t)}, set())

    def test_not_innodb_and_stop(self):
        self.db._commit_query("CREATE TABLE t_myisam (a INT) ENGINE=MyISAM;")
        res = self.export()
        self.assertEqual((res.ok, res.reason, res.details['tables']), (False, 'not_innodb', ['t_myisam']))
        self.db._commit_query("DROP TABLE t_myisam;")
        res = self.export(should_stop=lambda: True)
        self.assertEqual((res.ok, res.reason), (False, 'stopped'))
        self.assertEqual(os.listdir(self.out), [])

    def test_night_job_methods(self):
        fill(self.db)
        res = self.db.mysql_export(self.out, now=datetime(2026, 12, 22, 3, 30))
        self.assertTrue(res.ok, res)
        self.assertTrue(verify_export(res.file).ok)
        self.assertTrue(self.db.mysql_check().ok)

    def test_check_tables(self):
        fill(self.db)
        conn = self.raw()
        try:
            res = check_mysql(conn)
        finally:
            conn.close()
        self.assertTrue(res.ok, res)



class TestPeerParamsLive(LiveCase):
    """ R43 peer parameter table on MariaDB/MySQL: eviction uses DELETE ... ORDER BY ... LIMIT there. """

    def test_put_update_evict_purge(self):
        from test_db_peer_params import T0, DAY, row
        self.assertEqual(self.db.peer_params_put([row()]), 1)
        self.assertEqual(self.db.peer_params_get('MD2XYZ', 1), [row()])
        self.assertIn('peer_params', self.tables())
        self.db.peer_params_update('MD2XYZ', 1, lambda old: dict(old, links=old['links'] + 1))
        self.assertEqual(self.db.peer_params_get('MD2XYZ', 1)[0]['links'], 3)
        for n in range(4):
            self.db.peer_params_put(row(call=f'MD{n}AAA', last_seen=T0 - (400 if n == 0 else n) * DAY), max_rows=4)
        self.assertEqual(self.count('peer_params'), 4)
        self.assertEqual(self.db.peer_params_get('MD0AAA', 1), [])        # the longest not seen was evicted
        self.db.peer_params_put(row(call='MD9OLD', last_seen=T0 - 400 * DAY))
        self.assertEqual(self.db.peer_params_purge(now=T0), 1)
        self.assertEqual(self.db.peer_params_delete('MD2XYZ'), 1)


class TestStatTxLive(LiveCase):
    """ S2c on MariaDB/MySQL: tx columns added to hour/day tables of an older state, PortStatTx upsert, roll-up. """
    groups = ()

    def test_migrate_write_roll_up_sums(self):
        from sql_db.db_statistic import STAT_LEVEL_COLS, stat_tables
        old = stat_tables(True)['PortStatHour'].replace(",\n\t`tx_bytes` BIGINT NOT NULL DEFAULT 0", '') \
            .replace(",\n\t`tx_frames` BIGINT NOT NULL DEFAULT 0", '')
        self.db._commit_query(old)
        self.db._commit_query("INSERT INTO PortStatHour (time, port_id, minutes, N_pack) "
                              "VALUES ('2026-11-01 10:00:00', 1, 3, 7);")
        self.db.check_tables_exists('port_stat')
        cols = [r[0] for r in self.db._send_query("SHOW COLUMNS FROM PortStatHour;")]
        self.assertEqual(tuple(cols), STAT_LEVEL_COLS)
        self.assertEqual(self.db.stat_migrate_columns(), [])
        for t in ('2026-12-01 10:00:00', '2026-12-01 10:30:00'):
            self.db.PortStat_insert_data({'time': t, 'port_id': 1, 'N_pack': 2, 'tx_bytes': 1000, 'tx_frames': 10})
        self.db.stat_tx_add('2026-12-01 10:30:00', 1, 5, 1)
        want = {1: {'tx_bytes': 2005, 'tx_frames': 21}}
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), want)
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        self.db.stat_roll_up('day', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        self.assertEqual(self.count('PortStatTx'), 0)
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), want)


if __name__ == '__main__':
    unittest.main()
