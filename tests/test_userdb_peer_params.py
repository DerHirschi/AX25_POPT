""" UserDB/peer_params.py: record, merge, confidence, read API (AX25_GEGENSTATION_PARAMETER.md 2, 4, 6, 7) """
import json
import unittest

from UserDB import peer_params as pp

DAY = 86400
NOW = 1_800_000_000


def link_rec(call='MD2XYZ', port=0, links=1, now=NOW, **samples):
    """ record of `links` new links; samples: param=[(value, link), ...] or [(value, link, weight)] """
    rec = pp.empty_record(call, port, now=now)
    rec['links'] = links
    for param, items in samples.items():
        for i, item in enumerate(items):
            weight = item[2] if len(item) > 2 else 1.0
            rec['samples'][param].append([item[0], weight, now - len(items) + i, item[1]])
    return rec


class FakeDB:
    def __init__(self):
        self.rows = {}
        self.puts = 0

    def peer_params_get(self, call, port=None):
        return [dict(r) for (c, p), r in self.rows.items() if c == call and (port is None or p == port)]

    def peer_params_put(self, rows, max_rows=None):
        self.puts += 1
        self.max_rows = max_rows
        for r in rows:
            self.rows[(r['callsign'], r['port_id'])] = dict(r)
        return len(rows)

    def peer_params_delete(self, call, port=None):
        keys = [k for k in self.rows if k[0] == call and (port is None or k[1] == port)]
        for k in keys:
            del self.rows[k]
        return len(keys)


class TestRecord(unittest.TestCase):
    def test_empty_and_normalize(self):
        rec = pp.normalize(pp.empty_record('md2xyz-3', 2, now=NOW))
        self.assertEqual(('MD2XYZ-3', 2, 0), (rec['call'], rec['port'], rec['links']))
        self.assertEqual(set(pp.PARAMS), set(rec['samples']))

    def test_unknown_version_or_no_call_ignored(self):
        rec = pp.empty_record('MD2XYZ', 0)
        rec['ver'] = 2
        self.assertIsNone(pp.normalize(rec))
        self.assertIsNone(pp.normalize({'ver': 1}))
        self.assertIsNone(pp.normalize('x'))

    def test_ranges_drop_samples(self):
        rec = link_rec(t1=[(0.2, 0), (4, 0), (301, 0)], t3=[(5, 0), (180, 0)], resp=[(0, 0), (31, 0)],
                       n2=[(0, 0), (10, 0), (51, 0)])
        rec = pp.normalize(rec)
        self.assertEqual([4.0], [s[0] for s in rec['samples']['t1']])
        self.assertEqual([180.0], [s[0] for s in rec['samples']['t3']])
        self.assertEqual([0.0], [s[0] for s in rec['samples']['resp']])
        self.assertEqual([10.0], [s[0] for s in rec['samples']['n2']])

    def test_broken_samples_and_nan(self):
        rec = link_rec(t1=[(4, 0)])
        rec['samples']['t1'] += [None, [1], ['x', 1, NOW, 0], [float('nan'), 1, NOW, 0], [True, 1, NOW, 0]]
        self.assertEqual(1, len(pp.normalize(rec)['samples']['t1']))

    def test_bounds_ranges(self):
        rec = link_rec()
        rec.update(paclen_min=5000, maxframe_min=9, modulo=8)
        rec = pp.normalize(rec)
        self.assertIsNone(rec['paclen_min'])
        self.assertIsNone(rec['maxframe_min'])
        rec2 = link_rec()
        rec2.update(paclen_min=236, maxframe_min=9, modulo=128)
        rec2 = pp.normalize(rec2)
        self.assertEqual((236, 9), (rec2['paclen_min'], rec2['maxframe_min']))

    def test_sw_cut(self):
        rec = link_rec()
        rec['sw'] = 'X' * 60
        self.assertEqual(pp.SW_MAX, len(pp.normalize(rec)['sw']))


