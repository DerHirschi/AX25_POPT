"""
Decisions Koordination 22.12. (R42 bug hunt b/c):
  b) the send brake survives a restart of PoPT, for every trigger (not only 'time');
  c) a rule that only got a new name (or description) is no change: no 'off', no second 'on'.
Fakes only, no PoPT start.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime

from automation.manager import BRAKE_STATE_FILE, AutomationManager
from automation.rules import RuleEngine, SendBrake
from automation.sensors import SensorStore


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def radio_rule(rid='b', trigger=None, **kw):
    out = {'id': rid, 'trigger': trigger or {'type': 'cli', 'command': 'GO'},
           'actions': [{'type': 'beacon', 'beacon_id': '0:MD1ABC>BEACON'}]}
    out.update(kw)
    return out


def var_rule(rid='v', **kw):
    out = {'id': rid, 'name': 'Alt', 'trigger': {'type': 'cli', 'command': 'GO'},
           'actions': [{'type': 'var', 'name': 'tv', 'on': 'ja', 'off': 'nein'}]}
    out.update(kw)
    return out


class BrakeStateTest(unittest.TestCase):
    def test_round_trip_keeps_it_closed(self):
        clock = Clock()
        brake = SendBrake(clock=clock)
        self.assertTrue(brake.allow(radio_rule(), 0)[0])
        saved = json.loads(json.dumps(brake.state()))           # as through the file
        clock.t += 60
        new = SendBrake(clock=clock)
        new.load_state(saved)
        self.assertEqual(new.allow(radio_rule(), 0), (False, 'interval 600 s'))
        clock.t += 600
        self.assertTrue(new.allow(radio_rule(), 0)[0])

    def test_counter_check_without_state_it_is_open(self):
        clock = Clock()
        SendBrake(clock=clock).allow(radio_rule(), 0)
        clock.t += 60
        self.assertTrue(SendBrake(clock=clock).allow(radio_rule(), 0)[0])

    def test_per_hour_and_global_survive(self):
        clock = Clock()
        brake = SendBrake(global_per_hour=3, clock=clock)
        fast = {'min_interval_s': 10, 'max_per_hour': 60}
        for i in range(3):
            self.assertTrue(brake.allow(radio_rule(f'r{i}', brake=fast), 0)[0])
        new = SendBrake(global_per_hour=3, clock=clock)
        new.load_state(brake.state())
        self.assertEqual(new.allow(radio_rule('x', brake=fast), 0), (False, '3/h for all rules'))
        clock.t += 3601
        new2 = SendBrake(global_per_hour=3, clock=clock)
        new2.load_state(brake.state())
        self.assertTrue(new2.allow(radio_rule('x', brake=fast), 0)[0])     # an hour later: open again

    def test_clock_set_back_counts_as_now(self):
        clock = Clock()
        brake = SendBrake(clock=clock)
        brake.allow(radio_rule(), 0)
        saved = brake.state()
        clock.t -= 86400                                        # clock one day back
        new = SendBrake(clock=clock)
        new.load_state(saved)
        self.assertFalse(new.allow(radio_rule(), 0)[0])

    def test_wrong_entries_left_out(self):
        new = SendBrake(clock=Clock())
        with self.assertLogs(level='WARNING') as logs:
            new.load_state({'last': [['b', 0, 'x'], ['b', True, 1.0], 'z', ['c', 0, 999_999.0]],
                            'hist': {'h': 'x', 'k': [999_999.0, None]}, 'global': [999_999.0, 'x', float('nan')]})
        self.assertIn('4 wrong', '\n'.join(logs.output))
        self.assertEqual(new.state(), {'last': [['c', 0, 999_999.0]], 'hist': {'k': [999_999.0]},
                                       'global': [999_999.0]})
        new.load_state(None)
        self.assertEqual(new.state(), {'last': [], 'hist': {}, 'global': []})

    def test_broken_listener_does_not_stop_the_send(self):
        brake = SendBrake(clock=Clock())

        def boom(_state):
            raise OSError('disk full')
        brake.on_send = boom
        with self.assertLogs(level='ERROR'):
            self.assertTrue(brake.allow(radio_rule(), 0)[0])


class ManagerRestartTest(unittest.TestCase):
    """ b) for every trigger: here 'cli' and 'gpio_level'-free 'alarm' """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='auto_brake_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock()
        self.sent = []

    def manager(self, rule):
        man = AutomationManager(get_port_handler=lambda: None, now=lambda: datetime(2026, 12, 22, 9, 0),
                                cfg={}, store=SensorStore(), clock=self.clock, data_dir=self.tmp)
        man.engine.executors['beacon'] = lambda act, ev, r: self.sent.append(r['id'])
        man.set_user_rules([rule])
        man.tick()                                  # loads the rules and the brake of the last run
        return man

    def test_cli_rule_over_restart(self):
        man = self.manager(radio_rule())
        man.engine.fire('cli', 'GO')
        man.tick()
        self.assertEqual(self.sent, ['b'])
        with open(os.path.join(self.tmp, BRAKE_STATE_FILE), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['last'], [['b', 0, self.clock.t]])
        self.clock.t += 30
        man = self.manager(radio_rule())            # PoPT started again
        man.engine.fire('cli', 'GO')
        man.tick()
        self.assertEqual(self.sent, ['b'])          # still braked
        man.tick()                                  # the event is over (one tick)
        self.clock.t += 600
        man.engine.fire('cli', 'GO')
        man.tick()
        self.assertEqual(self.sent, ['b', 'b'])     # counter check: after the interval it sends

    def test_alarm_rule_over_restart(self):
        rule = radio_rule('a', trigger={'type': 'alarm', 'alarm': 'sysop'})
        man = self.manager(rule)
        man.set_alarm('sysop', True)
        man.tick()
        self.assertEqual(self.sent, ['a'])
        man = self.manager(rule)
        man.set_alarm('sysop', False)
        man.tick()
        man.set_alarm('sysop', True)
        man.tick()
        self.assertEqual(self.sent, ['a'])

    def test_broken_file(self):
        path = os.path.join(self.tmp, BRAKE_STATE_FILE)
        os.makedirs(os.path.dirname(path))
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with self.assertLogs(level='WARNING') as logs:
            man = self.manager(radio_rule())
        self.assertIn('send brake state not read', '\n'.join(logs.output))
        man.engine.fire('cli', 'GO')
        man.tick()
        self.assertEqual(self.sent, ['b'])


class NameOnlyTest(unittest.TestCase):
    """ c) a new name is no change of the rule """

    def setUp(self):
        self.calls = []
        self.eng = RuleEngine([var_rule(trigger={'type': 'alarm', 'alarm': 'sysop'})],
                              executors={'var': lambda a, e, r: self.calls.append((r['id'], e, r.get('name')))})
        self.eng.facts.alarms = lambda name: name == 'sysop'
        self.eng.tick()
        self.assertEqual(self.calls, [('v', 'on', 'Alt')])

    def test_new_name_no_off_on(self):
        self.eng.set_rules([var_rule(trigger={'type': 'alarm', 'alarm': 'sysop'}, name='Neu',
                                     description='nur Text')])
        self.eng.tick()
        self.assertEqual(self.calls, [('v', 'on', 'Alt')])
        self.assertTrue(self.eng.is_active('v'))
        self.assertEqual(self.eng.rules()[0]['name'], 'Neu')    # the new name is taken

    def test_counter_check_real_change_does_off_on(self):
        self.eng.set_rules([var_rule(trigger={'type': 'alarm', 'alarm': 'sysop'},
                                     actions=[{'type': 'var', 'name': 'tv', 'on': 'JA', 'off': 'nein'}])])
        self.eng.tick()
        self.assertEqual([c[:2] for c in self.calls], [('v', 'on'), ('v', 'off'), ('v', 'on')])


if __name__ == '__main__':
    unittest.main()
