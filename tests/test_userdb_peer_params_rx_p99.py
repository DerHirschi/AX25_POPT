"""
PRIO 99 (doc/protokolle/DW_EMPFANGSGUETE.md 5, DEV-Direwolf): the peer parameter record carries the reception
quality of a station as further sample lists - rx_level (audio level 0-999) and rx_fec (0 = AX.25, 1 = FX.25).
They come as part records (links 0, rx_part), also for stations heard only in UI frames. Derived values
(median, FX.25 share) are computed, never stored; the table is unchanged (the lists live in `data`), the record
version stays 1. A row written by 2.127.88 reads unchanged and gains the lists on the next write; 2.127.88
reads a new row (its normalize drops the new lists).
Example values only (calls MD1xxx).
"""
import json
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from db_fixtures import make_memory_db
from UserDB import peer_params as pp
from UserDB.peer_params import PeerParamsStore

T0 = 1_766_000_000
# a row as record_to_row of 2.127.88 (62cff4a49) wrote it
ROW_88 = {'callsign': 'MD1ABC-2', 'port_id': 3, 'ver': 1, 'first_seen': T0, 'last_seen': T0, 'links': 2,
          'maxframe_min': None, 'paclen_min': 128, 'modulo': 8, 'dama': None, 'sw': 'TNN', 't1_med': 3.75,
          'resp_med': None, 't3_med': None, 'n2_med': 10.0,
          'data': '{"samples":{"t1":[[3.5,1.0,1766000000,0],[4.0,1.0,1766000600,1]],"resp":[],"t3":[],'
                  '"n2":[[10.0,1.0,1766000600,1]]},"xid":{}}'}


class TestRxPart(unittest.TestCase):

    def test_part_record(self):
        rec = pp.rx_part('md1abc-2', 3, rx_level=[(T0, 50), (T0 + 60, 70)], rx_fec=[(T0, 0), (T0 + 60, 1)])
        self.assertEqual((rec['call'], rec['port'], rec['links'], rec['ver']), ('MD1ABC-2', 3, 0, 1))
        self.assertEqual(rec['samples']['rx_level'], [[50, 1.0, T0, 0], [70, 1.0, T0 + 60, 0]])
        self.assertEqual((rec['first_seen'], rec['last_seen']), (T0, T0 + 60))
        self.assertEqual(rec['samples']['t1'], [])

    def test_bad_samples_dropped(self):
        rec = pp.rx_part('MD1ABC', 1, rx_level=[(T0, -1), (T0, 1000), (T0, 'x'), (T0, 12.5), (T0, True), (T0, 999)],
                         rx_fec=[(T0, None), (T0, 2), (T0, 1)])
        self.assertEqual([s[0] for s in rec['samples']['rx_level']], [999])
        self.assertEqual([s[0] for s in rec['samples']['rx_fec']], [1])

    def test_nothing_left(self):
        self.assertIsNone(pp.rx_part('MD1ABC', 1, rx_fec=[(T0, None)]))
        self.assertIsNone(pp.rx_part('', 1, rx_level=[(T0, 5)]))

    def test_ring(self):
        rec = pp.rx_part('MD1ABC', 1, rx_level=[(T0 + i * 60, i) for i in range(pp.RING_LEN + 5)])
        self.assertEqual(len(rec['samples']['rx_level']), pp.RING_LEN)
        self.assertEqual(rec['samples']['rx_level'][0][0], 5)

    def test_derived(self):
        rec = pp.rx_part('MD1ABC', 1, rx_level=[(T0, 10), (T0 + 60, 20), (T0 + 120, 30)],
                         rx_fec=[(T0, 1), (T0 + 60, 1), (T0 + 120, 0), (T0 + 180, 1)])
        st = pp.rx_stats(rec)
        self.assertEqual((st['rx_level']['med'], st['rx_level']['count'], st['rx_fec_n']), (20, 3, 4))
        self.assertAlmostEqual(st['rx_fec_share'], 0.75)
        self.assertEqual(pp.rx_stats(pp.empty_record('MD1ABC', 1)),
                         {'rx_level': None, 'rx_fec_share': None, 'rx_fec_n': 0})

    def test_derived_never_stored(self):
        row = pp.record_to_row(pp.rx_part('MD1ABC', 1, rx_level=[(T0, 10)], rx_fec=[(T0, 1)]))
        self.assertEqual(set(row), set(pp.ROW_COLUMNS))                    # no new column
        self.assertEqual(set(json.loads(row['data'])), {'samples', 'xid'})
        self.assertNotIn('share', row['data'])
        self.assertNotIn('med', row['data'])


