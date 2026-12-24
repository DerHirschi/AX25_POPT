"""File transfer counters (core/statistics/ft_stats.py) and the statistics provider 'filetransfer'
(core/statistics/ft_provider.py), with fake FileTransport objects (the attributes ft_end has)."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.ft_stats import FtCounters, _result
from core.statistics.ft_provider import FtStatProvider, make
from core.statistics.hourly import hour_start
from core.statistics.hub import StatisticsHub
from core.statistics.types import Query
from stats_facade_fake import stats_facade

H0 = hour_start(1_800_000_000.0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def ft(proto, direction, size=0, rx=0):
    return SimpleNamespace(param_protocol=proto, dir=direction, raw_data_len=size, rx_count=rx,
                           param_filename='secret.txt')


def filled(clock):
    stats = FtCounters(clock=clock)
    stats.count_end(ft('AutoBin', 'RX', rx=1000), 'DONE')
    stats.count_end(ft('AutoBin', 'TX', size=5000), 'DONE')
    stats.count_end(ft('YAPP', 'RX', rx=300), 'ABORT (no space)')
    clock.now += 3600
    stats.count_end(ft('YAPP', 'TX', size=2000), 'ABORT (peer abort)')
    stats.count_end(ft('DIDADIT', 'RX', rx=0), 'ERROR')
    stats.count_end(ft('YAPP', 'RX', rx=0), 'ABORT (no space)')
    return stats


class TestFtCounters(unittest.TestCase):
    def test_result_parsing(self):
        self.assertEqual(_result('DONE'), ('done', ''))
        self.assertEqual(_result('ABORT (no space)'), ('abort', 'no space'))
        self.assertEqual(_result('ERROR'), ('error', ''))
        self.assertEqual(_result('strange'), ('error', ''))
        self.assertEqual(_result(None), ('done', ''))

    def test_totals_bytes_and_reasons(self):
        stats = filled(Clock(H0 + 60))
        tot = stats.totals()
        self.assertEqual(tot[('AutoBin', 'TX')], dict(n=1, done=1, abort=0, error=0, bytes=5000))
        self.assertEqual(tot[('YAPP', 'TX')]['bytes'], 0)                    # aborted TX: part sent unknown
        self.assertEqual(tot[('YAPP', 'RX')], dict(n=2, done=0, abort=2, error=0, bytes=300))
        self.assertEqual(stats.reasons(), {'no space': 2, 'peer abort': 1})
        self.assertEqual(stats.protocols(), ['AutoBin', 'DIDADIT', 'YAPP'])

    def test_hourly(self):
        stats = filled(Clock(H0 + 60))
        hours = stats.hourly.hours()
        self.assertEqual(hours[0][1]['n:AutoBin'], 2)
        self.assertEqual(hours[0][1]['bytes_tx:AutoBin'], 5000)
        self.assertEqual(hours[1][1]['abort:YAPP'], 2)
        self.assertEqual(hours[1][1]['error:DIDADIT'], 1)

    def test_never_raises(self):
        stats = FtCounters()
        stats.count_end(object(), 'DONE')                    # no attributes at all: counted as '?'
        stats.count_end(SimpleNamespace(dir='TX', raw_data_len='x'), 'DONE')    # broken value: ignored
        self.assertEqual(stats.totals()[('?', 'TX')]['n'], 1)


class TestFtProvider(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(H0 + 60)
        self.stats = filled(self.clock)
        self.now = H0 + 2 * 3600 + 10
        self.prov = FtStatProvider(self.stats, clock=lambda: self.now)

    def test_entities_and_series(self):
        self.assertEqual([e.id for e in self.prov.entities('protocol')], ['AutoBin', 'DIDADIT', 'YAPP'])
        result = self.prov.series(Query(['transfers', 'aborted', 'bytes_rx'], H0, H0 + 3 * 3600, resolution='hour'))
        by = {(s.metric_id, s.entity_id): s.values for s in result.series}
        self.assertEqual(by[('transfers', 'AutoBin')], [2.0, 0.0, None])
        self.assertEqual(by[('aborted', 'YAPP')], [1.0, 2.0, None])
        self.assertEqual(by[('bytes_rx', 'AutoBin')], [1000.0, 0.0, None])

    def test_auto_resolution_is_hour(self):
        hub = StatisticsHub(None, factories=())
        hub.register(self.prov)
        self.assertEqual(hub.resolve_resolution('filetransfer', Query(['transfers'], self.now - 3600, self.now)),
                         'hour')
        hub.stop(1.0)

    def test_tables(self):
        rows = self.prov.table('protocols', self.now - 3600, self.now).rows
        self.assertIn(['YAPP', 'TX', 1, 0, 1, 0, 0], rows)
        total = self.prov.table('protocols', self.now - 3600, self.now).total
        self.assertEqual(total, ['Total', '', 6, 2, 3, 1, 6300])
        self.assertEqual(self.prov.table('reasons', self.now - 60, self.now).rows,
                         [['no space', 2], ['peer abort', 1]])
        self.assertIsNone(self.prov.table('protocols', self.now - 7 * 86400, self.now - 86400))
        only = self.prov.table('protocols', self.now - 60, self.now, entity_ids=['DIDADIT']).rows
        self.assertEqual(only, [['DIDADIT', 'RX', 1, 0, 0, 1, 0]])

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis, {'transfers': 6.0, 'aborted': 4.0, 'bytes': 6300.0})
        later = {k.id: k.value for k in self.prov.kpis(H0 + 3600, self.now)}
        self.assertEqual(later['transfers'], 3.0)

    def test_no_file_names(self):
        texts = repr(self.prov.table('protocols', self.now - 60, self.now)) + repr(self.stats.hourly.hours())
        self.assertNotIn('secret', texts)

    def test_empty_and_make(self):
        empty = FtStatProvider(FtCounters())
        self.assertIsNone(empty.series(Query(['transfers'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(empty.coverage(), {})
        self.assertIsNone(make(None))
        self.assertIsInstance(make(SimpleNamespace()), FtStatProvider)


class TestFtWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        clock = Clock(time.time() - 1800)
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(FtStatProvider(filled(clock)))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_view_loads(self):
        self.assertTrue(self.win.model.select('filetransfer', 'transfers'))
        self.win.model.set_period('24h')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['AutoBin', 'DIDADIT', 'YAPP'])
        widgets = self.win._widgets
        self.assertTrue(widgets[1].fig.axes[0].patches)                     # stacked bars per protocol
        tree = widgets[4].tree.tree
        self.assertEqual(len(tree.get_children()), 6)                       # 5 rows + total


if __name__ == '__main__':
    unittest.main()
