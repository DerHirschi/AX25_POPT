"""
PRIO 53 X-G2: rule action dx_mode (start/stop) and condition 'DX mode active'; X-G3: trigger dx_mode from the
DX mode events (add_dx_mode_listener) (automation/rules.py,
automation/manager.py, automation/rules_store.py). The DX mode itself is core/dx_mode.py (DEV-Core).
"""
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation import rules_store as rs
from automation.manager import AutomationManager
from automation.sensors import SensorStore


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeDx:
    """ the part of core/dx_mode.DxMode the automation uses """

    def __init__(self):
        self.ports, self.by, self.calls = frozenset(), '', []
        self.listeners = []

    def add_dx_mode_listener(self, fnc):
        if fnc not in self.listeners:
            self.listeners.append(fnc)

    def remove_dx_mode_listener(self, fnc):
        self.listeners = [f for f in self.listeners if f != fnc]

    def emit(self, on, by, ports):
        for fnc in self.listeners:
            fnc({'event': 'dx_mode', 'on': on, 'by': by, 'ports': list(ports)})

    def start(self, ports=None, by='hand', max_min=None):
        self.calls.append(('start', ports, by, max_min))
        self.ports = self.ports | frozenset(ports or [1])
        self.by = self.by or by
        return True

    def stop(self, by='hand', reason=''):
        self.calls.append(('stop', by))
        was, self.ports, self.by = bool(self.ports), frozenset(), ''
        return was

    def status(self):
        return {'ports': sorted(self.ports), 'by': self.by}

    def active_ports(self):
        return self.ports

    def is_active(self, port_id):
        return port_id in self.ports


def rule(rid='r', trigger=None, actions=None, **kw):
    out = {'id': rid, 'name': 'DX', 'enabled': True,
           'trigger': trigger or {'type': 'cli', 'command': 'DX'},
           'actions': actions if actions is not None else [{'type': 'dx_mode'}]}
    out.update(kw)
    return out


class Base(unittest.TestCase):
    def make(self, dx, *rules):
        self.ph = SimpleNamespace(get_dx_mode=lambda: dx)
        self.store = SensorStore()
        man = AutomationManager(get_port_handler=lambda: self.ph, clock=Clock(), store=self.store,
                                cfg=SimpleNamespace())          # no stored rules here
        man.set_user_rules(list(rules))
        return man

    @staticmethod
    def fire(man, command='DX'):
        man.engine.fire('cli', command)
        man.tick()
        man.tick()                  # event trigger: 'off' of the rule in the next tick


class TestValidate(unittest.TestCase):
    def test_valid(self):
        act = {'type': 'dx_mode', 'on': True, 'ports': [1, 2], 'max_min': 60, 'follow': True}
        state = {'type': 'alarm', 'alarm': 'sysop'}
        self.assertEqual(R.validate_rule(rule(trigger=state, actions=[act]))[0], [])
        self.assertEqual(rs.check_rule(rule(trigger=state, actions=[act])), [])
        cond = {'type': 'dx_mode', 'active': False, 'port': 1}
        self.assertEqual(rs.check_rule(rule(condition=cond, actions=[{'type': 'var', 'name': 'v'}])), [])

    def test_follow_needs_a_state_trigger(self):
        # Fehlerjagd R42: with an event trigger the rule is active for one tick, so 'follow' ended the
        # DX mode 0.5 s after the start
        act = {'type': 'dx_mode', 'follow': True}
        for trig in ({'type': 'cli', 'command': 'DX'}, {'type': 'time', 'at': '08:00'},
                     {'type': 'gpio_edge', 'pin': 5}, {'type': 'mqtt', 'topic': 'popt/dx'}):
            with self.subTest(trig=trig['type']):
                errors = R.validate_rule(rule(trigger=trig, actions=[act]))[0]
                self.assertTrue(any('state trigger' in e for e in errors), errors)
        for ok in ({'type': 'dx_mode'}, {'type': 'dx_mode', 'follow': False},
                   {'type': 'dx_mode', 'on': False, 'follow': True}):
            with self.subTest(ok=ok):
                self.assertEqual(R.validate_rule(rule(actions=[ok]))[0], [])

    def test_invalid(self):
        for bad in ({'on': 'yes'}, {'ports': [True]}, {'ports': 1}, {'max_min': 2}, {'max_min': 999},
                    {'max_min': float('nan')}, {'follow': 1}):
            with self.subTest(bad=bad):
                self.assertTrue(R.validate_rule(rule(actions=[dict(type='dx_mode', **bad)]))[0])
        self.assertTrue(rs.schema_errors(rule(actions=[{'type': 'dx_mode', 'text': 'x'}])))
        self.assertTrue(R.validate_rule(rule(condition={'type': 'dx_mode', 'active': 'on'}))[0])

    def test_not_a_radio_action(self):
        self.assertFalse(R.is_radio_rule(rule()))
        mqtt = rule(trigger={'type': 'mqtt', 'topic': 'dx'})
        self.assertEqual(R.validate_rule(mqtt)[0], [])               # no mqtt_radio_ok needed

    def test_ports_must_exist_here(self):
        act = {'type': 'dx_mode', 'ports': [1, 7]}
        errors = rs.check_rule(rule(actions=[act]), port_ok=lambda p: p == 1)
        self.assertEqual(errors, ['DX mode: port 7 does not exist here'])
        cond = rule(condition={'type': 'dx_mode', 'port': 9}, actions=[{'type': 'var', 'name': 'v'}])
        self.assertEqual(rs.check_rule(cond, port_ok=lambda p: p == 1), ['DX mode: port 9 does not exist here'])

    def test_stored_and_imported(self):
        raw = {'version': 1, 'rules': [rule(actions=[{'type': 'dx_mode', 'ports': [1]}])]}
        out, rejected = rs.for_import(raw, None, port_ok=lambda p: True)
        self.assertEqual(rejected, [])
        self.assertEqual((out['rules'][0]['enabled'], out['rules'][0]['imported']), (False, True))


