"""Route audit window (PRIO 73 R1) under xvfb with the real 'ax25_routes' provider on a stand-in MH list:
navigation, tiles, route table, chain of the chosen route, CSV without calls. Invented calls only."""
import os
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics.hub import StatisticsHub


def facade_calls(test, hub):
    """ the window's commands (routing.audit_set, routeaudit.hide / unhide, R58) run their real facade handlers
    at once against a core with this hub and without NET/ROM routing """
    from core.route_audit import ui_port as ra
    from core.routing import routing_ui_port as ru
    core = SimpleNamespace(get_statistics=lambda: hub, get_routing_engine=lambda: None)
    handlers = {'routing.audit_set': ru._audit_set, 'routeaudit.hide': ra._hide, 'routeaudit.unhide': ra._unhide,
                'routeaudit.resolve': ra._resolve, 'routeaudit.unresolve': ra._unresolve}     # BBS-296
    test.facade_log = []

    def run(name, args):
        test.facade_log.append((name, dict(args)))
        try:
            return True, '', handlers[name](core, **args)
        except Exception as ex:      # noqa: BLE001  as the job_done of the facade
            return False, str(ex), None

    def call_then(owner, name, done, **args):
        ok, error, _result = run(name, args)
        done(ok, error)
        return 1

    def call_result(owner, name, done, **args):
        done(*run(name, args))
        return 1
    def call_then_try(owner, name, done, **args):       # R71: the window asks with the reason
        return call_then(owner, name, done, **args), ''
    for name, fnc in (('core_call_then_try', call_then_try), ('core_call_result', call_result)):
        patcher = mock.patch(f'gui.route_audit.window.{name}', fnc)
        patcher.start()
        test.addCleanup(patcher.stop)
from tests.test_route_audit import NOW, FakeMH, provider


def clock_at_now(test):
    """ the stand-in connects lie before NOW: the window's period (7d) counts from NOW, not from today - with
    the wall clock the detail lost the connects older than a week (red from 28.12., R76) """
    from gui.route_audit import model as ra_model
    real = ra_model.RouteAuditModel
    patcher = mock.patch('gui.route_audit.window.RouteAuditModel', lambda hub: real(hub, clock=NOW.timestamp))
    patcher.start()
    test.addCleanup(patcher.stop)
from tests.stats_facade_fake import stats_facade


class TestRouteAuditWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: stats_facade(core))     # R64 S2: stats.*
        clock_at_now(self)
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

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

    def open_area(self):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))

    def table(self):
        tree = self.win._table.tree
        return [tuple(str(v) for v in tree.item(i, 'values')) for i in tree.get_children()]

    def test_overview_tiles(self):
        # PRIO 101 N177.4: the three network frames of gui/netmap follow the audit's own entries
        self.assertEqual(self.win._nav.get_children(''), ('overview', 'ax25_routes', 'suggestions',
                                                          'net_lagebild', 'net_netrom', 'net_fwd'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._tiles.tiles))
        self.assertEqual(self.win._tiles.tiles[('ax25_routes', 'routes')], '4')
        self.assertTrue(self.pump(lambda: ('suggestions', 'suggestions') in self.win._tiles.tiles))

    def test_table_chain_and_detail(self):
        self.open_area()
        rows = self.table()
        self.assertEqual(len(rows), 4)
        idx = next(i for i, r in enumerate(self.win._rows) if r[2] == ['MD8DIG', 'MD9DIG'])
        self.assertIn(('MD1AAA', 'MD8DIG > MD9DIG', '1 KISS1'), [r[:3] for r in rows])
        self.win._table.tree.selection_set(str(idx))
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._chain.winfo_children()))
        labels = [w.cget('text') for w in self.win._chain.winfo_children()]
        self.assertEqual([t for t in labels if t.strip() != '─'],
                         [self.win._getTabStr('ra_me'), 'MD8DIG', 'MD9DIG', 'MD1AAA'])
        self.assertEqual(len(self.win._detail.tree.get_children()), 3)

    def test_filter_and_export_without_calls(self):
        self.open_area()
        self.win._search_var.set('MD7')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 1))
        self.win._search_var.set('')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 4))
        path = os.path.join(tempfile.mkdtemp(), 'routes.csv')
        with mock.patch('gui.route_audit.window.filedialog.asksaveasfilename', return_value=path):
            self.win._export()
        self.assertTrue(self.pump(lambda: os.path.exists(path) and os.path.getsize(path) > 0, timeout=5))
        time.sleep(0.2)
        with open(path, encoding='utf-8') as file:
            text = file.read()
        self.assertEqual(len(text.splitlines()), 5)
        self.assertNotIn('MD1AAA', text)
        self.assertIn('Station 1', text)
        # Fehlerjagd r42: the result reaches the status line (Tk thread, via the inbox)
        self.assertTrue(self.pump(lambda: path in self.win._status.cget('text')))
        self.assertIn(self.win._getTabStr('ra_csv_saved').format(path=path), self.win._status.cget('text'))

    def test_export_failure_in_status(self):
        # Fehlerjagd r42: a write error (no rights, disk full) must not only be in the log
        self.open_area()
        path = os.path.join(tempfile.mkdtemp(), 'missing_dir', 'routes.csv')
        with mock.patch('gui.route_audit.window.filedialog.asksaveasfilename', return_value=path), \
                mock.patch('gui.route_audit.window.logger.error') as log:
            self.win._export()
            self.assertTrue(self.pump(lambda: path in self.win._status.cget('text'), timeout=5))
        text = self.win._status.cget('text')
        self.assertIn(self.win._getTabStr('ra_csv_failed').format(path=path, error='').rstrip(), text)
        self.assertEqual(log.call_count, 1)
        self.assertFalse(os.path.exists(path))

    def test_suggestions_tab(self):
        # R6: list, reason of the chosen one, hide / show again; read only (no 'take over')
        from core.route_audit.rules import Suggestion

        def sug(rule, risk, target):
            return Suggestion(f'{rule}|ax25|{target}', 'ax25', rule, 'ra_s_a3', {'digi': target}, 'ra_s_a3_reason',
                              {'digi': target, 'days': 40, 'n': 2}, 'ra_s_a3_benefit', risk, basis=(rule, target))
        a, b = sug('A3', 'low', 'MD2DIG'), sug('A2', 'medium', 'MD3DIG')
        state = {'hidden': set(), 'resolved': set()}

        class Engine:
            def suggestions(self, force=False, with_hidden=False, with_resolved=False):
                open_ = [x for x in (b, a) if x.id not in state['hidden'] | state['resolved']]
                out = {'time': 0.0, 'open': open_, 'counts': {}}
                if with_hidden:
                    out['hidden'] = [x for x in (b, a) if x.id in state['hidden'] - state['resolved']]
                if with_resolved:
                    out['resolved'] = [x for x in (b, a) if x.id in state['resolved']]
                return out

            def resolve(self, x):
                state['resolved'].add(x.id)
                return True

            def unresolve(self, sid):
                state['resolved'].discard(sid)
                return True

            def hide(self, x, days=30):
                state['hidden'].add(x.id)
                return True

            def unhide(self, sid):
                state['hidden'].discard(sid)
                return True
        self.hub.route_audit = Engine()
        facade_calls(self, self.hub)
        self.hub.run_job = lambda kind, pid, args, orig=self.hub.run_job: (
            self.hub.route_audit.suggestions(args.get('force'), args.get('with_hidden'), args.get('with_resolved'))
            if kind == 'suggestions' else orig(kind, pid, args))
        self.win._nav.selection_set('suggestions')
        self.root.update()
        tree = self.win._sug_tree.tree
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 2))
        self.assertTrue(self.win._routes_box.winfo_ismapped() == 0)
        self.assertIn('(2)', self.win._nav.item('suggestions', 'text'))
        tree.selection_set('1')
        self.root.update()
        self.assertIn('MD2DIG', self.win._sug_info['ra_s_reason'].cget('text'))
        self.assertIn('40', self.win._sug_info['ra_s_reason'].cget('text'))
        self.win._hide_suggestion()
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 1))
        self.win._hidden_var.set(True)
        self.win.model.set_show_hidden(True)
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 2))
        self.assertIn(self.win._getTabStr('ra_s_hidden_mark'), tree.item('1', 'values')[3])
        tree.selection_set('1')
        self.root.update()
        self.assertEqual(str(self.win._hide_btn.cget('text')), self.win._getTabStr('ra_s_unhide'))
        self.win._hide_suggestion()
        self.assertTrue(self.pump(lambda: state['hidden'] == set()))
        self.assertEqual([n for n, _a in self.facade_log], ['routeaudit.hide', 'routeaudit.unhide'])
        self.assertEqual(self.facade_log[0][1]['days'], 30)
        # KOORDINATION>BBS-296: resolved - away without a time limit, 'Show resolved' lists it, the mark goes back
        s = self.win._getTabStr
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 2))
        tree.selection_set('1')
        self.root.update()
        self.assertEqual(str(self.win._resolve_btn.cget('text')), s('ra_s_resolve'))
        self.assertTrue(self.win._resolve_suggestion())
        self.assertTrue(self.pump(lambda: state['resolved'] == {a.id}))
        self.win._hidden_var.set(False)
        self.win.model.set_show_hidden(False)
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 1))         # not open, not hidden
        self.assertIn('(1)', self.win._nav.item('suggestions', 'text'))
        self.win._resolved_var.set(True)
        self.win.model.set_show_resolved(True)
        self.assertTrue(self.pump(lambda: len(tree.get_children()) == 2))
        self.assertIn(s('ra_s_resolved_mark'), tree.item('1', 'values')[3])
        self.assertFalse(self.win._hide_ok('1'))                                    # row menu: no hide
        self.assertTrue(self.win._hide_ok('0'))
        tree.selection_set('1')
        self.root.update()
        self.assertEqual((str(self.win._resolve_btn.cget('text')), str(self.win._hide_btn.cget('state'))),
                         (s('ra_s_unresolve'), 'disabled'))
        self.win._hide_suggestion()                                                 # counter: does nothing
        self.assertEqual(self.facade_log[-1][0], 'routeaudit.resolve')
        self.win._resolve_suggestion()
        self.assertTrue(self.pump(lambda: state['resolved'] == set()))
        self.assertEqual([n for n, _a in self.facade_log][-2:], ['routeaudit.resolve', 'routeaudit.unresolve'])

    def test_lasting_refresh_fault_logged_once(self):
        # CLEANUP R39 T1: a refresh that fails every minute must not write a line every minute
        import gui.route_audit.window as mod
        for after_id in self.win._after_ids:
            self.win.after_cancel(after_id)
        self.win._after_ids = []
        self.win.model.refresh = mock.Mock(side_effect=RuntimeError('broken source'))
        with mock.patch.object(mod, 'REFRESH_MS', 5), mock.patch.object(mod, 'REFRESH_LOG', mod.Throttle(900.0)), \
                mock.patch.object(mod.logger, 'log') as log:
            self.win._schedule_refresh()
            self.assertTrue(self.pump(lambda: self.win.model.refresh.call_count >= 5))
        self.assertEqual(log.call_count, 1)

    def test_close_removes_traces(self):
        # B-0369: a trace left behind holds the closed window in a Tcl cycle
        variables = (self.win._port_var, self.win._search_var)
        self.assertTrue(all(v.trace_info() for v in variables))
        self.win.destroy_win()
        self.assertEqual([v.trace_info() for v in variables], [[], []])
        self.win.destroy_win = lambda: None          # tearDown closes again



