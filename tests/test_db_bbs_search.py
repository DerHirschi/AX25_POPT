"""Mail search for the message center (sql_db/db_bbs_search.py, PRIO 86, KOORDINATION>DB-35).
Invented calls and mails only. SearchCases also run against a real server in test_db_mysql_live."""
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from sql_db import db_bbs_search
from sql_db.db_bbs_search import IN_COLS, OUT_COLS, search_terms


def put_in(db, bid, subject=b'Test', from_call='MD2XYZ', from_bbs='MD2BBS.#HH.DEU.EU', to_call='MD1ABC',
           to_bbs='MD1BBS.#BLN.DEU.EU', typ='P', flag='IN', msg=b'nothing here'):
    db._commit_query_bin("INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, msg, time, "
                         "rx_time, new, flag, typ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);",
                         (bid, from_call, from_bbs, to_call, to_bbs, len(msg), subject, msg, '2026-12-20 10:00:00',
                          '2026-12-20 10:00:01', 1, flag, typ))


def put_out(db, bid, subject=b'Out', to_call='MD2XYZ', typ='P', flag='E', msg=b'draft text'):
    db._commit_query_bin("INSERT INTO pms_out_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, msg, time, "
                         "type, flag) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);",
                         (bid, 'MD1ABC', 'MD1BBS.#BLN.DEU.EU', to_call, 'MD2BBS', len(msg), subject, msg,
                          '2026-12-20 11:00:00', typ, flag))


def bids(res):
    return [r[IN_COLS.index('BID')] for r in res['rows']]


def search_all(fn, *args, **kw):
    """ Follow the cursor until done; (all hits, number of calls). """
    rows, calls, before = [], 0, None
    while True:
        res = fn(*args, before_id=before, **kw)
        calls += 1
        rows += res['rows']
        if res['done']:
            return rows, calls
        before = res['next_before']


