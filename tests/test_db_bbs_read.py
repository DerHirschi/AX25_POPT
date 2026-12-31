"""Read-only BBS queries (sql_db/db_bbs_read.py): MAIL beacon (BBS>DB-8), BBS-Web pages (WEB>DB-1..3).
Invented calls and mails only."""
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db

NOW = datetime(2026, 12, 20, 18, 0)
OWN_BBS = 'MD1BBS.#BLN.DEU.EU'


def add_in(db, n, typ='P', to_call='MD1ABC', to_bbs=OWN_BBS, new=1, flag='IN', age=timedelta(hours=1),
           from_call='MD2XYZ', subject=b'Test'):
    rx = (NOW - age).strftime('%Y-%m-%d %H:%M:%S')
    db.db.conn.execute(
        "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, time, "
        "rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f'{n}_MD2XYZ', from_call, 'MD2BBS', to_call, to_bbs, 10, subject, b'R:hdr', b'text ' * 3, rx, rx, new,
         flag, typ))


class TestMailBeacon(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_new_pn_calls(self):
        add_in(self.db, 1, to_call='MD3CCC')
        add_in(self.db, 2, to_call='MD1ABC')
        add_in(self.db, 3, to_call='MD1ABC')                         # twice: once in the list
        add_in(self.db, 4, to_call='MD4DDD', new=0)                  # read
        add_in(self.db, 5, to_call='MD5EEE', flag='DL')
        add_in(self.db, 6, to_call='MD6FFF', flag='H')
        add_in(self.db, 7, to_call='WP')
        add_in(self.db, 8, to_call='MD7GGG', age=timedelta(days=8))  # too old
        add_in(self.db, 9, typ='B', to_call='ALLE')                  # bulletin
        add_in(self.db, 10, to_call='MD8HHH', to_bbs='MD9BBS.#HH.DEU.EU')
        add_in(self.db, 11, to_call='MD9III', to_bbs='')
        self.assertEqual(self.db.bbs_get_new_pn_calls(now=NOW),
                         ['MD1ABC', 'MD3CCC', 'MD8HHH', 'MD9III'])
        self.assertEqual(self.db.bbs_get_new_pn_calls(own_bbs=OWN_BBS, now=NOW), ['MD1ABC', 'MD3CCC', 'MD9III'])
        self.assertEqual(self.db.bbs_get_new_pn_calls(max_age_days=10, own_bbs=OWN_BBS, now=NOW),
                         ['MD1ABC', 'MD3CCC', 'MD7GGG', 'MD9III'])
        self.assertIn('MD6FFF', self.db.bbs_get_new_pn_calls(exclude_flags=('DL',), now=NOW))
        self.assertIn('WP', self.db.bbs_get_new_pn_calls(exclude_calls=(), now=NOW))
        self.assertTrue(lock_is_free(self.db))

    def test_count_active(self):
        for n, flag in enumerate(('IN', 'IN', 'DL', 'H', 'F')):
            add_in(self.db, n, flag=flag)
        self.assertEqual(self.db.bbs_count_active(), 4)
        self.assertEqual(self.db.bbs_count_active(exclude_flags=('DL', 'H')), 3)
        self.assertEqual(self.db.bbs_count_active(exclude_flags=()), 5)   # empty list excludes nothing

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.bbs_get_new_pn_calls(now=NOW), [])
        self.assertEqual(self.db.bbs_count_active(), 0)

    def test_mysql_placeholders(self):
        db, fake = make_mysql_db(self, result=[('MD1ABC',)])
        self.assertEqual(db.bbs_get_new_pn_calls(own_bbs=OWN_BBS, now=NOW), ['MD1ABC'])
        query, data = fake.queries[-1]
        self.assertEqual(data, ('P', '2026-12-13 18:00:00', 'DL', 'H', 'WP', OWN_BBS))
        self.assertNotIn(OWN_BBS, query)



def add_out(db, n, from_call='MD1ABC', flag='E'):
    db.db.conn.execute("INSERT INTO pms_out_msg (BID, from_call, to_call, to_bbs, subject, time, type, flag) "
                       "VALUES (?,?,?,?,?,?,?,?)", (f'{n}_MD1ABC', from_call, 'MD2XYZ', 'MD2BBS', b'Out', '2026-12-20', 'P',
                                                     flag))


HIDDEN = ('DL', 'H')


