"""
    DEV-Testwache R79 (KOORDINATION>TESTWACHE-111, Fehlerjagd): R: lines of received mails -> learned forward ways
    (bbs_fnc.parse_fwd_paths -> db_main._fwd_paths_insert / _fwd_path_node_insert -> bbs_get_fwdPaths_lowHop /
    _mostCurrent, used by bbs_main._pn_lookup with pn_auto_path 1/2).
    Classes with a red finding are behind POPT_FUNK_TW_RLINES_OPEN (findings in
    DEV-Koordination/berichte/JAGD_R_ZEILEN_R79.md); the rest pins what works.
    In-memory SQLite (tests/db_fixtures.make_memory_db) and the MySQL stand-in; calls MD<n>xxx, invented
    H addresses, nothing on air.
"""
import os
import time
import unittest

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import parse_fwd_paths
from bbs.bbs_net_data import parse_r_line
from db_fixtures import make_memory_db, make_mysql_db

OPEN = bool(os.environ.get('POPT_FUNK_TW_RLINES_OPEN'))
WHY = 'TW-RLINES (DEV-BBS, JAGD_R_ZEILEN_R79): red until fixed; POPT_FUNK_TW_RLINES_OPEN=1 runs it'

FBB = 'R:261227/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Salzwedel] $:18122-MD2BBS'
BPQ = 'R:261227/1112Z 2620@MD3BPQ.#KEH.BAY.DEU.EU BPQK6.0.23'
BCM = 'R:261227/2210z @:MD4BCM.#E.W.DLNET.DEU.EU [E|JO31MK] obcm1.07b5 LT:007'
DPB = 'R:261227/0520Z @:MD5DPB.#HH.DEU.EU [DPBox 6.00] LT:010'
POPT = 'R:261227/0520Z @:MD6POP.#NRW.DEU.EU #:000003 $:000003MD6POP'


def addr(lines):
    return [p[0] for p in parse_fwd_paths(lines)]


