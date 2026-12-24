"""Fern-GUI S2 order 5, WX window part 2 (KOORDINATION>APRS-48): table and graphs over stats.cached (a dummy with
the signature, answer and event of DEV-Statistik's, tests/stats_cached_dummy.py, over the REAL hub and provider
'aprs'), the CSV export as the slow query aprs.wx_export in pages - the user still chooses the file, the window
writes it. Without stats.cached the window keeps the direct path (test_aprs_wx_window.py). Calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import inspect
import io
import os
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

import stats_cached_dummy
from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
from ax25aprs.aprs_stat_provider import APRSStatProvider
from core.statistics.hub import StatisticsHub
from test_aprs_wx_window import _DB

EXPORT = 'aprs.wx_export'


class _Base(unittest.TestCase):
    def setUp(self):
        self.db = _DB()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(APRSStatProvider(get_db=lambda: self.db))
        self.addCleanup(self.hub.stop, timeout=2.0)
        self.core = aprs_core(None)
        self.core.get_statistics = lambda: self.hub
        self.client = AprsUiClient(self.core)


class TestExportQuery(_Base):
    def fnc(self):
        import ax25aprs.aprs_ui_port as port
        return port._wx_export

    def query(self):
        from core.statistics.types import Query
        now = time.time()
        return Query(['wx_temp'], now - 6 * 3600, now + 60, 'minute', ['MD3WXA'])

    def full_csv(self, q):
        import ax25aprs.aprs_ui_port as port
        from core.statistics.types import Query
        data = self.hub.series('aprs', Query(list(port.WX_EXPORT_METRICS), q.start, q.end, q.resolution,
                                             ['MD3WXA']))
        buf = io.StringIO()
        self.hub.export_csv(buf, data)
        return buf.getvalue()

    def test_pages_make_the_hubs_csv(self):
        q, fnc = self.query(), self.fnc()
        parts, offset, total = [], 0, None
        while total is None or offset < total:
            page = fnc(self.core, call='MD3WXA', start=q.start, end=q.end, resolution='minute', offset=offset,
                       limit=100)
            self.assertLessEqual(page['rows'], 100)
            parts.append(page['csv'])
            offset, total = offset + page['rows'], page['total']
        self.assertGreater(total, 300)                                       # minute buckets over 6 h
        self.assertEqual(''.join(parts), self.full_csv(q))
        self.assertEqual(sum(p.count('time,') for p in parts), 1)            # header once

    def test_series_read_once_for_all_pages(self):
        import ax25aprs.aprs_ui_port as port
        port._wx_series.clear()
        q, fnc = self.query(), self.fnc()
        with mock.patch.object(self.hub, 'series', wraps=self.hub.series) as series:
            for offset in (0, 100, 200):
                fnc(self.core, call='MD3WXA', start=q.start, end=q.end, resolution='minute', offset=offset,
                    limit=100)
        self.assertEqual(series.call_count, 1)

    def test_page_below_the_result_limit(self):
        import json
        import ax25aprs.aprs_ui_port as port
        q = self.query()
        page = self.fnc()(self.core, call='MD3WXA', start=q.start, end=q.end, resolution='minute')
        wide = page['csv'].splitlines()[0] + '\r\n' + ('2026-12-24 18:00:00' + ',-1013.123456' * 10 + '\r\n') * (
            port.WX_EXPORT_LIMIT_MAX)                                        # every cell filled, widest values
        self.assertLess(len(json.dumps({'csv': wide, 'rows': 1000, 'total': 10080})), 192 * 1024)

    def test_refused(self):
        from core.ui_port.jobs import JobFailed
        q, fnc = self.query(), self.fnc()
        for bad in ({'call': ''}, {'offset': -1}, {'limit': 0}, {'limit': 5000}):
            args = dict(call='MD3WXA', start=q.start, end=q.end, **{k: v for k, v in bad.items() if k != 'call'})
            if 'call' in bad:
                args['call'] = bad['call']
            with self.subTest(bad), self.assertRaises(ValueError):
                fnc(self.core, **args)
        self.core.get_statistics = lambda: None
        with self.assertRaises(JobFailed):
            fnc(self.core, call='MD9NEW', start=q.start, end=q.end)

    def test_registered_only_with_slow_queries(self):
        from core.ui_port.queries import QUERIES, query
        slow = 'slow' in inspect.signature(query).parameters
        self.assertEqual(EXPORT in QUERIES, slow)
        if slow:
            self.assertEqual((QUERIES[EXPORT].role, QUERIES[EXPORT].local_only), ('operator', True))

    def test_metrics_as_the_window(self):
        import ax25aprs.aprs_ui_port as port
        from gui.aprs.wx_view_model import SERIES_METRICS
        self.assertEqual(port.WX_EXPORT_METRICS, SERIES_METRICS)


class TestDummyAsTheReal(unittest.TestCase):
    """ the dummy stands in for the real stats.cached (also on R54) - same name, role and arguments """

    def test_spec_as_the_real_query(self):
        from core.ui_port.queries import QUERIES
        try:
            import core.statistics.stats_ui_port  # noqa: F401  (registers the real one)
        except ImportError:
            self.skipTest('stats.cached not in this tree yet')
        real = QUERIES['stats.cached']
        self.assertEqual((real.role, real.local_only), ('operator', True))
        self.assertEqual(set(real.args), set(stats_cached_dummy.SPEC))

    def test_real_one_put_back(self):
        from core.ui_port.queries import QUERIES
        before = QUERIES.get('stats.cached')
        inner = unittest.TestCase()
        stats_cached_dummy.register(inner)
        self.assertIs(QUERIES['stats.cached'].fnc, stats_cached_dummy._cached)
        inner.doCleanups()
        self.assertIs(QUERIES.get('stats.cached'), before)


class TestStatsClientTypes(unittest.TestCase):
    def test_plain_answers_become_the_hub_types(self):
        from core.statistics.types import Query, SeriesSet, Table
        from gui.aprs.wx_stats_client import plain_args, typed
        args = plain_args('series', {'query': Query(['wx_temp'], 1.0, 2.0, 'hour', ['MD3WXA'])})
        self.assertEqual(args['query']['metric_ids'], ['wx_temp'])
        table = typed('table', {'table_id': 'wx_stations', 'rows': [[1, 'MD3WXA']], 'total': None, 'new': 1})
        self.assertIsInstance(table, Table)
        self.assertEqual(table.rows, [[1, 'MD3WXA']])
        sset = typed('series', {'resolution': 'hour', 'buckets': [1.0], 'series': [
            {'metric_id': 'wx_temp', 'values': [5.0], 'entity_id': 'MD3WXA'}]})
        self.assertIsInstance(sset, SeriesSet)
        self.assertEqual(sset.series[0].values, [5.0])
        self.assertIsNone(typed('table', None))


class TestWxWindowOverTheFacade(_Base):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        stats_cached_dummy.register(self)
        self.gui = aprs_gui(self.client, main_win=self.root,
                            get_PH_mainGUI=mock.Mock(side_effect=AssertionError('past the facade')))
        self.gui.toplevel_manager.wx_window = None
        for patch in (mock.patch('gui.aprs.guiAPRS_wx_win.load_wx_gui_cfg', return_value={}),
                      mock.patch('gui.aprs.guiAPRS_wx_win.save_wx_gui_cfg')):
            patch.start()
            self.addCleanup(patch.stop)
        from gui.aprs.guiAPRS_wx_win import WXWin
        self.win = WXWin(self.gui)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def rows(self):
        return list(self.win.tree.tree.get_children())

    def stats_queries(self):
        return [a for q, a in self.client.queries if q == 'stats.cached']

    def test_list_and_graph_over_stats_cached(self):
        from gui.aprs.wx_stats_client import StatsClient
        self.assertIsInstance(self.win.client, StatsClient)
        self.assertTrue(self.pump(lambda: sorted(self.rows()) == ['MD1WXB', 'MD3WXA']))
        self.win.tree.tree.selection_set('MD3WXA')
        self.root.update()
        self.assertTrue(self.pump(lambda: bool(self.win.graph.lines)))
        kinds = {a['kind'] for a in self.stats_queries()}
        self.assertEqual(kinds, {'table', 'series'})
        self.assertTrue(all(a['provider'] == 'aprs' for a in self.stats_queries()))
        self.assertNotIn('MainThread', self.db.threads)                   # the DB only in the hub thread

    def test_stats_ready_answers_without_waiting_for_the_poll(self):
        self.assertTrue(self.pump(lambda: bool(stats_cached_dummy.READY), timeout=5.0))
        n = len(self.stats_queries())
        self.assertEqual(self.rows(), [])                                  # the poll (1 s) has not asked yet
        self.win.stats_ready('table', 'aprs')
        self.assertEqual(sorted(self.rows()), ['MD1WXB', 'MD3WXA'])
        self.assertEqual(len(self.stats_queries()), n + 1)
        self.assertEqual(self.win.client.pending, 0)                       # nothing left to ask again

    def test_new_packets_force_a_refresh(self):
        self.assertTrue(self.pump(lambda: len(self.rows()) == 2))
        self.win.update_tree_data()
        self.assertEqual(self.stats_queries()[-1]['max_age'], 0.0)        # as before: max_age 0 on new packets
        asked_again = [a for a in self.stats_queries()[:-1] if a['kind'] == 'table']
        self.assertTrue(all(a['max_age'] in (0.0, 30.0) for a in asked_again))

    def test_waiting_ends_after_its_deadline(self):
        from gui.aprs import wx_stats_client
        client = wx_stats_client.StatsClient(self.win)
        with mock.patch.object(client, '_query', return_value={'value': None, 'pending': True}):
            client.request('table', lambda r: None, table_id='wx_stations')
            self.assertEqual(client.pending, 1)
            with mock.patch('gui.aprs.wx_stats_client.time.monotonic', return_value=time.monotonic() + 121):
                client._poll()
        self.assertEqual(client.pending, 0)
        client.stop()

    def test_csv_export_in_pages_to_the_chosen_file(self):
        from core.ui_port.queries import QUERIES, query
        import ax25aprs.aprs_ui_port as port
        if EXPORT not in QUERIES:                       # the base has no slow queries: register it plainly here
            query(EXPORT, role='operator', local_only=True,
                  args={'call': str, 'start': float, 'end': float, 'resolution': (str, 'auto'),
                        'offset': (int, 0), 'limit': (int, port.WX_EXPORT_LIMIT_MAX)})(port._wx_export)
            self.addCleanup(QUERIES.pop, EXPORT, None)
        asked = []

        def query_then(owner, name, done, **args):      # DEV-GUI's core_query_then (R54): done(ok, error, result)
            asked.append(args)
            try:
                result = self.client.query(name, **args)
            except Exception as ex:   # noqa: BLE001 - as a failed job
                done(False, str(ex), None)
            else:
                done(True, '', result)
            return len(asked)
        path = os.path.join(tempfile.mkdtemp(), 'wx.csv')
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        with mock.patch('gui.aprs.guiAPRS_wx_win.ui_access.core_query_then', query_then, create=True), \
                mock.patch('gui.aprs.guiAPRS_wx_win.EXPORT_PAGE_ROWS', 50), \
                mock.patch('gui.aprs.guiAPRS_wx_win.filedialog.asksaveasfilename', return_value=path):
            self.win._export_csv('MD3WXA')
        self.assertTrue(self.pump(lambda: os.path.exists(path) and os.path.getsize(path) > 0))
        self.assertGreater(len(asked), 2)                                   # pages
        self.assertEqual([a['offset'] for a in asked], [50 * n for n in range(len(asked))])
        with open(path, encoding='utf-8', newline='') as f:
            text = f.read()
        first = asked[0]
        page = port._wx_export(self.core, call='MD3WXA', start=first['start'], end=first['end'],
                               resolution=first['resolution'], offset=0, limit=port.WX_EXPORT_LIMIT_MAX)
        self.assertTrue(text.startswith(page['csv'][:200]))
        self.assertEqual(text.count('\r\n'), page['total'] + 1)             # header + every bucket once

    def test_failed_export_shown(self):
        def query_then(owner, name, done, **args):
            done(False, 'no WX data', None)
            return 1
        from core.ui_port.queries import QUERIES
        with mock.patch.dict(QUERIES, {EXPORT: object()}), \
                mock.patch('gui.aprs.guiAPRS_wx_win.ui_access.core_query_then', query_then, create=True), \
                mock.patch('gui.aprs.guiAPRS_wx_win.filedialog.asksaveasfilename', return_value='/nonexistent/x.csv'), \
                mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.showerror') as shown, \
                self.assertLogs('PoPT', level='ERROR'):
            self.win._export_csv('MD3WXA')
        self.assertIn('no WX data', shown.call_args[0][1])


if __name__ == '__main__':
    unittest.main()