class TestWebPages(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_keyset_pages_newest_first(self):
        for n in range(1, 131):
            add_in(self.db, n, typ='B', to_call='ALLE' if n % 2 else 'TNC', flag='DL' if n % 10 == 0 else 'IN')
        seen, before = [], None
        while True:
            page = self.db.bbs_web_in_page('B', to_call='ALLE', exclude_flags=HIDDEN, before_id=before, limit=20)
            if not page:
                break
            self.assertLessEqual(len(page), 20)
            seen += page
            before = page[-1][0]
        ids = [row[0] for row in seen]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), self.db.bbs_web_in_count('B', to_call='ALLE', exclude_flags=HIDDEN))
        self.assertEqual(len(ids), 65)                                 # odd numbers; DL only on multiples of 10
        self.assertEqual(len(seen[0]), 11)
        self.assertEqual(len(self.db.bbs_web_in_page('B', limit=1000)), 100)        # hard limit
        self.assertEqual(self.db.bbs_web_in_count('B'), 130)
        self.assertEqual(self.db.bbs_web_in_count('B', exclude_flags=()), 130)       # empty list excludes nothing

    def test_pn_only_for_the_call_and_new_only(self):
        add_in(self.db, 1, to_call='MD1ABC')
        add_in(self.db, 2, to_call='MD1ABC', new=0)
        add_in(self.db, 3, to_call='MD3CCC')
        add_in(self.db, 4, to_call='MD1ABC', flag='H')
        rows = self.db.bbs_web_in_page('P', to_call='MD1ABC', exclude_flags=HIDDEN)
        self.assertEqual([r[0] for r in rows], [2, 1])
        self.assertEqual({r[4] for r in rows}, {'MD1ABC'})
        self.assertEqual(self.db.bbs_web_in_count('P', to_call='MD1ABC', exclude_flags=HIDDEN, new_only=True), 1)

    def test_subject_filter_escaped(self):
        for n, subj in enumerate((b'Rundspruch 100%', b'Rundspruch 1000', b'Wetter_DL', b'WetterXDL'), 1):
            add_in(self.db, n, typ='B', to_call='ALLE', subject=subj)
        self.assertEqual(self.db.bbs_web_in_count('B', subject_like='100%'), 1)
        self.assertEqual(self.db.bbs_web_in_count('B', subject_like='wetter_'), 1)        # _ is no wildcard
        self.assertEqual(self.db.bbs_web_in_count('B', subject_like='rundspruch'), 2)     # case as SQLite LIKE
        self.assertEqual(self.db.bbs_web_in_count('B', subject_like="'; DROP TABLE pms_in_msg; --"), 0)
        self.assertEqual(self.db.bbs_web_in_count('B'), 4)

    def test_get(self):
        add_in(self.db, 1, to_call='MD1ABC')
        add_in(self.db, 2, to_call='MD1ABC', flag='DL')
        row = self.db.bbs_web_in_get(1, 'P', to_call='MD1ABC', exclude_flags=HIDDEN)
        self.assertEqual(len(row), 13)
        self.assertEqual((row[0], row[11], row[12]), (1, b'R:hdr', b'text ' * 3))
        self.assertIsNone(self.db.bbs_web_in_get(1, 'P', to_call='MD3CCC', exclude_flags=HIDDEN))   # not his PN
        self.assertIsNone(self.db.bbs_web_in_get(2, 'P', to_call='MD1ABC', exclude_flags=HIDDEN))   # deleted
        self.assertIsNone(self.db.bbs_web_in_get(1, 'B'))
        self.assertIsNone(self.db.bbs_web_in_get(99, 'P'))

    def test_outbox_and_rubrics(self):
        for n, (call, flag) in enumerate((('MD1ABC', 'E'), ('MD1ABC-7', 'S+'), ('MD1ABCD', 'E'), ('MD1ABC', 'DL')), 1):
            add_out(self.db, n, call, flag)
        rows = self.db.bbs_web_out_page('MD1ABC', exclude_flags=('DL',))
        self.assertEqual([(r[0], r[2], r[7]) for r in rows], [(2, 'MD1ABC-7', 'S+'), (1, 'MD1ABC', 'E')])
        self.assertEqual(len(rows[0]), 8)
        # BBS-295: wide brings size and from_bbs as 9th / 10th field (column 'Size', the full sender address)
        self.db.db.conn.execute("UPDATE pms_out_msg SET size = 1234, from_bbs = 'MD1BBS.#BLN.DEU.EU' WHERE MID = 2")
        sized = self.db.bbs_web_out_page('MD1ABC', exclude_flags=('DL',), wide=True)
        self.assertEqual([(r[0], r[8], r[9]) for r in sized], [(2, 1234, 'MD1BBS.#BLN.DEU.EU'), (1, None, None)])
        self.assertEqual([r[:8] for r in sized], rows)
        self.assertEqual([r[0] for r in self.db.bbs_web_out_page('MD1ABC', before_id=2)], [1])
        for n, (rub, flag) in enumerate((('ALLE', 'IN'), ('ALLE', 'IN'), ('TNC', 'IN'), ('TNC', 'DL'), ('WX', 'DL')), 1):
            add_in(self.db, n, typ='B', to_call=rub, flag=flag)
        self.assertEqual(self.db.bbs_web_rubrics(exclude_flags=HIDDEN), [('ALLE', 2), ('TNC', 1)])
        self.assertEqual(self.db.bbs_web_rubrics(exclude_flags=HIDDEN, limit=1), [('ALLE', 2)])

    def test_index_created_and_used(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.db.check_tables_exists('bbs')
        self.assertTrue(any('idx_pmsin_typ_to' in line and 'created in' in line for line in logs.output))
        sent = []
        real = self.db._send_query_bin
        with mock.patch.object(self.db, '_send_query_bin', side_effect=lambda q, d: sent.append((q, d)) or real(q, d)):
            self.db.bbs_web_in_page('B', to_call='ALLE', exclude_flags=HIDDEN, before_id=500)
            self.db.bbs_web_in_count('B', to_call='ALLE', exclude_flags=HIDDEN)
            self.db.bbs_web_in_page('B', exclude_flags=HIDDEN)
            self.db.bbs_web_in_count('B', exclude_flags=HIDDEN)
        plans = [str(self.db.db.conn.execute("EXPLAIN QUERY PLAN " + q.replace('%s', '?'), d).fetchall())
                 for q, d in sent]
        for plan in plans:
            self.assertIn('idx_pmsin_typ_', plan)
            self.assertNotIn('TEMP B-TREE', plan)                       # no sort of the whole type
        for plan in plans[1::2]:
            self.assertIn('COVERING INDEX', plan)                       # COUNT never reads the rows

    def test_20000_bulletins_fast(self):
        """ WEB>DB-1 goal: 20 000 BL, page + COUNT < 50 ms on SQLite; asserted loosely (shared machine). """
        rubrics = ['ALLE', 'TNC', 'WX', 'DX', 'SAT', 'PR', 'LINUX', 'KIDS']
        rows = [(f'{n}_MD2XYZ', 'MD2XYZ', rubrics[n % 8], b'Subject %d' % n, '2026-12-20', 'IN', 'B') for n in range(20000)]
        self.db.db.conn.executemany("INSERT INTO pms_in_msg (BID, from_call, to_call, subject, rx_time, flag, typ) "
                                    "VALUES (?,?,?,?,?,?,?)", rows)
        with self.assertLogs('PoPT', 'INFO'):
            self.db.check_tables_exists('bbs')
        best = None
        for _ in range(3):
            t0 = time.monotonic()
            page = self.db.bbs_web_in_page('B', to_call='TNC', exclude_flags=HIDDEN, limit=50)
            total = self.db.bbs_web_in_count('B', to_call='TNC', exclude_flags=HIDDEN)
            took = time.monotonic() - t0
            best = took if best is None else min(best, took)
        self.assertEqual((len(page), total), (50, 2500))
        self.assertLess(best, 0.5)                                      # measured ~1-3 ms


class TestWebMySQL(unittest.TestCase):

    def test_placeholders_and_cast(self):
        db, fake = make_mysql_db(self, result=[])
        db.bbs_web_in_page('B', to_call='ALLE', subject_like='x', exclude_flags=HIDDEN, before_id=7, limit=5)
        query, data = fake.queries[-1]
        self.assertIn("CAST(subject AS CHAR) LIKE %s ESCAPE '!'", query)
        self.assertEqual(data, ('B', 'ALLE', '%x%', 'DL', 'H', 7, 5))
        self.assertTrue(lock_is_free(db))

    def test_index_ddl(self):
        from sql_db import sql_str
        pmsin = [i for i in sql_str.GROUP_INDEXES['bbs'] if i[0] == 'pms_in_msg']
        self.assertEqual(len(pmsin), 3)                                 # web pages (2) + held mails (R41)
        for table, name, sqlite_ddl, mysql_ddl in pmsin:
            self.assertEqual(mysql_ddl, sqlite_ddl)
            self.assertNotIn('IF NOT EXISTS', mysql_ddl)


if __name__ == '__main__':
    unittest.main()