class ParseForms(unittest.TestCase):
    """ the common forms: the address after @ (or @:) of each R: line, newest first """

    def test_common_forms(self):
        self.assertEqual(addr([FBB, BPQ, BCM, DPB, POPT]),
                         ['MD2BBS.#SAW.SAA.DEU.EU', 'MD3BPQ.#KEH.BAY.DEU.EU', 'MD4BCM.#E.W.DLNET.DEU.EU',
                          'MD5DPB.#HH.DEU.EU', 'MD6POP.#NRW.DEU.EU'])

    def test_without_z_and_without_at(self):
        self.assertEqual(addr(['R:261227/1739 @:MD2BBS.#SAW.SAA.DEU.EU #:1']), ['MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual(addr(['R:261227/1739Z MD2BBS #:1']), [], 'no @: no hop')

    def test_old_and_new_parser_agree_on_common_forms(self):
        for line in (FBB, BPQ, BCM, DPB, POPT):
            new = parse_r_line(line)
            self.assertEqual(addr([line])[0].upper(), new[1], line)


@unittest.skipUnless(OPEN, WHY)
class ParseFindings(unittest.TestCase):
    """ red on ec833a820 (findings R1-R4) """

    def test_r1_at_in_a_later_field(self):
        """ R1: the address is the LAST '@' of the line - an '@' in the comment or the BID field wins """
        line = 'R:261227/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [ops@example.net] $:18122-MD2BBS'
        self.assertEqual(addr([line]), ['MD2BBS.#SAW.SAA.DEU.EU'])
        bpq = 'R:261227/1112Z 2620@MD3BPQ.#KEH.BAY.DEU.EU BPQK6.0.23 sysop@MD9XYZ'
        self.assertEqual(addr([bpq]), ['MD3BPQ.#KEH.BAY.DEU.EU'])

    def test_r2_lower_case_kept(self):
        """ R2: a lower-case 'r:' line is not seen at all ("R:" in line); a lower-case address is kept as it came """
        self.assertEqual(addr(['r:261227/1739z @:MD2BBS.#SAW.SAA.DEU.EU #:1']), ['MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual(addr(['R:261227/1739Z @:md2bbs.#saw.saa.deu.eu #:1']), ['MD2BBS.#SAW.SAA.DEU.EU'])

    def test_r3_only_lines_starting_with_r(self):
        """ R3: any header line holding 'R:' and '@' counts (bbs_forward.md 3.15: R: in column 1 only) """
        self.assertEqual(addr(['X-Info: R: relayed @:MD9BAD.#XX.DEU.EU', FBB]), ['MD2BBS.#SAW.SAA.DEU.EU'])

    def test_r4_empty_or_broken_address(self):
        """ R4: '@:' with nothing, or no call before the dot, still makes a hop (an empty destBBS row) """
        self.assertEqual(addr(['R:261227/1739Z @: #:1', 'R:261227/1739Z @:.#SAW.DEU.EU #:1', FBB]),
                         ['MD2BBS.#SAW.SAA.DEU.EU'])


def rows(db, table):
    return db._send_query(f'SELECT * FROM {table};') or []


def learn(db, lines):
    path = parse_fwd_paths(lines)
    db._fwd_paths_insert(path)
    db._fwd_path_node_insert(path)
    return path


class Store(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_dest_from_hops(self):
        """ newest R: line = the partner that sent it (fromBBS), the lowest = origin (destBBS), hops = lines """
        learn(self.db, [FBB, DPB, BCM])
        (row,) = self.db.bbs_get_fwdPaths_lowHop('MD4BCM')
        self.assertEqual(row[0], 'MD2BBS')
        self.assertEqual(row[1], 3)
        self.assertEqual(row[2], 'MD2BBS>MD5DPB>MD4BCM')

    def test_duplicate_path_one_row(self):
        for _ in range(5):
            learn(self.db, [FBB, DPB])
        self.assertEqual(len(rows(self.db, 'fwdPaths')), 1)
        self.assertEqual(len(rows(self.db, 'fwdNodes')), 2)

    def test_low_hop_first(self):
        learn(self.db, [FBB, DPB, BCM])
        learn(self.db, [BPQ, BCM])
        got = self.db.bbs_get_fwdPaths_lowHop('MD4BCM')
        self.assertEqual([(r[0], r[1]) for r in got], [('MD3BPQ', 2), ('MD2BBS', 3)])

    def test_growth_x50(self):
        """ the table grows with every new way (no limit, no decay: known, sketch E3/E5) - measured, not judged """
        t = time.perf_counter()
        n = 0
        for i in range(50):
            for j in range(20):
                learn(self.db, [f'R:261227/1739Z @:MD2{i:03d}.#A{j:02d}.DEU.EU #:1', DPB, BCM])
                n += 1
        took = time.perf_counter() - t
        count = len(rows(self.db, 'fwdPaths'))
        self.assertEqual(count, 50, 'path key holds calls only: one row per neighbour chain')
        t = time.perf_counter()
        self.db.bbs_get_fwdPaths_lowHop('MD4BCM')
        print(f'\nTW-RLINES growth: {n} mails, {count} paths, insert {took * 1000 / n:.2f} ms/mail, '
              f'lookup {(time.perf_counter() - t) * 1000:.1f} ms')


@unittest.skipUnless(OPEN, WHY)
class StoreFindings(unittest.TestCase):
    """ red on ec833a820 (findings R5-R9) """

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def regions(self, address):
        learn(self.db, [f'R:261227/1739Z @:{address} #:1'])
        row = [r for r in rows(self.db, 'fwdNodes') if r[0] == address.split('.')[0].upper()]
        self.assertTrue(row, address)
        return list(row[0][2:8])

    def test_r5_short_address_call_in_a_region(self):
        """ R5: with one region after the call ('MD7BBS.EU') the call itself lands in destR6 """
        self.assertNotIn('MD7BBS', self.regions('MD7BBS.EU'))

    def test_r6_most_current_by_r_time_not_by_arrival(self):
        """ R6: lastUpdate is the arrival time, not the time of the R: line: an old mail (late, re-sent, a day of
            backlog) arriving last makes its old way the 'most current' (code: TODO get Time from Header) """
        learn(self.db, ['R:261227/1739Z @:MD2BBS.#SAW.DEU.EU #:1', 'R:261227/1000Z @:MD4BCM.#E.DEU.EU #:1'])
        time.sleep(1.1)
        learn(self.db, ['R:240101/0900Z @:MD3BPQ.#KEH.DEU.EU #:1', 'R:240101/0800Z @:MD4BCM.#E.DEU.EU #:1'])
        got = self.db.bbs_get_fwdPaths_mostCurrent('MD4BCM')
        self.assertEqual(got[0][0], 'MD2BBS', 'the way seen in a 2026 mail beats one from a 2024 mail')

    def test_r7_double_stamp_counts_one_hop(self):
        """ R7: a box that stamps twice in a row (re-forward) counts twice: hops and path inflated, a second row
            for the same way (bbs_net_data.hops_from_lines counts it once) """
        learn(self.db, [FBB, FBB, DPB])
        learn(self.db, [FBB, DPB])
        got = self.db.bbs_get_fwdPaths_lowHop('MD5DPB')
        self.assertEqual([(r[0], r[1]) for r in got], [('MD2BBS', 2)])

    def test_r8_case_variants_one_box(self):
        """ R8: the same box in lower case is a second node and a second way; lowHop(upper) misses it """
        learn(self.db, [FBB, DPB])
        learn(self.db, ['R:261227/1739Z @:md2bbs.#saw.saa.deu.eu #:1', 'R:261227/0520Z @:md5dpb.#hh.deu.eu #:1'])
        self.assertEqual(len(rows(self.db, 'fwdPaths')), 1)
        self.assertEqual(sorted(r[0] for r in rows(self.db, 'fwdNodes')), ['MD2BBS', 'MD5DPB'])

    def test_r9_values_fit_the_mysql_columns(self):
        """ R9: no bound before the insert: the MySQL columns (node 10, Address 30, destR 10, path 300, hops
            TINYINT) refuse or cut long values (strict mode: the row is lost, the result is not checked) """
        db, fake = make_mysql_db(self)
        long_addr = 'MD2BBS.#SAWXYZABCDEF.SAALEKREIS.DEUTSCHLAND.EUROPA'
        lines = [f'R:261227/{i % 24:02d}00Z @:MD{2 + i % 7}B{i:02d}.#A.DEU.EU #:1' for i in range(140)]
        for path in (parse_fwd_paths([f'R:261227/1739Z @:{long_addr} #:1']), parse_fwd_paths(lines)):
            db._fwd_paths_insert(path)
            db._fwd_path_node_insert(path)
        limits = {'fwdPaths': (300, 30, 30, 127), 'fwdNodes': (10, 30)}
        for query, data in fake.queries:
            if not data:
                continue
            if 'fwdPaths' in query:
                self.assertLessEqual(len(data[0]), limits['fwdPaths'][0], 'path')
                self.assertLessEqual(int(data[3]), limits['fwdPaths'][3], 'hops TINYINT')
                self.assertTrue(all(len(str(v)) <= 10 for v in data[4:10]), f'destR: {data[4:10]}')
            elif 'fwdNodes' in query:
                self.assertLessEqual(len(data[0]), 10, f'node {data[0]!r}')
                self.assertLessEqual(len(data[1]), 30, f'Address {data[1]!r}')
                self.assertTrue(all(len(str(v)) <= 10 for v in data[2:8]), f'destR: {data[2:8]}')


if __name__ == '__main__':
    unittest.main()