class TestMerge(unittest.TestCase):
    def test_links_shifted_and_ring(self):
        old = link_rec(links=2, now=NOW - 100, t1=[(4, 0), (4, 1)])
        new = link_rec(links=1, now=NOW, t1=[(4, 0)])
        merged = pp.merge_records(old, new)
        self.assertEqual(3, merged['links'])
        self.assertEqual([0, 1, 2], [s[3] for s in merged['samples']['t1']])
        self.assertEqual(NOW - 100, merged['first_seen'])
        self.assertEqual(NOW, merged['last_seen'])

    def test_ring_keeps_newest_32(self):
        old = link_rec(links=1, now=NOW - 1000, t3=[(100 + i, 0) for i in range(30)])
        new = link_rec(links=1, now=NOW, t3=[(500 + i, 0) for i in range(10)])
        merged = pp.merge_records(old, new)
        values = [s[0] for s in merged['samples']['t3']]
        self.assertEqual(pp.RING_LEN, len(values))
        self.assertEqual(509.0, values[-1])
        self.assertNotIn(100.0, values)

    def test_bounds_max_and_new_wins(self):
        old = link_rec()
        old.update(paclen_min=236, maxframe_min=4, modulo=8, dama=False, sw='OLD', xid={'n2': 10})
        new = link_rec()
        new.update(paclen_min=128, maxframe_min=7, sw='', xid={})
        merged = pp.merge_records(old, new)
        self.assertEqual((236, 7, 8, False, 'OLD', {'n2': 10}),
                         (merged['paclen_min'], merged['maxframe_min'], merged['modulo'], merged['dama'],
                          merged['sw'], merged['xid']))
        new2 = link_rec()
        new2.update(modulo=128, dama=True, sw='NEW', xid={'t1_ms': 3000})
        merged = pp.merge_records(merged, new2)
        self.assertEqual((128, True, 'NEW', {'t1_ms': 3000}),
                         (merged['modulo'], merged['dama'], merged['sw'], merged['xid']))

    def test_broken_side(self):
        new = link_rec(t1=[(4, 0)])
        self.assertEqual(1, len(pp.merge_records(None, new)['samples']['t1']))
        self.assertEqual(1, len(pp.merge_records({'ver': 9}, new)['samples']['t1']))
        self.assertIsNone(pp.merge_records(None, None))


class TestConfidence(unittest.TestCase):
    def test_unknown_weak(self):
        self.assertEqual(pp.LEVEL_UNKNOWN, pp.level(link_rec(), 't3', NOW))
        self.assertEqual(pp.LEVEL_WEAK, pp.level(link_rec(t3=[(180, 0), (180, 0)]), 't3', NOW))

    def test_usable_needs_two_links(self):
        one_link = link_rec(t3=[(180, 0)] * 5)
        self.assertEqual(pp.LEVEL_WEAK, pp.level(one_link, 't3', NOW))
        two = link_rec(links=2, t3=[(180, 0), (180, 1), (200, 1)])
        self.assertEqual(pp.LEVEL_USABLE, pp.level(two, 't3', NOW))

    def test_usable_spread(self):
        wide = link_rec(links=2, t3=[(20, 0), (180, 1), (900, 1)])
        self.assertEqual(pp.LEVEL_WEAK, pp.level(wide, 't3', NOW))

    def test_sure(self):
        rec = link_rec(links=3, t1=[(4, i % 3) for i in range(8)])
        self.assertEqual(pp.LEVEL_SURE, pp.level(rec, 't1', NOW))
        rec7 = link_rec(links=3, t1=[(4, i % 3) for i in range(7)])
        self.assertEqual(pp.LEVEL_USABLE, pp.level(rec7, 't1', NOW))

    def test_marked_count_half(self):
        half = link_rec(links=3, t1=[(4, i % 3, 0.5) for i in range(8)])
        self.assertEqual(pp.LEVEL_WEAK, pp.level(half, 't1', NOW))      # all marked
        mixed = link_rec(links=3, t1=[(4, i % 3, 0.5) for i in range(8)] + [(4, 0)] * 3)
        self.assertEqual(7.0, pp.param_stats(mixed, 't1')['n'])  # 8 * 0.5 + 3
        self.assertEqual(pp.LEVEL_USABLE, pp.level(mixed, 't1', NOW))   # n 7 < 8

    def test_ageing(self):
        rec = link_rec(links=3, now=NOW - 181 * DAY, t1=[(4, i % 3) for i in range(8)])
        self.assertEqual(pp.LEVEL_USABLE, pp.level(rec, 't1', NOW))
        weak = link_rec(now=NOW - 400 * DAY, t1=[(4, 0)])
        self.assertEqual(pp.LEVEL_WEAK, pp.level(weak, 't1', NOW))

    def test_xid_wins(self):
        rec = link_rec(t1=[(9, 0)])
        rec['xid'] = {'t1_ms': 3000, 'n1_rx': 256, 'k_rx': 4}
        val = pp.value(rec, 't1', NOW)
        self.assertEqual((3.0, 'xid', pp.LEVEL_SURE, 9.0), (val['value'], val['source'], val['level'],
                                                            val['estimate']))
        rec['paclen_min'] = 128
        val = pp.value(rec, 'paclen_min', NOW)
        self.assertEqual((256, 'xid', False, 128), (val['value'], val['source'], val['lower_bound'],
                                                   val['estimate']))

    def test_adaptive(self):
        rec = link_rec(links=8, t1=[(2, 0), (3, 1), (6, 2), (9, 3), (2, 4), (3, 5), (6, 6), (9, 7)])
        self.assertTrue(pp.t1_adaptive(rec))
        self.assertTrue(pp.value(rec, 't1', NOW)['adaptive'])
        self.assertFalse(pp.t1_adaptive(link_rec(links=8, t1=[(4, i) for i in range(8)])))
        self.assertFalse(pp.t1_adaptive(link_rec(links=7, t1=[(2, 0), (9, 1)] * 3)))

    def test_median_percentiles(self):
        rec = link_rec(links=1, t3=[(v, 0) for v in (100, 200, 300, 400)])
        st = pp.param_stats(rec, 't3')
        self.assertEqual((250.0, 100.0, 400.0, 4), (st['med'], st['lo'], st['hi'], st['count']))

    def test_lower_bound_display(self):
        rec = link_rec()
        rec['maxframe_min'] = 4
        val = pp.value(rec, 'maxframe_min', NOW)
        self.assertEqual((4, True, 'bound'), (val['value'], val['lower_bound'], val['source']))
        rows = pp.display_rows(rec, NOW)
        self.assertEqual(['t1', 'resp', 't3', 'n2', 'maxframe_min', 'paclen_min', 'modulo', 'dama', 'sw',
                          'links', 'first_seen', 'last_seen'], [r['param'] for r in rows])
        self.assertEqual([], pp.display_rows(None))