class TestAction(Base):
    def test_start_by_rule(self):
        dx = FakeDx()
        man = self.make(dx, rule(actions=[{'type': 'dx_mode', 'ports': [2], 'max_min': 30}]))
        self.fire(man)
        self.assertEqual(dx.calls, [('start', [2], 'rule:r', 30)])     # 'off' of the event rule: stays on
        self.assertEqual(dx.status()['by'], 'rule:r')

    def test_default_ports_from_settings(self):
        dx = FakeDx()
        self.fire(self.make(dx, rule()))
        self.assertEqual(dx.calls, [('start', None, 'rule:r', None)])

    def test_stop_only_what_a_rule_started(self):
        for owner, stopped in (('rule:other', True), ('hand', False), ('cli:MD1ABC', False), ('dx_alarm', False)):
            with self.subTest(owner=owner):
                dx = FakeDx()
                dx.ports, dx.by = frozenset([1]), owner
                man = self.make(dx, rule(actions=[{'type': 'dx_mode', 'on': False}]))
                if stopped:
                    self.fire(man)
                else:
                    with self.assertLogs(level='INFO') as logs:
                        self.fire(man)
                    self.assertIn('left on', '\n'.join(logs.output))
                self.assertEqual(dx.calls, [('stop', 'rule:r')] if stopped else [])

    def test_follow_ends_with_the_rule(self):
        dx = FakeDx()
        state = {'on': True}
        man = self.make(dx, rule(trigger={'type': 'alarm', 'alarm': 'sysop'},
                                 actions=[{'type': 'dx_mode', 'follow': True}]))
        man.engine.facts.alarms = lambda name: state['on']
        man.tick()
        self.assertEqual(dx.status()['by'], 'rule:r')
        state['on'] = False
        man.tick()
        self.assertEqual(dx.calls[-1], ('stop', 'rule:r'))

    def test_follow_never_ends_a_hand_start(self):
        dx = FakeDx()
        dx.ports, dx.by = frozenset([1]), 'hand'
        state = {'on': True}
        man = self.make(dx, rule(trigger={'type': 'alarm', 'alarm': 'sysop'},
                                 actions=[{'type': 'dx_mode', 'follow': True}]))
        man.engine.facts.alarms = lambda name: state['on']
        man.tick()
        state['on'] = False
        with self.assertLogs(level='INFO'):
            man.tick()
        self.assertNotIn(('stop', 'rule:r'), dx.calls)
        self.assertEqual(dx.status()['by'], 'hand')

    def test_without_dx_mode(self):
        man = self.make(None, rule())
        with self.assertLogs(level='WARNING') as logs:
            self.fire(man)
        self.assertIn('no DX mode here', '\n'.join(logs.output))


class TestCondition(Base):
    def run_cond(self, dx, cond):
        man = self.make(dx, rule(condition=cond, actions=[{'type': 'var', 'name': 'dxv', 'on': 'ja'}]))
        man.engine.fire('cli', 'DX')
        man.tick()
        return self.store.value('dxv') == 'ja'

    def test_active(self):
        dx = FakeDx()
        dx.ports = frozenset([1])
        self.assertTrue(self.run_cond(dx, {'type': 'dx_mode', 'active': True}))
        self.assertTrue(self.run_cond(dx, {'type': 'dx_mode', 'port': 1}))
        self.assertFalse(self.run_cond(dx, {'type': 'dx_mode', 'port': 2}))
        self.assertTrue(self.run_cond(dx, {'type': 'dx_mode', 'active': False, 'port': 2}))

    def test_inactive(self):
        dx = FakeDx()
        self.assertFalse(self.run_cond(dx, {'type': 'dx_mode'}))
        self.assertTrue(self.run_cond(dx, {'type': 'dx_mode', 'active': False}))

    def test_unknown_is_never_met(self):
        self.assertFalse(self.run_cond(None, {'type': 'dx_mode', 'active': False}))
        self.assertFalse(self.run_cond(None, {'type': 'dx_mode', 'active': True}))