class SearchCases:
    """ self.db: SQL_Database with the bbs tables, no mails. """

    def fill(self):
        put_in(self.db, 'B1', subject=b'Treffen Samstag')
        put_in(self.db, 'B2', subject='Antenne für 70cm'.encode('utf-8'), from_call='MD3QRP')
        put_in(self.db, 'B3', subject='Grüße'.encode('latin-1'), to_call='MD4DEF', to_bbs='MD9BBS')
        put_in(self.db, 'B4', subject=b'Contest', typ='B', to_call='TECHNIK', msg=b'Log of the 100% CONTEST run')
        put_in(self.db, 'B5', subject=b'treffen geloescht', flag='DL')
        put_in(self.db, 'B6', subject=b'Treffen gehalten', flag='H')
        put_out(self.db, 'O1', subject=b'Re: Treffen Samstag')
        put_out(self.db, 'O2', subject=b'Gesendet', flag='S', msg=b'QSL via MD9BBS')

    def test_subject_case_and_umlauts(self):
        self.fill()
        self.assertEqual(bids(self.db.bbs_search_in('TREFFEN')), ['B6', 'B1'])            # DL excluded, newest first
        self.assertEqual(bids(self.db.bbs_search_in('fÜr 70')), ['B2'])              # utf-8, any case
        self.assertEqual(bids(self.db.bbs_search_in('grüße')), ['B3'])         # latin-1 bytes
        self.assertEqual(bids(self.db.bbs_search_in('samstag treffen')), ['B1'])          # every word, any order
        self.assertEqual(bids(self.db.bbs_search_in('treffen', exclude_flags=())), ['B6', 'B5', 'B1'])
        self.assertEqual(bids(self.db.bbs_search_in('treffen', exclude_flags=('DL', 'H'))), ['B1'])
        self.assertEqual(bids(self.db.bbs_search_in('treffen', include_flags=('DL',), exclude_flags=())), ['B5'])
        self.assertTrue(lock_is_free(self.db))

    def test_from_to_and_fields(self):
        self.fill()
        self.assertEqual(bids(self.db.bbs_search_in('qrp')), ['B2'])                      # from_call
        self.assertEqual(bids(self.db.bbs_search_in('md9bbs')), ['B3'])                   # to_bbs
        self.assertEqual(bids(self.db.bbs_search_in('#hh', fields=('from',))), ['B6', 'B4', 'B3', 'B2', 'B1'])
        self.assertEqual(bids(self.db.bbs_search_in('qrp', fields=('subject',))), [])
        self.assertEqual(bids(self.db.bbs_search_in('qrp', fields=('to',))), [])
        self.assertEqual(bids(self.db.bbs_search_in('qrp', fields=('bogus',))), ['B2'])   # unknown: default fields
        self.assertEqual(bids(self.db.bbs_search_in('xyz@md2')), ['B6', 'B4', 'B3', 'B1'])  # call@bbs
        self.assertEqual(bids(self.db.bbs_search_in('samstag@')), [])                     # never across fields

    def test_text_search_and_wildcards(self):
        self.fill()
        self.assertEqual(bids(self.db.bbs_search_in('contest run')), [])                  # text not by default
        self.assertEqual(bids(self.db.bbs_search_in('contest run', fields=('text',))), ['B4'])
        self.assertEqual(bids(self.db.bbs_search_in('100%', fields=('text',))), ['B4'])   # % is plain text
        self.assertEqual(bids(self.db.bbs_search_in('_', fields=('text',))), [])

    def test_typ_and_rubric(self):
        self.fill()
        self.assertEqual(bids(self.db.bbs_search_in('', typ='B')), ['B4'])
        self.assertEqual(bids(self.db.bbs_search_in('contest', typ='P')), [])
        self.assertEqual(bids(self.db.bbs_search_in('', typ='B', to_call='TECHNIK')), ['B4'])
        self.assertEqual(bids(self.db.bbs_search_in('', to_call='TECHNIK')), ['B4'])     # no typ: checked in Python
        self.assertEqual(bids(self.db.bbs_search_in('', typ='B', to_call='ALLE')), [])
        row = self.db.bbs_search_in('contest')['rows'][0]
        self.assertEqual(len(row), len(IN_COLS))
        self.assertEqual((row[IN_COLS.index('typ')], row[IN_COLS.index('flag')]), ('B', 'IN'))

    def test_out_box(self):
        self.fill()
        res = self.db.bbs_search_out('treffen')
        self.assertEqual([r[1] for r in res['rows']], ['O1'])
        self.assertEqual(len(res['rows'][0]), len(OUT_COLS))
        self.assertEqual([r[1] for r in self.db.bbs_search_out('')['rows']], ['O2', 'O1'])
        self.assertEqual([r[1] for r in self.db.bbs_search_out('', include_flags=('E',))['rows']], ['O1'])
        self.assertEqual([r[1] for r in self.db.bbs_search_out('md9bbs', fields=('text',))['rows']], ['O2'])
        self.assertEqual([r[1] for r in self.db.bbs_search_out('', typ='B')['rows']], [])

    def test_pages_with_limit_and_scan(self):
        for n in range(30):
            put_in(self.db, f'P{n:02d}', subject=b'hit' if n % 3 == 0 else b'other')
        first = self.db.bbs_search_in('hit', limit=4)
        self.assertEqual(bids(first), ['P27', 'P24', 'P21', 'P18'])
        self.assertFalse(first['done'])
        second = self.db.bbs_search_in('hit', limit=4, before_id=first['next_before'])
        self.assertEqual(bids(second), ['P15', 'P12', 'P09', 'P06'])
        rows, calls = search_all(self.db.bbs_search_in, 'hit', limit=4, scan=5)
        self.assertEqual([r[1] for r in rows], [f'P{n:02d}' for n in range(27, -1, -3)])   # none twice, none lost
        self.assertGreaterEqual(calls, 6)
        res = self.db.bbs_search_in('hit', limit=10, scan=3)
        self.assertEqual((len(res['rows']), res['scanned']), (3, 10))                      # scan >= limit
        self.assertTrue(self.db.bbs_search_in('nothing', scan=100)['done'])

    def test_deleted_mails_do_not_stretch_the_window(self):
        for n in range(20):
            put_in(self.db, f'D{n:02d}', subject=b'gone', flag='DL')
        put_in(self.db, 'K1', subject=b'gone but kept')
        put_in(self.db, 'K0', subject=b'later')
        res = self.db.bbs_search_in('gone', scan=5, limit=1)
        self.assertEqual(bids(res), ['K1'])
        res = self.db.bbs_search_in('gone', scan=5, limit=1, before_id=res['next_before'])
        self.assertEqual((bids(res), res['scanned'], res['done']), ([], 5, False))


