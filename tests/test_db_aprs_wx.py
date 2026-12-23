"""APRS weather queries (sql_db/db_aprs_wx.py, APRS>DB-1). Invented stations only."""
import unittest
from datetime import datetime, timedelta
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db, pace_spy
from sql_db import db_aprs_wx
from sql_db.db_aprs_wx import WX_SERIES_COLS, WX_STATION_COLS, wx_cutoff

NOW = datetime(2026, 12, 20, 18, 0)


def add_wx(db, call, age, temp='1.0'):
    rx = (NOW - age).strftime('%Y-%m-%d %H:%M:%S')
    db.db.conn.execute(
        "INSERT INTO APRSwx (from_call, to_call, path, port_id, latitude, longitude, distance, temperature, "
        "raw_timestamp, rx_time, comment) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (call, 'APRS', '', '1', '50.0', '10.0', '3.1', temp, '', rx, 'wx ' + call))


def n_rows(db, call=None):
    if call:
        return db.db.conn.execute("SELECT COUNT(*) FROM APRSwx WHERE from_call = ?", (call,)).fetchone()[0]
    return db.db.conn.execute("SELECT COUNT(*) FROM APRSwx").fetchone()[0]


class TestWxQueries(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        for h in (50, 30, 20, 10, 1):
            add_wx(self.db, 'MD1WX', timedelta(hours=h), temp=str(h))
        add_wx(self.db, 'MD2WX', timedelta(hours=40))
        add_wx(self.db, 'MD3WX-5', timedelta(hours=5))
        add_wx(self.db, 'MD3WX-5', timedelta(hours=2))

    def test_series(self):
        rows = self.db.aprsWX_get_series('MD1WX', NOW - timedelta(hours=25))
        self.assertEqual([r[5] for r in rows], ['20', '10', '1'])         # oldest first
        self.assertEqual(len(rows[0]), len(WX_SERIES_COLS.split(',')))
        self.assertEqual(rows[0][10], 'MD1WX')
        datetime.strptime(rows[0][15], '%Y-%m-%d %H:%M:%S')
        until = (NOW - timedelta(hours=10)).strftime('%Y-%m-%d %H:%M:%S')
        self.assertEqual([r[5] for r in self.db.aprsWX_get_series('MD1WX', NOW - timedelta(days=9), until)],
                         ['50', '30', '20'])                               # until is exclusive
        self.assertEqual([r[5] for r in self.db.aprsWX_get_series('MD1WX', NOW - timedelta(days=9), limit=2)],
                         ['10', '1'])                                      # limit: the newest, still ascending
        self.assertEqual(self.db.aprsWX_get_series('MD1W', NOW - timedelta(days=9)), [])
        self.assertEqual(self.db.aprsWX_get_series('', NOW), [])
        self.assertTrue(lock_is_free(self.db))

    def test_old_call_query_sorted_like_series(self):
        rows = self.db.aprsWX_get_data_f_call('MD1WX')
        self.assertEqual([r[5] for r in rows], ['50', '30', '20', '10', '1'])
        self.assertEqual([r[5] for r in rows], [r[5] for r in self.db.aprsWX_get_series('MD1WX', '')])

    def test_stations(self):
        rows = self.db.aprsWX_get_stations(NOW - timedelta(hours=24))
        self.assertEqual([(r[1], r[10]) for r in rows], [('MD1WX', '1'), ('MD3WX-5', '1.0')])
        self.assertEqual(len(rows[0]), len(WX_STATION_COLS.split(',')))
        self.assertEqual((rows[0][-2], rows[0][-1]), ('50.0', '10.0'))
        self.assertEqual(rows[1][0], (NOW - timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S'))
        self.assertEqual(len(self.db.aprsWX_get_stations(NOW - timedelta(days=9))), 3)
        self.assertEqual(self.db.aprsWX_get_stations(NOW), [])

    def test_delete_call(self):
        self.assertEqual(self.db.aprsWX_delete_call('MD3WX-5'), 2)
        self.assertEqual(n_rows(self.db, 'MD3WX-5'), 0)
        self.assertEqual(n_rows(self.db), 6)
        self.assertEqual(self.db.aprsWX_delete_call('MD3WX'), 0)
        self.assertEqual(self.db.aprsWX_delete_call(''), 0)
        self.assertTrue(lock_is_free(self.db))

    def test_delete_older_in_windows(self):
        cut = NOW - timedelta(hours=15)
        paced = pace_spy(self.db)
        self.assertEqual(self.db.aprsWX_delete_older(cut, batch=2), 4)    # 50, 30, 20 h and MD2WX 40 h
        self.assertTrue(paced)                                          # R44: between the windows, lock free
        self.assertEqual(set(paced), {(None, True)})
        self.assertEqual(n_rows(self.db), 4)
        self.assertEqual(self.db.aprsWX_delete_older(cut, batch=2), 0)
        self.assertEqual(self.db.aprsWX_delete_older(None), 0)
        self.assertTrue(lock_is_free(self.db))

    def test_delete_older_releases_the_lock_between_windows(self):
        windows = []
        orig = self.db.transaction

        def counting():
            windows.append(1)
            return orig()
        with mock.patch.object(self.db, 'transaction', counting):
            self.db.aprsWX_delete_older(NOW, batch=3)
        self.assertEqual(n_rows(self.db), 0)
        self.assertGreaterEqual(len(windows), 3)

    def test_delete_older_stops(self):
        self.assertEqual(self.db.aprsWX_delete_older(NOW, batch=1, should_stop=lambda: True), 0)
        self.assertEqual(n_rows(self.db), 8)

    def test_cutoff(self):
        self.assertEqual(wx_cutoff(365, NOW), '2025-12-20 18:00:00')
        self.assertIsNone(wx_cutoff(0, NOW))
        self.assertIsNone(wx_cutoff(-1, NOW))
        self.assertIsNone(wx_cutoff('x', NOW))
        self.assertEqual(db_aprs_wx.WX_KEEP_DAYS_DEFAULT, 365)

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.aprsWX_get_series('MD1WX', NOW), [])
        self.assertEqual(self.db.aprsWX_get_stations(NOW), [])
        self.assertEqual(self.db.aprsWX_delete_call('MD1WX'), 0)
        self.assertEqual(self.db.aprsWX_delete_older(NOW), 0)

    def test_index_created_and_used(self):
        self.db.check_tables_exists('aprs')
        conn = self.db.db.conn
        self.assertTrue(conn.execute("SELECT 1 FROM sqlite_master WHERE name='idx_aprswx_call_time'").fetchone())
        captured = []
        orig = self.db._send_query_bin

        def capture(query, data):
            captured.append((query.replace('%s', '?'), data))
            return orig(query, data)
        with mock.patch.object(self.db, '_send_query_bin', capture):
            self.db.aprsWX_get_series('MD1WX', NOW - timedelta(days=1))
            self.db.aprsWX_get_stations(NOW - timedelta(days=1))
        plans = [' '.join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + q, d)) for q, d in captured
                 if 'sqlite_master' not in q]
        # only the index, not the wording: sqlite < 3.36 writes 'SEARCH TABLE APRSwx ...' (vps, Python 3.8)
        self.assertIn('USING INDEX idx_aprswx_call_time', plans[0])
        self.assertIn('USING COVERING INDEX idx_aprswx_time_call', plans[1])
        self.assertNotIn('SCAN APRSwx', ' '.join(plans))

    def test_stations_without_time_index(self):
        """ Before the index exists (created in the background): no hint, same result. """
        self.assertEqual(len(self.db.aprsWX_get_stations(NOW - timedelta(days=9))), 3)
        self.assertFalse(self.db._wx_time_index_ok)


class TestWxMySQL(unittest.TestCase):

    def test_placeholders(self):
        db, fake = make_mysql_db(self, result=[])
        db.aprsWX_get_series('MD1WX', NOW, NOW, limit=5)
        query, data = fake.queries[-1]
        self.assertIn(') newest ORDER BY', query)                        # MySQL needs the alias
        self.assertEqual(data, ('MD1WX', '2026-12-20 18:00:00', '2026-12-20 18:00:00', 5))
        db.aprsWX_get_stations(NOW)
        self.assertIn(') last ON', fake.queries[-1][0])
        db._wx_time_index_ok = True
        db.aprsWX_get_stations(NOW)
        self.assertIn('FROM APRSwx FORCE INDEX (idx_aprswx_time_call) WHERE', fake.queries[-1][0])
        self.assertTrue(lock_is_free(db))

    def test_index_ddl(self):
        from sql_db import sql_str
        self.assertEqual([e[1] for e in sql_str.GROUP_INDEXES['aprs']], ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        for table, name, sqlite_ddl, mysql_ddl in sql_str.GROUP_INDEXES['aprs']:
            self.assertEqual((table, sqlite_ddl), ('APRSwx', mysql_ddl))


if __name__ == '__main__':
    unittest.main()
