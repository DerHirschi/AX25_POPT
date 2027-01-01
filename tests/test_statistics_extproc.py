"""Statistics provider 'extproc' (core/statistics/extproc_provider.py): external programs from the snapshot of
core/ext_process/manager.ExtProcessManager (fake), the optional hourly ring (counting patch to DEV-Direwolf)
and the view in the statistics window."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.extproc_provider import ExtProcStatProvider, make
from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.hub import StatisticsHub
from core.statistics.types import Query
from stats_facade_fake import stats_facade

H0 = hour_start(1_800_000_000.0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def snap(name, state, uptime=0.0, restarts=0, last_rc=None, profile='direwolf'):
    return dict(name=name, profile=profile, state=state, own=state != 'foreign', ready=state == 'running',
                pid=None, uptime=uptime, last_rc=last_rc, last_error='/opt/secret/path missing',
                restarts=restarts, restarts_window=0, next_restart_in=None)


class FakeManager:
    def __init__(self, ring=None):
        self._snap = [snap('dw-vhf', 'running', uptime=7300.4, restarts=2, last_rc=1),
                      snap('dw-hf', 'given_up', restarts=5, last_rc=-11),
                      snap('soundmodem', 'foreign', profile='generic')]
        self._gen = {'dw-vhf': 3, 'dw-hf': 6, 'soundmodem': 0}
        if ring is not None:
            self.stat_hourly = ring

    def snapshot(self):
        return [dict(s) for s in self._snap]

    def get_instance(self, name):
        return SimpleNamespace(generation=self._gen[name])


def filled_ring(clock):
    ring = HourlyCounters(clock=clock)
    ring.add('start:dw-vhf')
    ring.add('crash:dw-vhf')
    ring.add('restart:dw-vhf')
    ring.add('up_s:dw-vhf', 3540.5)
    ring.add('start:dw-hf')
    clock.now += 3600
    ring.add('crash:dw-hf', 5)
    ring.add('restart:dw-hf', 4)
    ring.add('fail:dw-hf')
    ring.add('up_s:dw-vhf', 3600)
    ring.add('up_s:dw-old', 60)                 # instance no longer configured
    return ring


class TestExtProcProvider(unittest.TestCase):
    def setUp(self):
        self.now = H0 + 2 * 3600 + 30
        self.mgr = FakeManager(ring=filled_ring(Clock(H0 + 60)))
        self.prov = ExtProcStatProvider(get_manager=lambda: self.mgr, clock=lambda: self.now)

    def test_available_and_entities(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertEqual(ExtProcStatProvider(get_manager=lambda: None).available(), (False, 'stat_no_extproc'))
        empty = SimpleNamespace(snapshot=lambda: [])
        self.assertEqual(ExtProcStatProvider(get_manager=lambda: empty).available(), (False, 'stat_no_extproc'))
        self.assertEqual([e.id for e in self.prov.entities('instance')],
                         ['dw-vhf', 'dw-hf', 'soundmodem', 'dw-old'])

    def test_table_with_ring(self):
        table = self.prov.table('instances', H0, self.now)
        rows = {r[0]: r for r in table.rows}
        self.assertEqual(rows['dw-vhf'], ['dw-vhf', 'direwolf', 'stat_ext_state_running', 7300, 1, 1, 1, 0, 7140,
                                          '1'])
        self.assertEqual(rows['dw-hf'][2:9], ['stat_ext_state_given_up', '', 1, 4, 5, 1, 0])
        self.assertEqual(rows['dw-hf'][9], '-11')
        self.assertEqual(rows['soundmodem'][2], 'stat_ext_state_foreign')
        self.assertEqual(rows['dw-old'][1:4], ['', 'stat_ext_state_removed', ''])
        self.assertIsNone(table.total)          # WEB-76: the KPIs crashes / restarts; runtime was summed
        self.assertNotIn('secret', repr(table.rows))                    # last_error never shown
        past = {r[0]: r for r in self.prov.table('instances', H0, H0 + 3600).rows}
        self.assertEqual(past['dw-vhf'][3], '')                         # no 'up now' for a past period
        self.assertEqual(past['dw-hf'][6], 0)

    def test_table_without_ring(self):
        prov = ExtProcStatProvider(get_manager=lambda: FakeManager(), clock=lambda: self.now)
        rows = {r[0]: r for r in prov.table('instances', self.now - 60, self.now).rows}
        self.assertEqual(rows['dw-vhf'][4:9], [1, 2, '', '', ''])        # starts = generation - restarts
        self.assertEqual(rows['dw-hf'][4:6], [1, 5])
        self.assertIsNone(prov.table('instances', H0 - 86400, H0))
        kpis = {k.id: (k.title_key, k.value) for k in prov.kpis(self.now - 60, self.now)}
        self.assertEqual(kpis['restarts'], ('stat_k_ext_restarts_start', 7.0))
        self.assertIsNone(prov.series(Query(['crashes'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(prov.coverage(), {})

    def test_series(self):
        res = self.prov.series(Query(['crashes', 'uptime', 'failures'], H0, H0 + 3 * 3600, resolution='hour'))
        by = {(s.metric_id, s.entity_id): s.values for s in res.series}
        self.assertEqual(by[('crashes', 'dw-hf')], [0.0, 5.0, None])
        self.assertEqual(by[('uptime', 'dw-vhf')], [3540.5, 3600.0, None])
        self.assertEqual(by[('uptime', 'dw-old')], [0.0, 60.0, None])
        self.assertEqual(by[('failures', 'dw-hf')], [0.0, 1.0, None])
        day = self.prov.series(Query(['uptime'], H0, H0 + 3 * 3600, entity_ids=['dw-vhf'], resolution='day'))
        self.assertEqual([s.entity_id for s in day.series], ['dw-vhf'])
        self.assertEqual(sum(v or 0 for v in day.series[0].values), 7140.5)
        self.assertEqual(self.prov.coverage()['hour'], H0)

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis, {'instances': 3.0, 'running': 2.0, 'crashes': 6.0, 'restarts': 5.0})

    def test_broken_manager(self):
        bad = SimpleNamespace(snapshot=lambda: 1 / 0, get_instance=lambda n: 1 / 0)
        prov = ExtProcStatProvider(get_manager=lambda: bad, clock=lambda: self.now)
        self.assertEqual(prov.available(), (False, 'stat_no_extproc'))
        self.assertEqual(prov.table('instances', self.now - 60, self.now).rows, [])
        mgr = FakeManager()
        mgr.get_instance = lambda n: 1 / 0
        prov = ExtProcStatProvider(get_manager=lambda: mgr, clock=lambda: self.now)
        self.assertEqual(prov.table('instances', self.now - 60, self.now).rows[0][4], '')

    def test_snapshot_and_make(self):
        self.assertEqual(self.prov.snapshot().state['extproc']['dw-hf'], {'state': 'given_up', 'restarts': 5})
        self.assertIsNone(make(None))
        self.assertIsNone(make(SimpleNamespace()))
        self.assertIsInstance(make(SimpleNamespace(get_ext_process=lambda: None)), ExtProcStatProvider)


class TestExtProcWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        mgr = FakeManager(ring=filled_ring(Clock(time.time() - 1800)))
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(ExtProcStatProvider(get_manager=lambda: mgr))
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
        self.assertTrue(self.win.model.select('extproc', 'overview'))
        self.win.model.set_period('24h')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['dw-hf', 'dw-old', 'dw-vhf', 'soundmodem'])
        tree = self.win._widgets[max(self.win._widgets)].tree.tree
        rows = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertEqual(len(rows), 4)                                  # 4 programs (WEB-76: no total)
        self.assertNotIn('stat_ext_state', ' '.join(str(v) for r in rows for v in r))
        self.assertTrue(self.win._widgets[1].fig.axes[0].patches)       # runtime per program


if __name__ == '__main__':
    unittest.main()
