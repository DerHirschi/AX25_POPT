"""
PRIO 69 S3: automation rules with a time trigger as observe entries in the planner
(automation/plan_provider.py, RuleEngine.on_result, AutomationManager wiring).
"""
import shutil
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

from automation.manager import AutomationManager
from automation.plan_provider import RuleProvider, plan_rule
from automation.rules import Facts, RuleEngine, SendBrake
from schedule.plan_rules import DailyRule, WindowRule
from schedule.planner import ERROR, KIND_RULE, MODE_OBSERVE, OK, SKIPPED, Planner

T0 = datetime(2026, 12, 22, 9, 0).timestamp()          # Tuesday 09:00 local


class Clock:
    def __init__(self, t=T0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def dt(self):
        return datetime.fromtimestamp(self.t)


def r_time(rid='morning', at='09:30', days=None, name='', enabled=True, actions=None):
    trig = {'type': 'time', 'at': at}
    if days is not None:
        trig['days'] = days
    return {'id': rid, 'name': name, 'enabled': enabled, 'trigger': trig,
            'actions': actions if actions is not None else [{'type': 'var', 'name': 'x', 'on': '1'}]}


def r_window(rid='night', start='22:00', end='06:00'):
    return {'id': rid, 'trigger': {'type': 'window', 'from': start, 'to': end},
            'actions': [{'type': 'var', 'name': 'n', 'on': '1', 'off': '0'}]}


def r_gpio(rid='door'):
    return {'id': rid, 'trigger': {'type': 'gpio_level', 'pin': 23, 'level': True},
            'actions': [{'type': 'var', 'name': 'd', 'on': '1'}]}


def planner(clock):
    p = Planner(clock=clock)
    p.bind_owner()                                      # this thread is the core tasker
    return p


class TestEngineResult(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.calls, self.results = [], []
        self.ex = {'var': lambda a, e, r: self.calls.append((r['id'], e)),
                   'beacon': lambda a, e, r: self.calls.append((r['id'], 'beacon', e))}

    def engine(self, rules, listen=True):
        eng = RuleEngine(rules, facts=Facts(now=self.clock.dt), executors=self.ex, clock=self.clock,
                         brake=SendBrake(clock=self.clock))
        if listen:
            eng.on_result = lambda rule, res, why: self.results.append((rule['id'], res, why))
        return eng

    def test_default_has_no_listener(self):
        self.assertIsNone(RuleEngine([]).on_result)

    def test_ok_on_activation_only(self):
        eng = self.engine([r_window('w', '08:00', '10:00')])
        eng.tick()
        eng.tick()
        self.clock.t += 2 * 3600                       # 11:00, window closed: 'off'
        eng.tick()
        self.assertEqual(self.results, [('w', OK, '')])

    def test_send_brake_is_skipped(self):
        rule = r_window('w', '08:00', '10:00')
        rule['actions'] = [{'type': 'beacon', 'beacon_id': 'B1'}]
        eng = self.engine([rule])
        eng.tick()                                      # first send: allowed
        self.clock.t += 60
        eng.set_rules([])                               # rule ends ...
        eng.set_rules([rule])                           # ... and starts new within the 600 s gap
        eng.tick()
        self.assertEqual(self.results, [('w', OK, ''), ('w', SKIPPED, 'send_brake')])
        self.assertEqual(self.calls, [('w', 'beacon', 'on')])

    def test_exception_is_error(self):
        self.ex['var'] = lambda a, e, r: 1 / 0
        eng = self.engine([r_window('w', '08:00', '10:00')])
        with self.assertLogs(level='ERROR'):
            eng.tick()
        self.assertEqual(self.results, [('w', ERROR, 'var: ZeroDivisionError')])

    def test_listener_error_does_not_stop_rules(self):
        eng = self.engine([r_window('a', '08:00', '10:00'), r_window('b', '08:00', '10:00')], listen=False)
        eng.on_result = lambda *a: 1 / 0
        with self.assertLogs(level='ERROR'):
            eng.tick()
        self.assertEqual(self.calls, [('a', 'on'), ('b', 'on')])

    def test_same_actions_with_and_without_listener(self):
        rules = [r_window('w', '08:00', '10:00'), r_time('t', '09:00')]
        eng = self.engine(rules, listen=False)
        eng.tick()
        without = list(self.calls)
        self.calls.clear()
        self.engine(rules).tick()
        self.assertEqual(self.calls, without)
        self.assertEqual(len(without), 2)


class TestProviderEntries(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.rules = [r_time('m', '09:30', name='Morgenbake'), r_window('n'), r_gpio('door'),
                      r_time('off', '12:00', enabled=False), r_time('we', '10:00', days=[5, 6])]
        self.prov = RuleProvider(lambda: self.rules, self.clock)

    def test_only_time_triggers(self):
        eids = [e['eid'] for e in self.prov.entries()]
        self.assertEqual(eids, ['rule:m', 'rule:n', 'rule:off', 'rule:we'])

    def test_entry_fields(self):
        ent = {e['eid']: e for e in self.prov.entries()}
        m = ent['rule:m']
        self.assertEqual((m['kind'], m['mode'], m['title'], m['enabled']), (KIND_RULE, MODE_OBSERVE, 'Morgenbake', True))
        self.assertIsInstance(m['rule'], DailyRule)
        self.assertEqual(m['rule'].next_due(), datetime(2026, 12, 22, 9, 30).timestamp())
        self.assertIsInstance(ent['rule:n']['rule'], WindowRule)
        self.assertEqual(ent['rule:n']['title'], 'n')
        self.assertFalse(ent['rule:off']['enabled'])
        self.assertEqual(ent['rule:we']['rule'].next_due(), datetime(2026, 12, 26, 10, 0).timestamp())

    def test_plan_rule_none_for_other_triggers(self):
        self.assertIsNone(plan_rule(r_gpio(), self.clock))
        self.assertIsNone(plan_rule({'id': 'x'}, self.clock))
        self.assertIsNone(plan_rule(None, self.clock))

    def test_broken_getter(self):
        prov = RuleProvider(lambda: 1 / 0, self.clock)
        with self.assertLogs(level='ERROR'):
            self.assertEqual(prov.entries(), [])


class TestProviderInPlanner(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.rules = [r_time('m', '09:30'), r_gpio('door')]
        self.prov = RuleProvider(lambda: self.rules, self.clock)
        self.planner = planner(self.clock)

    def test_attach_shows_entry(self):
        self.assertIsNone(self.prov.planner)
        self.assertTrue(self.prov.attach(self.planner))
        self.assertTrue(self.prov.attach(self.planner))          # twice: still one provider
        rows = self.planner.upcoming(10)
        self.assertEqual([r['eid'] for r in rows], ['rule:m'])
        self.assertEqual(rows[0]['next_due'], datetime(2026, 12, 22, 9, 30).timestamp())
        self.assertEqual(rows[0]['rule_text'], 'täglich 09:30')

    def test_report_goes_to_history_and_next_date(self):
        self.prov.attach(self.planner)
        self.clock.t = datetime(2026, 12, 22, 9, 30, 5).timestamp()
        self.prov.on_result({'id': 'm'}, OK, '')
        hist = self.planner.history(5)
        self.assertEqual([(h['eid'], h['result']) for h in hist], [('rule:m', OK)])
        self.assertEqual(self.planner.entry('rule:m')['next_due'], datetime(2026, 12, 23, 9, 30).timestamp())

    def test_skipped_reason(self):
        self.planner.set_cfg({'log_skips': True})
        self.prov.attach(self.planner)
        self.prov.on_result({'id': 'm'}, SKIPPED, 'send_brake')
        hist = self.planner.history(5)
        self.assertEqual((hist[0]['result'], hist[0]['reason']), (SKIPPED, 'send_brake'))

    def test_untimed_rule_result_ignored(self):
        self.prov.attach(self.planner)
        self.prov.on_result({'id': 'door'}, OK, '')
        self.prov.on_result(None, OK, '')
        self.assertEqual(self.planner.history(5), [])

    def test_unknown_result_is_error(self):
        self.prov.attach(self.planner)
        self.prov.on_result({'id': 'm'}, 'strange', 'x')    # the planner may log it; not checked here
        self.assertEqual(self.planner.history(1)[0]['result'], ERROR)

    def test_not_attached_to_a_mock(self):
        from unittest import mock
        self.assertFalse(self.prov.attach(mock.MagicMock()))         # register() gives a Mock, not True
        self.assertFalse(self.prov.attach(object()))
        self.assertIsNone(self.prov.planner)

    def test_no_planner_no_report(self):
        self.prov.on_result({'id': 'm'}, OK, '')                  # must not raise
        self.prov.sync()

    def test_sync_refreshes_only_on_change(self):
        self.prov.attach(self.planner)
        gen = self.planner.generation()
        self.prov.sync()
        self.assertEqual(self.planner.generation(), gen)
        self.rules.append(r_window('n'))
        self.prov.sync()
        self.assertEqual({r['eid'] for r in self.planner.upcoming(10)}, {'rule:m', 'rule:n'})
        self.rules[:] = [r_gpio('door')]
        self.prov.sync()
        self.assertEqual(self.planner.upcoming(10, include_disabled=True), [])

    def test_unchanged_rule_keeps_counters(self):
        self.prov.attach(self.planner)
        self.prov.on_result({'id': 'm'}, OK, '')
        self.rules.append(r_window('n'))
        self.prov.sync()
        self.assertEqual(self.planner.entry('rule:m')['run_count'], 1)


class _Tasker:
    def __init__(self, plan):
        self._plan = plan

    def get_planner(self):
        return self._plan


class TestManagerWiring(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.planner = planner(self.clock)
        self.ph = SimpleNamespace(get_scheduled_tasker=lambda: _Tasker(self.planner))

    def manager(self, ph):
        tmp = tempfile.mkdtemp(prefix='auto_plan_')
        self.addCleanup(shutil.rmtree, tmp, True)
        return AutomationManager(get_port_handler=lambda: ph, clock=self.clock, now=self.clock.dt, cfg={},
                                 data_dir=tmp)

    def test_registers_and_shows_own_timed_rules(self):
        man = self.manager(self.ph)
        man.set_user_rules([r_time('m', '09:30'), r_gpio('door')])
        man.tick()
        self.assertIs(man.plan_provider.planner, self.planner)
        self.assertEqual([r['eid'] for r in self.planner.upcoming(10)], ['rule:m'])
        man.set_user_rules([r_time('m', '10:30')])
        man.tick()
        self.assertEqual(self.planner.upcoming(10)[0]['next_due'], datetime(2026, 12, 22, 10, 30).timestamp())

    def test_rule_firing_reports(self):
        man = self.manager(self.ph)
        man.set_user_rules([r_time('m', '09:30')])
        man.tick()
        self.clock.t = datetime(2026, 12, 22, 9, 30, 10).timestamp()
        man.tick()
        self.assertEqual([(h['eid'], h['result']) for h in self.planner.history(5)], [('rule:m', OK)])

    def test_without_scheduler_nothing_changes(self):
        for ph in (None, SimpleNamespace(), SimpleNamespace(get_scheduled_tasker=lambda: None)):
            man = self.manager(ph)
            man.set_user_rules([r_time('m', '09:30')])
            man.tick()
            man.tick()
            self.assertIsNone(man.plan_provider.planner)
            self.assertEqual([r['id'] for r in man.engine.rules()], ['m'])

    def test_late_scheduler_is_found(self):
        box = {'t': None}
        man = self.manager(SimpleNamespace(get_scheduled_tasker=lambda: box['t']))
        man.set_user_rules([r_time('m', '09:30')])
        man.tick()
        self.assertIsNone(man.plan_provider.planner)
        box['t'] = _Tasker(self.planner)
        man.tick()
        self.assertEqual([r['eid'] for r in self.planner.upcoming(10)], ['rule:m'])

    def test_broken_scheduler_does_not_stop_rules(self):
        def boom():
            raise RuntimeError('x')
        man = self.manager(SimpleNamespace(get_scheduled_tasker=boom))
        man.set_user_rules([r_time('m', '09:00', actions=[{'type': 'var', 'name': 'v', 'on': '1'}])])
        with self.assertLogs(level='ERROR'):
            man.tick()
        self.assertIsNone(man.plan_provider.planner)

    def test_mock_port_handler(self):
        from unittest import mock
        man = self.manager(mock.MagicMock())
        man.set_user_rules([r_time('m', '09:30')])
        man.tick()
        self.assertIsNone(man.plan_provider.planner)

    def test_one_beacon_key(self):
        from automation import manager
        from schedule import plan_ids
        self.assertIs(manager.beacon_key, plan_ids.beacon_key)

    def test_no_rules_no_entries(self):
        man = self.manager(self.ph)
        man.tick()
        self.assertIs(man.plan_provider.planner, self.planner)
        self.assertEqual(self.planner.upcoming(10, include_disabled=True), [])


if __name__ == '__main__':
    unittest.main()