class TestRouteAuditFindings(TestRouteAuditWindow):
    """ live findings (PRIO 73): sub tabs, neighbour table, hops column, tiles; stand-in NET/ROM provider """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from tests.test_route_findings import FakeNetRom
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(FakeNetRom())
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: stats_facade(core))     # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

    # the inherited ax25 tests do not apply to this provider
    test_overview_tiles = test_table_chain_and_detail = test_filter_and_export_without_calls = None
    test_export_failure_in_status = None

    def open_area(self):
        self.win._nav.selection_set('nr_fake')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows
                                  and ('nr_fake', 'lb_dead') in self.win._tiles.tiles))

    def tabs(self):
        return [w.cget('value') for w in self.win._tab_bar.winfo_children()]

    def test_tabs_tiles_and_hops(self):
        from core.statistics.route_findings import NEIGHBOUR_TABLE
        self.open_area()
        self.assertEqual(self.tabs(), ['routes', NEIGHBOUR_TABLE, 'suspect_targets'])
        tiles = self.win._tiles.tiles
        self.assertEqual([tiles[('nr_fake', f'lb_{k}')] for k in ('dead', 'flap', 'echo', 'hops_unknown')],
                         ['1', '1', '1', '1'])
        hops = {r[0]: r[-1] for r in self.table()}
        self.assertEqual(hops, {'MD5AAA': '10?', 'MD5BBB': '3', 'MD5CCC': '∞', 'MD5DDD': '–', 'MD5EEE': '(10)'})
        idx = next(i for i, r in enumerate(self.win._rows) if r[1] == 'MD5AAA')
        self.win._table.tree.selection_set(str(idx))
        self.root.update()
        note = self.win._getTabStr('ra_lb_hops_unknown')
        self.assertTrue(self.pump(lambda: note in [w.cget('text') for w in self.win._chain.winfo_children()]))

    def test_neighbour_tab_and_export(self):
        from core.statistics.route_findings import NEIGHBOUR_TABLE
        self.open_area()
        s = self.win._getTabStr
        self.win.model.select_tab(NEIGHBOUR_TABLE)
        self.assertTrue(self.pump(lambda: self.win._other is not None and self.win._other.tree.get_children()))
        self.assertFalse(self.win._routes_box.winfo_ismapped())
        tree = self.win._other.tree
        rows = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertEqual([(r[0], r[1]) for r in rows],
                         [('MD9DED', s('ra_lb_f_dead')),
                          ('MD9FLP', s('ra_lb_f_flap') + ', ' + s('ra_lb_f_echo')), ('MD9OK', '–')])
        self.assertEqual(self.win._note.cget('text'), s('ra_lb_note'))
        path = os.path.join(tempfile.mkdtemp(), 'nbr.csv')
        with mock.patch('gui.route_audit.window.filedialog.asksaveasfilename', return_value=path):
            self.win._export()
        self.assertTrue(self.pump(lambda: os.path.exists(path) and os.path.getsize(path) > 0, timeout=5))
        time.sleep(0.2)
        with open(path, encoding='utf-8') as file:
            text = file.read()
        self.assertEqual(len(text.splitlines()), 4)
        self.assertNotIn('MD9', text)
        self.assertIn('Station 1', text)
        # a further provider table, shown generically; back to the routes
        self.win.model.select_tab('suspect_targets')
        self.assertTrue(self.pump(lambda: len(self.win._other.tree.get_children()) == 2))
        cells = [self.win._other.tree.item(i, 'values') for i in self.win._other.tree.get_children()]
        self.assertEqual(cells[1], ('MD5BBB', '–', '–'))
        self.assertEqual(self.win._note.cget('text'), '')
        self.win.model.select_tab('routes')
        self.root.update()
        self.assertFalse(self.win._other_box.winfo_ismapped())

    def test_long_tile_titles_do_not_widen_the_window(self):
        # fit smoke (NETROM>STATISTIK-14): a long KPI title made a tile 38-45 px too wide
        from core.statistics.types import Kpi
        prov = self.hub.get_provider('nr_fake')
        prov.kpis = lambda start, end: [Kpi(f'k{n}', 'ra_lb_hops_unknown', float(n)) for n in range(6)]
        self.win.deiconify()
        self.open_area()
        for geometry in ('1280x720+0+0', '1536x810+0+0'):
            self.win.geometry(geometry)
            self.root.update()
            tiles = self.win._tiles
            with self.subTest(geometry=geometry):
                self.assertTrue(self.pump(lambda: tiles.winfo_width() > 1))
                self.root.update()
                for tile in tiles._frames:
                    self.assertLessEqual(tile.winfo_reqwidth(), tiles.winfo_width() // tiles.cols + 1)
                self.assertLessEqual(self.win.content.winfo_reqwidth(), self.win.content.winfo_width())

    def test_fits_without_scrolling(self):
        # GUI rule B-0400: the main frame does not scroll at 1280x720 / 1536x810, on both kinds of sub tab
        from core.statistics.route_findings import NEIGHBOUR_TABLE
        self.win.deiconify()
        self.open_area()
        for geometry in ('1280x720+0+0', '1536x810+0+0'):
            for tab in ('routes', NEIGHBOUR_TABLE):
                self.win.geometry(geometry)
                self.win.model.select_tab(tab)
                self.assertTrue(self.pump(lambda: self.win._pending == 0))
                self.root.update()
                body = self.win.content
                with self.subTest(geometry=geometry, tab=tab):
                    self.assertLessEqual(body.winfo_reqheight(), body.winfo_height())



class TestManyRoutes(unittest.TestCase):
    """ Bug hunt many stations (pi1: 60 000 stations = 237 000 routes): the window put every route into the Tk
    table and hung for minutes. Now the newest ROWS_SHOWN; the status says so; export keeps every route. """

    def setUp(self):
        from datetime import timedelta
        from tests.test_route_audit import NOW, ent
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        mh = FakeMH()
        mh.MH_db = {1: {f'MD1{i:03d}': ent(f'MD1{i:03d}', [], [[]], NOW - timedelta(minutes=i)) for i in range(30)}}
        mh.hist = []
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(mh))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_ui_client=lambda: stats_facade(core))       # R64 S2: stats.*
        self.patch = mock.patch('gui.route_audit.window.ROWS_SHOWN', 10)
        self.patch.start()
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.patch.stop()
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def test_newest_rows_only(self):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        end = time.monotonic() + 8.0
        while time.monotonic() < end and not (self.win._pending == 0 and self.win._rows):
            self.root.update()
            time.sleep(0.02)
        tree = self.win._table.tree
        self.assertEqual(len(self.win._rows), 30)                       # every route for export/hops
        self.assertEqual(len(tree.get_children()), 10)
        targets = [tree.item(i, 'values')[0] for i in tree.get_children()]
        self.assertEqual(targets[0], 'MD1000')                          # newest first
        self.assertNotIn('MD1029', targets)
        self.assertEqual(self.win._status.cget('text'), self.win._getTabStr('ra_status_cut').format(10, 30))


if __name__ == '__main__':
    unittest.main()