class TestTrigger(Base):
    VAR = [{'type': 'var', 'name': 'dxv', 'on': 'ja'}]

    def man_with(self, dx, trig, actions=None):
        man = self.make(dx, rule(trigger=dict(type='dx_mode', **trig), actions=actions or self.VAR))
        man.tick()                                  # subscribes the listener
        return man

    def fired(self, man, dx, on=True, by='hand', ports=(1,)):
        self.store.set('dxv', 'nein', 'text', 'rules')
        dx.emit(on, by, ports)
        man.tick()
        return self.store.value('dxv') == 'ja'

    def test_on_and_off(self):
        dx = FakeDx()
        man = self.man_with(dx, {})
        self.assertEqual(len(dx.listeners), 1)
        self.assertTrue(self.fired(man, dx, on=True))
        self.assertFalse(self.fired(man, dx, on=False))
        man = self.man_with(dx, {'on': False})
        self.assertTrue(self.fired(man, dx, on=False))

    def test_by_and_port(self):
        dx = FakeDx()
        man = self.man_with(dx, {'by': 'dx_alarm', 'port': 2})
        self.assertFalse(self.fired(man, dx, by='hand', ports=[2]))
        self.assertFalse(self.fired(man, dx, by='dx_alarm', ports=[1]))
        self.assertTrue(self.fired(man, dx, by='dx_alarm', ports=[1, 2]))
        man = self.man_with(dx, {'by': 'cli'})
        self.assertTrue(self.fired(man, dx, by='cli:MD1ABC'))

    def test_event_trigger_once(self):
        dx = FakeDx()
        man = self.man_with(dx, {})
        self.assertTrue(self.fired(man, dx))
        self.store.set('dxv', 'nein', 'text', 'rules')
        man.tick()
        self.assertEqual(self.store.value('dxv'), 'nein')

    def test_no_switch_no_event(self):
        # Fehlerjagd R42: DxMode.start() on ports that are already on reports ports [] (nothing switched);
        # such an event must not count as "DX mode switched on"
        dx = FakeDx()
        man = self.man_with(dx, {})
        self.assertFalse(self.fired(man, dx, on=True, by='rule:other', ports=[]))
        self.assertTrue(self.fired(man, dx, on=True, by='rule:other', ports=[3]))
        self.assertFalse(R.RuleEngine._dx_match({}, 'r', {'on': True, 'by': 'hand'}))

    def test_no_dx_action_in_a_dx_triggered_rule(self):
        bad = rule(trigger={'type': 'dx_mode'}, actions=[{'type': 'dx_mode', 'on': False}])
        self.assertIn('no loops', ' '.join(R.validate_rule(bad)[0]))

    def test_own_switching_never_triggers(self):
        self.assertFalse(R.RuleEngine._dx_match({}, 'r', {'on': True, 'by': 'rule:r', 'ports': [1]}))
        self.assertTrue(R.RuleEngine._dx_match({}, 'r', {'on': True, 'by': 'rule:other', 'ports': [1]}))

    def test_schema(self):
        good = rule(trigger={'type': 'dx_mode', 'on': True, 'by': 'rule', 'port': 1}, actions=self.VAR)
        self.assertEqual(rs.check_rule(good, port_ok=lambda p: True), [])
        self.assertTrue(rs.check_rule(rule(trigger={'type': 'dx_mode', 'active': True}, actions=self.VAR)))
        self.assertTrue(rs.check_rule(rule(trigger={'type': 'dx_mode', 'by': 'bot'}, actions=self.VAR)))
        self.assertEqual(rs.check_rule(good, port_ok=lambda p: False), ['DX mode: port 1 does not exist here'])

    def test_listener_removed_on_stop(self):
        dx = FakeDx()
        man = self.man_with(dx, {})
        man.stop()
        self.assertEqual(dx.listeners, [])

    def test_queue_is_bounded(self):
        dx = FakeDx()
        man = self.man_with(dx, {})
        for _ in range(100):
            dx.emit(True, 'hand', [1])
        self.assertEqual(len(man._dx_queue), 32)


class TestCoreInterface(unittest.TestCase):
    def test_dx_mode_has_what_the_rules_use(self):
        from core.dx_mode import DxMode
        for name in ('start', 'stop', 'status', 'active_ports', 'is_active', 'add_dx_mode_listener',
                     'remove_dx_mode_listener'):
            self.assertTrue(callable(getattr(DxMode, name, None)), name)


if __name__ == '__main__':
    unittest.main()