class TestRows(unittest.TestCase):
    def test_roundtrip(self):
        rec = link_rec(links=2, t1=[(4, 0), (5, 1)], t3=[(180, 1)])
        rec.update(paclen_min=236, maxframe_min=7, modulo=8, dama=True, sw='PoPT-2.1', xid={'n2': 10})
        row = pp.record_to_row(rec)
        self.assertEqual(set(pp.ROW_COLUMNS), set(row))
        self.assertEqual((4.5, 180.0, None, 1), (row['t1_med'], row['t3_med'], row['resp_med'], row['dama']))
        json.loads(row['data'])
        back = pp.row_to_record(row)
        self.assertEqual(pp.normalize(rec), back)

    def test_broken_rows(self):
        row = pp.record_to_row(link_rec())
        self.assertIsNone(pp.row_to_record(dict(row, data='{x')))
        self.assertIsNone(pp.row_to_record(dict(row, data='[]')))
        self.assertIsNone(pp.row_to_record(dict(row, ver=2)))
        self.assertIsNone(pp.row_to_record(None))
        self.assertIsNone(pp.record_to_row({'ver': 2}))

    def test_no_qso_text_fields(self):
        row = pp.record_to_row(dict(link_rec(), text='hello', info=b'x'))
        self.assertNotIn('hello', json.dumps(row))


class TestStore(unittest.TestCase):
    def test_put_link_merges(self):
        db = FakeDB()
        store = pp.PeerParamsStore(db)
        self.assertTrue(store.available())
        for i in range(3):
            store.put_link(link_rec(now=NOW + i, t3=[(180, 0)]))
        rec = store.get('MD2XYZ', 0)
        self.assertEqual((3, 3), (rec['links'], len(rec['samples']['t3'])))
        self.assertEqual(180.0, store.courtesy_t3('md2xyz', 0, NOW))
        self.assertIsNone(store.courtesy_t3('MD2XYZ', 1, NOW))

    def test_courtesy_needs_usable(self):
        store = pp.PeerParamsStore(FakeDB())
        store.put_link(link_rec(t3=[(180, 0), (180, 0)]))
        self.assertIsNone(store.courtesy_t3('MD2XYZ', 0, NOW))

    def test_ports_and_delete(self):
        db = FakeDB()
        store = pp.PeerParamsStore(db)
        store.put_link(link_rec(port=0, now=NOW - 10))
        store.put_link(link_rec(port=3, now=NOW))
        self.assertEqual([3, 0], [r['port'] for r in store.get_all_ports('MD2XYZ')])
        self.assertEqual(1, store.delete('MD2XYZ', 3))
        self.assertEqual([0], [r['port'] for r in store.get_all_ports('MD2XYZ')])

    def test_broken_row_rebuilt(self):
        db = FakeDB()
        db.rows[('MD2XYZ', 0)] = {'callsign': 'MD2XYZ', 'port_id': 0, 'ver': 1, 'data': '{broken'}
        store = pp.PeerParamsStore(db)
        self.assertIsNone(store.get('MD2XYZ', 0))
        store.put_link(link_rec(t1=[(4, 0)]))
        self.assertEqual(1, store.get('MD2XYZ', 0)['links'])

    def test_no_db_and_db_error(self):
        store = pp.PeerParamsStore(None)
        self.assertFalse(store.available())
        self.assertIsNone(store.get('MD2XYZ', 0))
        self.assertIsNone(store.put_link(link_rec()))
        self.assertIsNone(store.courtesy_t3('MD2XYZ', 0))

        class Broken(FakeDB):
            def peer_params_get(self, call, port=None):
                raise RuntimeError('db gone')
        with _quiet():
            self.assertIsNone(pp.PeerParamsStore(Broken()).get('MD2XYZ', 0))


