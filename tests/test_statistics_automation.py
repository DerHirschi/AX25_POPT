"""Statistics provider 'automation' (core/statistics/automation_provider.py): rules of the automation from
the real RuleEngine (automation/rules.py) in a fake manager, the optional hourly ring (counting patch to
DEV-Plan-Automation) and the views in the statistics window."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from automation.rules import RuleEngine, SendBrake
from core.statistics.automation_provider import AutomationStatProvider, make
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


def rules():
    return [
        {'id': 'door', 'name': 'Door', 'trigger': {'type': 'cli', 'command': 'DOOR'},
         'actions': [{'type': 'var', 'name': 'door'}, {'type': 'beacon', 'beacon_id': 'b1'}]},
        {'id': 'fan', 'name': 'Fan', 'trigger': {'type': 'cli', 'command': 'FAN'},
         'actions': [{'type': 'var', 'name': 'fan'}]},
        {'id': 'night', 'enabled': False, 'trigger': {'type': 'window', 'from': '22:00', 'to': '06:00'},
         'actions': [{'type': 'sysop_msg', 'text': 'x'}]},
    ]


def manager(clock, ring=True):
    eng = RuleEngine(rules(), executors={'var': lambda a, e, r: None, 'beacon': lambda a, e, r: None},
                     clock=clock, brake=SendBrake(clock=clock))
    eng.fire('cli', 'FAN')
    eng.tick()                                  # 'fan' active now
    eng.brake.denied = 4
    mgr = SimpleNamespace(engine=eng)
    if ring:
        rc = Clock(H0 + 60)
        mgr.stat_hourly = HourlyCounters(clock=rc)
        mgr.stat_hourly.add('fired:door', 3)
        mgr.stat_hourly.add('action:beacon', 2)
        mgr.stat_hourly.add('action:var', 3)
        mgr.stat_hourly.add('brake:door')
        rc.now += 3600
        mgr.stat_hourly.add('fired:fan')
        mgr.stat_hourly.add('fired:old')        # rule no longer there
        mgr.stat_hourly.add('action_error:var')
    return mgr


class TestAutomationProvider(unittest.TestCase):
    def setUp(self):
        self.now = H0 + 2 * 3600 + 30
        self.mgr = manager(lambda: self.now)
        self.prov = AutomationStatProvider(get_automation=lambda: self.mgr, clock=lambda: self.now)

    def test_available_and_entities(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertEqual(AutomationStatProvider(get_automation=lambda: None).available(),
                         (False, 'stat_no_automation'))
        empty = SimpleNamespace(engine=RuleEngine([]))
        self.assertEqual(AutomationStatProvider(get_automation=lambda: empty).available(),
                         (False, 'stat_no_automation_rules'))
        self.assertEqual([(e.id, e.label) for e in self.prov.entities('rule')],
                         [('door', 'Door'), ('fan', 'Fan'), ('night', 'night'), ('old', 'old')])
        self.assertEqual([e.id for e in self.prov.entities('action')], ['var', 'beacon', 'sysop_msg'])

    def test_rules_table(self):
        table = self.prov.table('rules', H0, self.now)
        rows = {r[0]: r for r in table.rows}
        self.assertEqual(rows['Door'], ['Door', 'cli', 'stat_auto_state_idle', 2, 3, 1])
        self.assertEqual(rows['Fan'][2:], ['stat_auto_state_active', 1, 1, 0])
        self.assertEqual(rows['night'][2], 'stat_auto_state_off')
        self.assertEqual(rows['old'][1:], ['', 'stat_auto_state_removed', 0, 1, 0])
        self.assertIsNone(table.total)          # WEB-76: the KPIs fired / brake show the sums
        past = self.prov.table('rules', H0, H0 + 3600)                  # ring: past periods work
        self.assertEqual({r[0]: r[4] for r in past.rows}['Door'], 3)

    def test_actions_table(self):
        rows = {r[0]: r for r in self.prov.table('actions', H0, self.now).rows}
        self.assertEqual(rows['beacon'], ['beacon', 'stat_auto_radio_yes', 1, 2, 0])
        self.assertEqual(rows['var'], ['var', 'stat_auto_radio_no', 2, 3, 1])

    def test_series(self):
        res = self.prov.series(Query(['fired', 'actions', 'action_errors'], H0, H0 + 3 * 3600, resolution='hour'))
        by = {(s.metric_id, s.entity_id): s.values for s in res.series}
        self.assertEqual(by[('fired', 'door')], [3.0, 0.0, None])
        self.assertEqual(by[('fired', 'old')], [0.0, 1.0, None])
        self.assertEqual(by[('actions', 'beacon')], [2.0, 0.0, None])
        self.assertEqual(by[('action_errors', 'var')], [0.0, 1.0, None])
        self.assertNotIn(('fired', 'beacon'), by)
        only = self.prov.series(Query(['fired'], H0, H0 + 3600, entity_ids=['fan'], resolution='hour'))
        self.assertEqual([s.entity_id for s in only.series], ['fan'])
        self.assertEqual(self.prov.coverage()['hour'], H0)

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis, {'rules': 3.0, 'active': 1.0, 'fired': 5.0, 'brake': 1.0, 'actions': 5.0,
                                'action_errors': 1.0})

    def test_without_ring(self):
        prov = AutomationStatProvider(get_automation=lambda: manager(lambda: self.now, ring=False),
                                      clock=lambda: self.now)
        self.assertIsNone(prov.series(Query(['fired'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(prov.coverage(), {})
        kpis = {k.id: (k.title_key, k.value) for k in prov.kpis(self.now - 3600, self.now)}
        self.assertEqual(kpis['brake'], ('stat_k_auto_brake_start', 4.0))
        self.assertEqual(prov.table('rules', self.now - 60, self.now).rows[0][4:], ['', ''])
        self.assertIsNone(prov.table('rules', H0 - 86400, H0))
        self.assertEqual([k.id for k in prov.kpis(H0 - 86400, H0)], [])

    def test_broken_parts(self):
        mgr = SimpleNamespace(engine=SimpleNamespace(rules=lambda: 1 / 0, is_active=lambda rid: 1 / 0))
        prov = AutomationStatProvider(get_automation=lambda: mgr, clock=lambda: self.now)
        self.assertEqual(prov.available(), (False, 'stat_no_automation_rules'))
        self.assertEqual([k.id for k in prov.kpis(self.now - 60, self.now)], ['rules', 'active'])
        self.assertIsNone(AutomationStatProvider(get_automation=lambda: 1 / 0).table('rules', 0, 0))

    def test_snapshot_and_make(self):
        self.assertEqual(self.prov.snapshot().state['automation'], {'rules': 3, 'active': 1, 'brake_denied': 4})
        self.assertIsNone(make(None))
        core = SimpleNamespace()
        prov = make(core)                       # not wired in yet: asks again later
        self.assertEqual(prov.available(), (False, 'stat_no_automation'))
        core.get_automation = lambda: self.mgr
        self.assertTrue(prov.available()[0])
        self.assertTrue(make(SimpleNamespace(get_automation=lambda: self.mgr)).available()[0])


class TestAutomationWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        mgr = manager(time.time)
        ring = HourlyCounters()
        for name, n in (('fired:door', 2), ('fired:fan', 1), ('brake:door', 1), ('action:var', 3),
                        ('action:beacon', 1), ('action_error:var', 1)):
            ring.add(name, n)
        mgr.stat_hourly = ring
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(AutomationStatProvider(get_automation=lambda: mgr))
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

    def _table_cells(self):
        tree = self.win._widgets[max(self.win._widgets)].tree.tree
        return [tree.item(i, 'values') for i in tree.get_children()]

    def test_every_view_loads(self):
        expect = {'rules': ['door', 'fan', 'night'], 'actions': ['beacon', 'sysop_msg', 'var']}
        for view in ('rules', 'actions'):
            self.assertTrue(self.win.model.select('automation', view))
            self.win.model.set_period('24h')
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
            self.assertEqual(sorted([e.id for e in self.win._entity_list]), expect[view])
            cells = ' '.join(str(v) for row in self._table_cells() for v in row)
            self.assertNotIn('stat_auto_', cells)                       # unit 'key' translated
            self.assertTrue(self.win._widgets[1].fig.axes[0].patches)   # bars per entity
        self.assertEqual(len(self._table_cells()), 3)                    # 3 action types (WEB-76: no total)


if __name__ == '__main__':
    unittest.main()
