"""
R75 (Testwache TW-P147-4): the big APRS tables come in pages of at most PAGE_BYTES (ax25aprs/aprs_ui_port.py) and the
windows load them page by page (gui/aprs/aprs_pages.py, aprs_ui.all_pages, aprs_kept.KeptAnswers).
- every page fits, all pages together are the whole table at x1/x10/x20/x50 (local);
- {name: [...]} answers: offset over both lists, nothing lost or doubled at the seam;
- tracer_rows takes the alarm marks only of the rows it sent;
- KeptAnswers asks the pages one after the other, the value is replaced only after the last one;
- over the line (real GuiListener, remote admin): all pages arrive, the client stays connected.
Calls MD<n>xxx, 10.0.x.x, 127.0.0.1.
"""
import cli  # noqa: F401
import time
import unittest
from types import SimpleNamespace

import ax25aprs.aprs_ui_port as ap
import tw_bloat_p147 as bl
from cfg.constant import APRS_MAX_BUFFER
from gui.aprs import aprs_pages
from gui.aprs.aprs_kept import KeptAnswers
from test_tw_load_mh_p147 import LIMIT, _Net, ask

TABLES = {'aprs.rx_buffer': lambda a: len(a.ais_rx_buff),
          'aprs.mon_tables': lambda a: len(a._nodes) + len(a._objs),
          'aprs.msg_pool': lambda a: len(a._msgs['message']) + len(a._msgs['bulletin']),
          'aprs.tracer_rows': lambda a: len(a._traces)}


def core_of(factor):
    ais = bl.AisStub(nodes=bl.BASE['aprs_nodes'] * factor, objects=bl.BASE['aprs_objects'] * factor,
                     msgs=bl.BASE['aprs_msgs'] * factor, buffer=APRS_MAX_BUFFER)
    return SimpleNamespace(get_aprs_ais=lambda: ais), ais


def keys(name, table):
    """ one key per entry, to find doubles and gaps """
    if name == 'aprs.tracer_rows':
        return [r['call'] for r in table]
    if isinstance(table, dict):
        return [(k, e.get('object_name') or e.get('message_text') or e.get('from')) for k, v in table.items()
                for e in v]
    return [e['raw'] for e in table]


class Pages(unittest.TestCase):
    def test_all_pages_are_the_whole_table(self):
        for factor in bl.FACTORS:
            core, ais = core_of(factor)
            for name, total in TABLES.items():
                with self.subTest(factor=factor, name=name):
                    sizes = []

                    def page(n, **kw):
                        value = ask(core, n, **kw)
                        sizes.append(bl.wire_size(value))
                        return value
                    got = aprs_pages.collect(page, name)
                    self.assertLessEqual(max(sizes), LIMIT)
                    self.assertLessEqual(max(sizes), ap.PAGE_BYTES + 1024)
                    k = keys(name, got)
                    self.assertEqual(len(k), total(ais))
                    self.assertEqual(len(set(k)), len(k), 'an entry twice')

    def test_parts_seam(self):
        parts = {'a': list(range(5)), 'b': list(range(100, 103))}
        self.assertEqual(ap._page_parts(parts, 4), {'a': [4], 'b': [100, 101, 102]})
        self.assertEqual(ap._page_parts(parts, 6), {'a': [], 'b': [101, 102]})
        self.assertEqual(ap._page_parts(parts, 8), {'a': [], 'b': []})
        with self.assertRaises(ValueError):
            ap._page_parts(parts, -1)

    def test_one_big_entry_still_comes(self):
        big = 'x' * (ap.PAGE_BYTES + 10)
        self.assertEqual(ap._page([big, 'y'], 0), [big])
        self.assertEqual(ap._page([big, 'y'], 1), ['y'])

    def test_without_aprs_as_before(self):
        core = SimpleNamespace(get_aprs_ais=lambda: None)
        self.assertIsNone(ask(core, 'aprs.rx_buffer'))
        self.assertEqual(ask(core, 'aprs.mon_tables'), {'nodes': [], 'objects': []})
        self.assertEqual(ask(core, 'aprs.msg_pool'), {'message': [], 'bulletin': []})
        self.assertEqual(ask(core, 'aprs.tracer_rows'), [])
        self.assertIsNone(aprs_pages.collect(lambda n, **kw: ask(core, n, **kw), 'aprs.rx_buffer'))

    def test_tracer_alarm_taken_only_for_sent_rows(self):
        core, ais = core_of(20)
        for packs in ais._traces.values():
            packs[-1]['tr_alarm'] = True
        first = ask(core, 'aprs.tracer_rows')
        self.assertTrue(all(r['alarm'] for r in first))
        left = sum(1 for p in ais._traces.values() if p[-1]['tr_alarm'])
        self.assertEqual(left, len(ais._traces) - len(first))
        rest = ask(core, 'aprs.tracer_rows', offset=len(first))
        self.assertTrue(rest and all(r['alarm'] for r in rest))

    def test_traces_snapshot_keeps_the_newest(self):
        core, ais = core_of(50)
        rows = ap._traces(core)
        self.assertLessEqual(bl.wire_size(rows), LIMIT)
        newest = max(ap._epoch(p[-1]['rx_time']) for p in ais._traces.values())
        self.assertEqual(rows[0]['rx_time'], newest)


class Kept(unittest.TestCase):
    def setUp(self):
        self.pending = []
        self.kept = KeptAnswers(self.fail_sync, self.ask_async, lambda t: None, clock=lambda: 0.0)
        self.table = list(range(25))

    def fail_sync(self, name, **args):
        raise AssertionError('no waiting ask')

    def ask_async(self, name, args, done):
        self.pending.append((args, done))
        return len(self.pending)

    def answer(self, ok=True):
        args, done = self.pending.pop(0)
        off = args['offset']
        done(ok, '' if ok else 'gone', self.table[off:off + 10] if ok else None)

    def test_pages_one_after_the_other(self):
        redraws = []
        self.assertIsNone(self.kept.get('aprs.tracer_rows', None, lambda: redraws.append(1)))
        for _ in range(3):
            self.answer()
            self.assertEqual(redraws, [], 'no value before the last page')
        self.assertEqual(self.pending[0][0]['offset'], 25)
        self.answer()                       # the empty last page
        self.assertEqual(redraws, [1])
        self.assertFalse(self.pending)
        self.assertEqual(self.kept.get('aprs.tracer_rows', None), self.table)

    def test_failed_page_keeps_last_value(self):
        self.kept.get('aprs.tracer_rows')
        for _ in range(4):
            self.answer()
        self.table = list(range(100, 130))
        self.assertEqual(self.kept.get('aprs.tracer_rows'), list(range(25)))
        self.answer()
        self.answer(ok=False)
        self.assertEqual(self.kept.get('aprs.tracer_rows'), list(range(25)))

    def test_sync_way_collects_pages(self):
        table = list(range(25))
        kept = KeptAnswers(lambda name, offset=0: table[offset:offset + 10])
        self.assertEqual(kept.get('aprs.msg_pool'), table)


class OverTheLine(_Net):
    def test_all_pages_arrive_remote_admin(self):
        core, ais = core_of(1)
        self.env.core.get_aprs_ais = core.get_aprs_ais
        c = self.client()
        for name, total in TABLES.items():
            with self.subTest(name=name):
                t = time.perf_counter()
                got = aprs_pages.collect(lambda n, **kw: c.query(n, **kw), name)
                dt = time.perf_counter() - t
                print('R75', name, 'x1 over the line', f'{dt:.2f} s')
                self.assertEqual(len(keys(name, got)), total(ais))
                self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
