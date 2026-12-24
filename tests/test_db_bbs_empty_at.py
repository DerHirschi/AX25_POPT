"""
KOORDINATION>BBS-106 repair: bulletins stored with an empty @BBS before the fix (bbs/bbs_empty_at.py,
db_main.bbs_in_empty_at / bbs_in_set_empty_at). Only on an explicit command, preview first. Invented calls/BIDs.
"""
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from test_db_bbs_search import put_in

from bbs import bbs_empty_at

OWN = 'MD1BBS'


def flag_and_at(db, bid):
    return tuple(db._send_query_bin("SELECT flag, to_bbs FROM pms_in_msg WHERE BID = %s;", (bid,))[0])


def mid_of(db, bid):
    return int(db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (bid,))[0][0])


class TestEmptyAt(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        put_in(self.db, 'WP1_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')         # live case: taken local
        put_in(self.db, 'Z2_MD3AAA', to_call='Z', to_bbs='', typ='B', flag='H')           # held
        put_in(self.db, 'N3_MD3AAA', to_call='INFO', to_bbs='', typ='B', flag='$')        # not checked yet
        put_in(self.db, 'OK4_MD3AAA', to_call='WP', to_bbs='EU', typ='B', flag='F')       # has its @BBS
        put_in(self.db, 'PN5_MD3AAA', to_call='MD1ABC', to_bbs='', typ='P', flag='F')     # private: not offered
        put_in(self.db, 'DL6_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='DL')        # deleted
        put_in(self.db, 'OWN7_MD1BBS', to_call='ALLE', to_bbs='', typ='B', flag='F',      # own local bulletin
               from_bbs='MD1BBS.#BLN.DEU.EU')

    def test_preview_lists_only_foreign_bulletins_without_at(self):
        rows = bbs_empty_at.preview(self.db, OWN)
        self.assertEqual(['WP1_MD3AAA', 'Z2_MD3AAA', 'N3_MD3AAA'], [r['bid'] for r in rows])
        self.assertEqual(set(bbs_empty_at.PREVIEW_KEYS) | {'proposal'}, set(rows[0]))
        self.assertEqual(('WP', 'F', 'Test'), (rows[0]['to_call'], rows[0]['flag'], rows[0]['subject']))
        self.assertIsInstance(rows[0]['mid'], int)

    def test_preview_changes_nothing(self):
        rows = "SELECT BID, flag, to_bbs FROM pms_in_msg ORDER BY MSGID;"
        before = self.db._send_query_bin(rows, ())
        bbs_empty_at.preview(self.db, OWN)
        self.assertEqual(before, self.db._send_query_bin(rows, ()))

    def test_apply_sets_at_and_checks_again(self):
        mids = [r['mid'] for r in bbs_empty_at.preview(self.db, OWN)]
        changed = bbs_empty_at.apply(self.db, mids, 'eu', by='MD1ABC')
        self.assertEqual(sorted(mids), changed)
        self.assertEqual(('$', 'EU'), flag_and_at(self.db, 'WP1_MD3AAA'))     # forward check again
        self.assertEqual(('H', 'EU'), flag_and_at(self.db, 'Z2_MD3AAA'))      # still held
        self.assertEqual(('$', 'EU'), flag_and_at(self.db, 'N3_MD3AAA'))
        self.assertEqual([], bbs_empty_at.preview(self.db, OWN))
        self.assertIn('WP1_MD3AAA', [r[1] for r in self.db.bbs_get_msg_fwd_check()])
        self.assertTrue(lock_is_free(self.db))

    def test_apply_touches_only_rows_without_at(self):
        others = [mid_of(self.db, b) for b in ('OK4_MD3AAA', 'PN5_MD3AAA', 'DL6_MD3AAA')]
        self.assertEqual([], bbs_empty_at.apply(self.db, others, 'WW'))
        self.assertEqual(('F', 'EU'), flag_and_at(self.db, 'OK4_MD3AAA'))
        self.assertEqual(('F', ''), flag_and_at(self.db, 'PN5_MD3AAA'))
        self.assertEqual(('DL', ''), flag_and_at(self.db, 'DL6_MD3AAA'))
        one = mid_of(self.db, 'WP1_MD3AAA')
        self.assertEqual([one], bbs_empty_at.apply(self.db, [one], 'WW'))
        self.assertEqual([], bbs_empty_at.apply(self.db, [one], 'EU'))           # second time: already set
        self.assertEqual(('$', 'WW'), flag_and_at(self.db, 'WP1_MD3AAA'))

    def test_bad_input_refused(self):
        one = mid_of(self.db, 'WP1_MD3AAA')
        for bad in ('', ' ', 'EU WW', 'E\x01U', 'EU.', '.EU', 'EU..WW', 'X' * 41, "EU'--"):
            with self.subTest(at=bad), self.assertRaises(ValueError):
                bbs_empty_at.apply(self.db, [one], bad)
        with self.assertRaises(ValueError):
            bbs_empty_at.apply(self.db, [], 'EU')
        with self.assertRaises(ValueError):
            bbs_empty_at.apply(self.db, range(1, self.db.EMPTY_AT_MAX + 2), 'EU')
        self.assertEqual(('F', ''), flag_and_at(self.db, 'WP1_MD3AAA'))
        self.assertEqual('EU.WW', bbs_empty_at.clean_at('@eu.ww'))
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', bbs_empty_at.clean_at('md7box.#dd.sax.deu.eu'))
        self.assertEqual('', bbs_empty_at.clean_at('#DD'))

    def test_preview_limit(self):
        for n in range(5):
            put_in(self.db, f'M{n}_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')
        with mock.patch.object(type(self.db), 'EMPTY_AT_MAX', 4):
            rows = bbs_empty_at.preview(self.db, OWN)
        self.assertEqual(4, len(rows))
        self.assertEqual('WP1_MD3AAA', rows[0]['bid'])                           # oldest first


class TestMysqlQueries(unittest.TestCase):
    """ MySQL path: placeholder style and count checked by FakeMySQL """

    def test_preview_and_apply(self):
        db, fake = make_mysql_db(self, result=[(7, b'WP1_MD3AAA', 'MD4BBB', 'MD3AAA', 'WP', b'WP', '', 'F')])
        self.assertEqual([7], [r['mid'] for r in bbs_empty_at.preview(db, OWN)])
        db, fake = make_mysql_db(self, result=[(7,)])
        self.assertEqual([7], bbs_empty_at.apply(db, [7, 9], 'EU'))
        update = [q for q, d in fake.queries if q.startswith('UPDATE')]
        self.assertEqual(1, len(update))
        self.assertIn("CASE WHEN flag='F'", update[0])
        self.assertEqual(('EU', 7), [d for q, d in fake.queries if q.startswith('UPDATE')][0])


class TestBbsMethods(unittest.TestCase):

    def test_apply_starts_forward_check_only_on_change(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._db = make_memory_db(with_data=False)
        bbs._pms_cfg = {'user': OWN}
        put_in(bbs._db, 'WP1_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')
        bbs._in_msg_fwd_check = mock.Mock()
        mid = bbs.empty_at_preview()[0]['mid']
        self.assertEqual([mid], bbs.empty_at_apply([mid], 'EU', by='MD1ABC'))
        bbs._in_msg_fwd_check.assert_called_once_with()
        self.assertEqual([], bbs.empty_at_apply([mid], 'EU'))
        bbs._in_msg_fwd_check.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