class TestMerge(unittest.TestCase):

    def test_ui_station_gets_a_record(self):
        merged = pp.merge_records(None, pp.rx_part('MD1ABC', 1, rx_level=[(T0, 40)]))
        self.assertEqual((merged['links'], merged['samples']['rx_level'][0][0]), (0, 40))

    def test_part_after_links_keeps_count(self):
        old = pp.row_to_record(ROW_88)
        merged = pp.merge_records(old, pp.rx_part('MD1ABC-2', 3, rx_level=[(T0 + 900, 300)]))
        self.assertEqual(merged['links'], 2)                               # a part never counts a link
        self.assertEqual(merged['samples']['rx_level'], [[300, 1.0, T0 + 900, 1]])
        self.assertEqual(merged['samples']['t1'], old['samples']['t1'])
        self.assertEqual(merged['last_seen'], T0 + 900)

    def test_link_record_keeps_rx(self):
        stored = pp.merge_records(None, pp.rx_part('MD1ABC', 1, rx_fec=[(T0, 1)]))
        link = pp.empty_record('MD1ABC', 1, now=T0 + 60)
        link['links'] = 1
        link['samples']['t1'] = [[4.0, 1.0, T0 + 60, 0]]
        merged = pp.merge_records(stored, link)
        self.assertEqual((merged['links'], len(merged['samples']['rx_fec']), len(merged['samples']['t1'])), (1, 1, 1))


class TestUpgrade(unittest.TestCase):
    """ 2.127.88 -> now, over the real SQLite table """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.store = PeerParamsStore(self.db)

    def test_row_of_88_reads_and_gains_rx(self):
        self.assertEqual(self.db.peer_params_put([dict(ROW_88)]), 1)
        rec = self.store.get('MD1ABC-2', 3)
        self.assertEqual((rec['links'], len(rec['samples']['t1']), rec['samples']['rx_level']), (2, 2, []))
        self.assertEqual(pp.value(rec, 't1')['estimate'], 3.75)
        merged = self.store.put_link(pp.rx_part('MD1ABC-2', 3, rx_level=[(T0 + 900, 120)], rx_fec=[(T0 + 900, 1)]))
        self.assertIsNotNone(merged)
        again = self.store.get('MD1ABC-2', 3)
        self.assertEqual((again['links'], again['samples']['t1'], again['samples']['rx_level']),
                         (2, rec['samples']['t1'], [[120, 1.0, T0 + 900, 1]]))
        self.assertEqual(pp.rx_stats(again)['rx_fec_share'], 1.0)
        row = self.db.peer_params_get('MD1ABC-2', 3)[0]
        self.assertEqual((row['ver'], row['t1_med']), (1, 3.75))

    def test_new_row_readable_by_88(self):
        """ the reader of 2.127.88 (version 1, PARAMS only): what it keeps of a new row """
        self.store.put_link(pp.rx_part('MD1ABC', 1, rx_level=[(T0, 10)]))
        row = self.db.peer_params_get('MD1ABC', 1)[0]
        data = json.loads(row['data'])
        self.assertEqual(row['ver'], 1)
        self.assertEqual(set(pp.PARAMS) | {'rx_level', 'rx_fec'}, set(data['samples']))   # old keys all there


if __name__ == '__main__':
    unittest.main()
