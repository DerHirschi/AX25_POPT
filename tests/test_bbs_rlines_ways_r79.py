"""
    KOORDINATION>BBS-202 (T2 pre-stage, JAGD_R_ZEILEN_R79): the way table learns from the one R: parser
    (bbs_fnc.r_hops -> bbs_net_data.parse_r_line). The hunt tests (test_tw_r_lines_fwd_paths_r79) hold R1-R9; this
    file holds what the fix adds: old rows of older versions stay usable (K1, no data deleted), the time of a way
    never moves back, a time in the future counts as now, the own box teaches nothing, the path check sees every
    box of a long path. In-memory SQLite, calls MD<n>xxx, invented H addresses.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import parse_fwd_paths, get_pathlist_fm_header, r_hops
from bbs.bbs_fwd_connection import BBSConnection
from db_fixtures import make_memory_db
from log_assert import assert_no_logs

FBB = 'R:261227/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Salzwedel] $:18122-MD2BBS'
DPB = 'R:261227/0520Z @:MD5DPB.#HH.DEU.EU [DPBox 6.00] LT:010'


def learn(db, lines):
    path = parse_fwd_paths(lines)
    db._fwd_paths_insert(path)
    db._fwd_path_node_insert(path)
    return path


def rows(db, table):
    return db._send_query(f'SELECT * FROM {table};') or []


class OldRows(unittest.TestCase):
    """ rows written by older versions (lower case, arrival time) stay readable; nothing is deleted """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        q = ("INSERT INTO fwdPaths (path, destBBS, fromBBS, hops, lastUpdate) VALUES (%s, %s, %s, %s, %s);")
        self.db._commit_query_bin(q, ('md2bbs>md5dpb', 'md5dpb', 'md2bbs', 2, '2026-12-27 06:00:00'))

    def test_old_lower_case_row_found_by_upper_call(self):
        self.assertEqual([(r[0], r[1], r[2]) for r in self.db.bbs_get_fwdPaths_lowHop('MD5DPB')],
                         [('MD2BBS', 2, 'MD2BBS>MD5DPB')])
        self.assertEqual(len(self.db.bbs_get_fwdPaths_mostCurrent('md5dpb')), 1)

    def test_old_and_new_spelling_read_as_one_nothing_deleted(self):
        learn(self.db, [FBB, DPB])
        self.assertEqual(len(rows(self.db, 'fwdPaths')), 2, 'the old row stays in the table')
        self.assertEqual([(r[0], r[2]) for r in self.db.bbs_get_fwdPaths_lowHop('MD5DPB')],
                         [('MD2BBS', 'MD2BBS>MD5DPB')])


class WayTime(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def last(self):
        # lastUpdate by name: fwdPaths has lastPN after it (PRIO 185 G)
        (row,) = self.db._send_query('SELECT lastUpdate FROM fwdPaths;') or [(None,)]
        return str(row[0])

    def test_time_of_the_r_line(self):
        learn(self.db, [FBB, DPB])
        self.assertTrue(self.last().startswith('2026-12-27'), self.last())

    def test_older_mail_never_moves_the_time_back(self):
        learn(self.db, [FBB, DPB])
        learn(self.db, ['R:240101/0900Z @:MD2BBS.#SAW.SAA.DEU.EU #:1', DPB])
        self.assertTrue(self.last().startswith('2026-12-27'), self.last())

    def test_time_in_the_future_counts_as_now(self):
        learn(self.db, ['R:991231/2359Z @:MD2BBS.#SAW.SAA.DEU.EU #:1', DPB])
        self.assertEqual(self.last()[:4], time.strftime('%Y'))

    def test_no_time_is_the_arrival(self):
        learn(self.db, ['R:xx @:MD2BBS.#SAW.SAA.DEU.EU #:1', DPB])
        self.assertEqual(self.last()[:4], time.strftime('%Y'))


class Nodes(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_long_address_node_kept_without_regions_and_not_in_user_db(self):
        seen = []
        self.db._insert_BBS_in_UserDB = seen.append
        learn(self.db, ['R:261227/1739Z @:MD2BBS.#SAWXYZABCDEF.SAALEKREIS.DEUTSCHLAND.EUROPA #:1'])
        (row,) = rows(self.db, 'fwdNodes')
        self.assertEqual(row[0:2], ('MD2BBS', 'MD2BBS'))
        self.assertEqual(seen, [])

    def test_whole_address_goes_to_user_db_once_per_box(self):
        seen = []
        self.db._insert_BBS_in_UserDB = seen.append
        learn(self.db, [FBB, FBB, DPB])
        self.assertEqual(seen, ['MD2BBS.#SAW.SAA.DEU.EU', 'MD5DPB.#HH.DEU.EU'])

    def test_failed_insert_is_reported_not_raised(self):
        self.db._commit_query_bin = lambda *a, **k: None
        with self.assertLogs('BBS', 'WARNING'):
            self.assertFalse(self.db._fwd_paths_insert(parse_fwd_paths([FBB])))


class PathCheck(unittest.TestCase):
    def test_path_check_sees_every_box(self):
        lines = [f'R:261227/{i % 24:02d}00Z @:MD{2 + i % 7}B{i:02d}.#A.DEU.EU #:1' for i in range(60)]
        self.assertEqual(len(get_pathlist_fm_header(lines)), 60)
        self.assertEqual(len(parse_fwd_paths(lines)), 30, 'the way table: at most HOPS_MAX')

    def test_path_check_ignores_an_at_in_the_comment(self):
        line = 'R:261227/1739Z @:MD2BBS.#SAW.DEU.EU [ops@md9xyz] #:1'
        self.assertEqual(get_pathlist_fm_header([line]), ['MD2BBS'])

    def test_bytes_lines(self):
        self.assertEqual([h[0] for h in r_hops([FBB.encode()])], ['MD2BBS'])


class OwnBox(unittest.TestCase):
    """ a mail whose R: lines hold the own box (a loop) teaches no way """

    def conn(self, lines, own='MD1NOD'):
        bbs = SimpleNamespace(get_pms_cfg=lambda: {'user': own})
        return SimpleNamespace(_rx_msg_header={'B1': {'fwd_path': parse_fwd_paths(lines)}}, _bbs=bbs)

    def test_own_box_in_path_learns_nothing(self):
        c = self.conn([FBB, 'R:261226/1000Z @:MD1NOD.#NRW.DEU.EU #:1', DPB])
        BBSConnection._own_box_learns_nothing(c, 'B1', '')
        self.assertEqual(c._rx_msg_header['B1']['fwd_path'], [])

    def test_other_path_kept(self):
        c = self.conn([FBB, DPB])
        with assert_no_logs(self, 'BBS'):
            BBSConnection._own_box_learns_nothing(c, 'B1', '')
        self.assertEqual(len(c._rx_msg_header['B1']['fwd_path']), 2)

    def test_no_own_call_keeps_the_way(self):
        c = self.conn([FBB, DPB], own='')
        BBSConnection._own_box_learns_nothing(c, 'B1', '')
        self.assertEqual(len(c._rx_msg_header['B1']['fwd_path']), 2)


if __name__ == '__main__':
    unittest.main()
