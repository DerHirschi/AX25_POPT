"""Replay of the anonymised AXIP capture (the anonymised findings report of the coordination, findings B1, B5, B6, B7)
through the route audit findings (core/statistics/route_findings.py) and the window with a stand-in provider.
Two stages: the extract tests/replay_axip_anon_excerpt.jsonl.gz always runs; the full corpus runs when
POPT_TEST_CORPUS names it (file or folder), else it is skipped. Expected values are the published, aggregated
numbers of the findings report (calls already replaced there)."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics import route_findings as rf
from tests.route_findings_corpus import ENV, EXCERPT, analyse, corpus_path
from tests.stats_facade_fake import stats_facade

ME = 'MD001Q'           # the observed node of the corpus
_RESULTS = {}


def result(path):
    if path not in _RESULTS:
        _RESULTS[path] = analyse(path, ME)
    return _RESULTS[path]


class _Checks:
    """ what both the extract and the full corpus show """
    path = ''

    def res(self):
        return result(self.path)

    def found(self):
        res = self.res()
        hours = rf.hours_of(0, res['end'])
        return {rf.as_dict(row)['nbr']: rf.neighbour_findings(row, hours) for row in res['neighbours']}

    def rows(self):
        return {rf.as_dict(r)['nbr']: rf.as_dict(r) for r in self.res()['neighbours']}

    def test_b1_dead(self):
        rows = self.rows()
        # 93 SABM in 64 min, three per attempt, never an answer
        self.assertEqual((rows['MD022']['tries'], rows['MD022']['tries_failed'], rows['MD022']['ups']), (31, 31, 0))
        self.assertEqual(sorted(n for n, f in self.found().items() if 'dead' in f), ['MD022'])

    def test_b1_up_and_down_below_the_flap_threshold(self):
        # MD0012 and MD01L-14 go down and up again, but two to three times in the hour: below
        # FLAP_PER_HOUR (5 flaps an hour, M5 level 1), so they are counted and shown, not marked
        rows = self.rows()
        for call in ('MD0012', 'MD01L-14'):
            self.assertGreaterEqual(rows[call]['flaps'], 2, call)
            self.assertLess(rows[call]['peak_h'], rf.FLAP_PER_HOUR, call)
        self.assertEqual(sorted(n for n, f in self.found().items() if 'flap' in f), [])

    def test_b7_echo_is_information(self):
        echo = {n: r['echo'] for n, r in self.rows().items()}
        self.assertEqual(max(echo, key=echo.get), 'MD0012')
        self.assertEqual(echo['MD0012'] * 2, 372)                   # 372 pairs in both directions
        # without P11 and ping-pong (need the routing engine) nothing is marked
        self.assertEqual(sorted(n for n, f in self.found().items() if 'echo' in f), [])

    def test_b5_b6_hops(self):
        rips = self.res()['rips']
        states = [rf.hops_state(h, tt) for _s, _d, h, tt in rips]
        ten = sum(1 for _s, _d, h, tt in rips if h in (10, 11) and tt < rf.HORIZON)
        self.assertGreater(ten, 0)
        self.assertEqual(states.count('unknown'), ten)
        # 10 hops in less than 6 s are not judged as a fault, only marked as unknown
        fast = [rf.hops_state(h, tt) for _s, _d, h, tt in rips if h == 10 and tt < 600]
        self.assertTrue(fast and set(fast) == {'unknown'})
        # B6: hops 30 with transport time 60000 are withdrawals, never a route (hops 30 alone is valid)
        poisoned = [rf.hops_state(h, tt) for _s, _d, h, tt in rips if h > 30 or tt >= rf.HORIZON]
        self.assertTrue(poisoned and set(poisoned) == {'unreachable'})
        self.assertEqual(rf.summary([], states)['hops_unknown'], ten)


class TestExcerptFindings(_Checks, unittest.TestCase):
    path = EXCERPT


@unittest.skipUnless(corpus_path(), f'{ENV} not set (anonymised AXIP corpus)')
class TestCorpusFindings(_Checks, unittest.TestCase):
    path = corpus_path()

    def test_full_counts(self):
        res = self.res()
        self.assertGreater(len(res['rips']), 9000)
        self.assertGreater(sum(1 for _s, _d, h, tt in res['rips'] if h in (10, 11) and tt < rf.HORIZON), 1000)
        self.assertGreaterEqual(sum(1 for r in self.rows().values() if r['echo'] >= 20), 8)


class TestExcerptWindow(unittest.TestCase):
    """ the extract's counts through a stand-in NET/ROM provider into the route audit window """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from core.statistics.hub import StatisticsHub
        from tests.test_route_findings import FakeNetRom
        res = result(EXCERPT)
        routes = []
        for idx, (src, dest, hops, tt) in enumerate(res['rips'][:400]):
            routes.append([f'{dest}|{src}|{idx}', dest, [src], '0 AXIP', 1.0, 1.0, None, None, None,
                           hops if tt < rf.HORIZON else 31])
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(FakeNetRom(res['neighbours'], routes))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: stats_facade(core))     # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)
        self.expect_unknown = sum(1 for r in routes if rf.hops_state(r[-1]) == 'unknown')

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_tiles_and_neighbour_tab(self):
        win = self.win
        win._nav.selection_set('nr_fake')
        self.root.update()
        self.assertTrue(self.pump(lambda: win._pending == 0 and ('nr_fake', 'lb_dead') in win._tiles.tiles))
        tiles = win._tiles.tiles
        self.assertEqual(tiles[('nr_fake', 'lb_dead')], '1')
        self.assertEqual(tiles[('nr_fake', 'lb_flap')], '0')
        self.assertEqual(tiles[('nr_fake', 'lb_echo')], '0')
        self.assertGreater(self.expect_unknown, 0)
        self.assertEqual(tiles[('nr_fake', 'lb_hops_unknown')], str(self.expect_unknown))
        win.model.select_tab(rf.NEIGHBOUR_TABLE)
        self.assertTrue(self.pump(lambda: win._pending == 0 and win._other.tree.get_children()))
        first = win._other.tree.item(win._other.tree.get_children()[0], 'values')
        self.assertEqual(first[0], 'MD022')
        self.assertEqual(first[1], win._getTabStr('ra_lb_f_dead'))


if __name__ == '__main__':
    unittest.main()