class FakeDBUpdate(FakeDB):
    """ DEV-DB peer_params_update: read and write in one transaction (here: one lock) """

    def __init__(self):
        super().__init__()
        import threading
        self.lock = threading.Lock()
        self.updates = 0

    def peer_params_update(self, call, port, fn, max_rows=None):
        self.max_rows = max_rows
        with self.lock:
            old = self.rows.get((call, port))
            row = fn(dict(old) if old else None)
            self.rows[(row['callsign'], row['port_id'])] = dict(row)
            self.updates += 1
            return 1


class TestPartsAndUpdate(unittest.TestCase):
    def test_next_part_keeps_bounds_no_samples(self):
        rec = link_rec(t3=[(180, 0)])
        rec.update(paclen_min=236, maxframe_min=4, modulo=8, dama=True, sw='PoPT', xid={'n2': 10})
        part = pp.next_part(rec)
        self.assertEqual((0, 236, 4, 8, True, 'PoPT', {'n2': 10}),
                         (part['links'], part['paclen_min'], part['maxframe_min'], part['modulo'], part['dama'],
                          part['sw'], part['xid']))
        self.assertEqual([], part['samples']['t3'])
        self.assertIsNone(pp.next_part({'ver': 3}))

    def test_part_does_not_count_a_link_twice(self):
        store = pp.PeerParamsStore(FakeDB())
        first = link_rec(links=1, now=NOW - 600, t3=[(180, 0)])
        store.put_link(link_rec(links=1, now=NOW - 5000, t3=[(170, 0)]))     # an older link
        store.put_link(first)
        part = pp.next_part(first)
        part['samples']['t3'].append([190.0, 1.0, NOW, 0])
        rec = store.put_link(part)
        self.assertEqual(2, rec['links'])
        self.assertEqual([0, 1, 1], [s[3] for s in rec['samples']['t3']])

    def test_put_link_uses_update(self):
        db = FakeDBUpdate()
        store = pp.PeerParamsStore(db)
        store.put_link(link_rec(t3=[(180, 0)]))
        rec = store.put_link(link_rec(now=NOW + 1, t3=[(181, 0)]))
        self.assertEqual((2, 2, 0), (rec['links'], db.updates, db.puts))
        self.assertEqual(rec, store.get('MD2XYZ', 0))

    def test_parallel_links_lose_nothing(self):
        import threading
        db = FakeDBUpdate()
        store = pp.PeerParamsStore(db)

        def worker(k):
            for i in range(50):
                store.put_link(link_rec(now=NOW + i, t3=[(100 + k, 0)]))
        threads = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(200, store.get('MD2XYZ', 0)['links'])

    def test_update_db_error(self):
        class Broken(FakeDBUpdate):
            def peer_params_update(self, call, port, fn, max_rows=None):
                raise ValueError('too long')
        with _quiet():
            self.assertIsNone(pp.PeerParamsStore(Broken()).put_link(link_rec(t3=[(180, 0)])))


class TestMaxRows(unittest.TestCase):
    """ KOORDINATION>USERDB-23: setting peer_params_max is handed to the DB as max_rows """

    def test_int_and_callable(self):
        for db in (FakeDB(), FakeDBUpdate()):
            pp.PeerParamsStore(db, max_rows=200).put_link(link_rec(t3=[(180, 0)]))
            self.assertEqual(200, db.max_rows)
            setting = {'peer_params_max': 300}
            pp.PeerParamsStore(db, max_rows=lambda: setting['peer_params_max']).put_link(link_rec())
            self.assertEqual(300, db.max_rows)

    def test_none_or_bad_means_db_default(self):
        for value in (None, 0, -5, 'x', lambda: None):
            db = FakeDBUpdate()
            db.max_rows = 'unset'
            pp.PeerParamsStore(db, max_rows=value).put_link(link_rec())
            self.assertIsNone(db.max_rows, value)       # no keyword: the DB default applies

        def broken():
            raise KeyError('peer_params_max')
        db = FakeDBUpdate()
        with _quiet():
            self.assertIsNotNone(pp.PeerParamsStore(db, max_rows=broken).put_link(link_rec()))
        self.assertIsNone(db.max_rows)


class _quiet:
    def __enter__(self):
        from unittest import mock
        self._p = mock.patch.object(pp.logger, 'warning')
        self._p.start()

    def __exit__(self, *a):
        self._p.stop()


if __name__ == '__main__':
    unittest.main()