class TestSearchSqlite(SearchCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_db_off(self):
        self.db.db = None
        self.assertIsNone(self.db.bbs_search_in('x'))
        self.assertIsNone(self.db.bbs_search_out('x'))

    def test_one_statement_per_call(self):
        self.fill()
        with mock.patch.object(self.db, '_send_query_bin', wraps=self.db._send_query_bin) as spy:
            self.db.bbs_search_in('treffen', fields=('subject', 'text'))
        self.assertEqual(spy.call_count, 1)

    def test_window_uses_an_index(self):
        """ No full table scan: the window walks idx_pmsin_typ_id / _typ_to, or the primary key. """
        self.db.check_tables_exists('bbs')               # the memory fixture has no indexes yet
        self.fill()
        conn = self.db.db.conn
        plans = []
        with mock.patch.object(self.db, '_send_query_bin',
                               side_effect=lambda q, d: plans.append(conn.execute(
                                   'EXPLAIN QUERY PLAN ' + q.replace('%s', '?'), d).fetchall()) or []):
            self.db.bbs_search_in('x', typ='P')
            self.db.bbs_search_in('x', typ='B', to_call='TECHNIK')
            self.db.bbs_search_in('x')
            self.db.bbs_search_out('x', fields=('text',))
        details = [' '.join(str(r[-1]) for r in plan) for plan in plans]
        self.assertIn('idx_pmsin_typ_id', details[0])
        self.assertIn('idx_pmsin_typ_to', details[1])
        for detail in details:
            self.assertNotIn('TEMP B-TREE', detail)       # never sorts the whole table
        for detail in details[2:]:
            self.assertRegex(detail, 'SCAN (TABLE )?pms_(in|out)_msg')    # rowid order, stops after LIMIT

    def test_text_cut(self):
        put_in(self.db, 'L1', msg=b'a' * 100 + b'needle')
        with mock.patch.object(db_bbs_search, 'TEXT_MAX_BYTES', 100):
            self.assertEqual(bids(self.db.bbs_search_in('needle', fields=('text',))), [])
        self.assertEqual(bids(self.db.bbs_search_in('needle', fields=('text',))), ['L1'])

    def test_bad_numbers(self):
        self.fill()
        res = self.db.bbs_search_in('treffen', limit='x', scan=None)
        self.assertEqual(bids(res), ['B6', 'B1'])
        self.assertEqual(len(self.db.bbs_search_in('', limit=0)['rows']), 1)


class TestSearchMysqlQuery(unittest.TestCase):

    def test_placeholders_only(self):
        db, fake = make_mysql_db(self, result=[])
        res = db.bbs_search_in("x' OR 1=1 --", typ='B', to_call="TE'CH", fields=('text',), before_id=99, limit=3,
                               scan=10)
        self.assertEqual(res, {'rows': [], 'next_before': None, 'done': True, 'scanned': 0})
        query, data = fake.queries[-1]
        self.assertEqual(data, (db_bbs_search.TEXT_MAX_BYTES, 'B', "TE'CH", 99, 10))
        self.assertNotIn("TE'CH", query)
        self.assertNotIn("OR 1=1", query)
        self.assertIn("SUBSTR(msg, 1, %s)", query)
        self.assertTrue(query.endswith("ORDER BY MSGID DESC LIMIT %s;"))


class TestTerms(unittest.TestCase):

    def test_terms(self):
        self.assertEqual(search_terms('  Grüße  MD1 '), ['grüsse', 'md1'])
        self.assertEqual(search_terms(None), [])
        self.assertEqual(search_terms(b'ABC'), ['abc'])


if __name__ == '__main__':
    unittest.main()
