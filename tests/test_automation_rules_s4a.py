"""
DEV-Automation S4a: rule core (automation/rules.py) without hardware.
Fake clock, fake facts and recording executors.
"""
import unittest
from datetime import datetime, timedelta

from automation import rules as R


class Clock:
    def __init__(self, t=1000000.0):
        self.t = t

    def __call__(self):
        return self.t


class Env:
    """ engine with fake facts and recording executors """

    def __init__(self, rules, start=datetime(2026, 12, 21, 12, 0)):    # a Monday
        self.clock = Clock()
        self.dt = start
        self.pins = {}
        self.alarm = {}
        self.sens = {}
        self.calls = []
        facts = R.Facts(gpio=self.pins.get, alarms=lambda n: self.alarm.get(n, False),
                        sensor=self.sens.get, now=lambda: self.dt)
        execs = {k: (lambda kind: lambda act, ev, rule: self.calls.append((rule['id'], kind, ev)))(k)
                 for k in R.ACTIONS}
        self.eng = R.RuleEngine(rules, facts=facts, executors=execs, clock=self.clock)

    def step(self, seconds=0.5):
        self.clock.t += seconds
        self.dt += timedelta(seconds=seconds)
        self.eng.tick()

    def events(self, ev=None, kind=None):
        return [c for c in self.calls if (ev is None or c[2] == ev) and (kind is None or c[1] == kind)]


def rule(rid, trigger, actions=None, condition=None, **kw):
    r = R.new_rule(rid, trigger, actions or [{'type': 'var', 'name': 'x'}], condition=condition)
    r.update(kw)
    return r


class WindowTest(unittest.TestCase):
    def test_plain(self):
        d = datetime(2026, 12, 21, 10, 0)
        self.assertTrue(R.in_window(d, '09:00', '11:00'))
        self.assertFalse(R.in_window(d, '10:01', '11:00'))
        self.assertFalse(R.in_window(d.replace(hour=11), '09:00', '11:00'))     # end is exclusive

    def test_over_midnight_belongs_to_start_day(self):
        sun_late = datetime(2026, 12, 20, 23, 0)        # Sunday = 6
        mon_early = datetime(2026, 12, 21, 3, 0)        # Monday, part of Sunday's window
        self.assertTrue(R.in_window(sun_late, '22:00', '06:00', [6]))
        self.assertTrue(R.in_window(mon_early, '22:00', '06:00', [6]))
        self.assertFalse(R.in_window(mon_early, '22:00', '06:00', [0]))
        self.assertFalse(R.in_window(datetime(2026, 12, 21, 12, 0), '22:00', '06:00'))

    def test_bad_time(self):
        self.assertFalse(R.in_window(datetime(2026, 12, 21, 10, 0), '25:00', '06:00'))
        self.assertIsNone(R.parse_hhmm('9.30'))
        self.assertEqual(R.parse_hhmm('9:05'), 545)


class ValidateTest(unittest.TestCase):
    def test_ok(self):
        errors, warnings = R.validate_rule(rule('a', {'type': 'gpio_edge', 'pin': 23, 'edge': 'both'}))
        self.assertEqual((errors, warnings), ([], []))

    def test_errors(self):
        cases = [
            ({'type': 'nope'}, 'unknown type'),
            ({'type': 'gpio_edge', 'edge': 'up', 'pin': 3}, 'edge'),
            ({'type': 'gpio_level'}, 'pin missing'),
            ({'type': 'window', 'from': '22', 'to': '06:00'}, 'HH:MM'),
            ({'type': 'time', 'at': '07:00', 'days': [7]}, 'days'),
            ({'type': 'alarm', 'alarm': 'fire'}, 'alarm must be'),
            ({'type': 'sensor', 'name': 'cpu', 'above': 1, 'below': 0}, 'exactly one'),
            ({'type': 'cli', 'command': 'rm -rf'}, 'command'),
        ]
        for trig, text in cases:
            errors, _w = R.validate_rule(rule('a', trig))
            self.assertTrue(any(text in e for e in errors), (trig, errors))
        no_action = dict(rule('a', {'type': 'cli', 'command': 'X'}), actions=[])
        self.assertIn('no action', R.validate_rule(no_action)[0])

    def test_brake_cannot_be_switched_off(self):
        r = rule('a', {'type': 'cli', 'command': 'X'}, [{'type': 'beacon', 'beacon_id': 'b'}],
                 brake={'min_interval_s': 600, 'max_per_hour': 0})
        self.assertTrue(any('cannot be switched off' in e for e in R.validate_rule(r)[0]))

    def test_brake_warning_local_error_remote(self):
        r = rule('a', {'type': 'cli', 'command': 'X'}, [{'type': 'beacon', 'beacon_id': 'b'}],
                 brake={'min_interval_s': 30, 'max_per_hour': 6})
        errors, warnings = R.validate_rule(r)
        self.assertEqual(errors, [])
        self.assertTrue(warnings)
        r['source'] = 'remote'
        self.assertTrue(any('at least 60' in e for e in R.validate_rule(r)[0]))

    def test_local_rule_not_refused_by_brake(self):
        """ review R21b: the hard limits only apply to rules with radio actions """
        local = rule('a', {'type': 'cli', 'command': 'X'}, [{'type': 'gpio_set', 'pin': 17}],
                     brake={'min_interval_s': 0, 'max_per_hour': 1000})
        self.assertEqual(R.validate_rule(local), ([], []))
        eng = R.RuleEngine([local])
        self.assertEqual([r['id'] for r in eng.rules()], ['a'])
        radio = dict(local, actions=[{'type': 'beacon', 'beacon_id': 'b'}])
        self.assertTrue(R.validate_rule(radio)[0])
        nan = dict(local, brake={'min_interval_s': float('nan'), 'max_per_hour': 6})
        self.assertTrue(R.validate_rule(nan)[0])                    # still numbers, finite

    def test_per_hour_whole_number(self):
        for actions in ([{'type': 'var', 'name': 'x'}], [{'type': 'beacon', 'beacon_id': 'b'}]):
            r = rule('a', {'type': 'cli', 'command': 'X'}, actions, brake={'min_interval_s': 600, 'max_per_hour': 6.5})
            self.assertTrue(any('whole number' in e for e in R.validate_rule(r)[0]), actions)
            r['brake']['max_per_hour'] = 6.0
            self.assertEqual(R.validate_rule(r)[0], [])

    def test_mqtt_radio_needs_release(self):
        r = rule('a', {'type': 'mqtt', 'topic': 't'}, [{'type': 'beacon', 'beacon_id': 'b'}])
        self.assertTrue(R.validate_rule(r)[0])
        r['mqtt_radio_ok'] = True
        self.assertEqual(R.validate_rule(r)[0], [])


class BrakeTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.brake = R.SendBrake(clock=self.clock)
        self.rule = rule('b', {'type': 'cli', 'command': 'X'}, [{'type': 'beacon', 'beacon_id': 'b'}])

    def test_interval(self):
        self.assertTrue(self.brake.allow(self.rule)[0])
        self.clock.t += 599
        self.assertFalse(self.brake.allow(self.rule)[0])
        self.clock.t += 1
        self.assertTrue(self.brake.allow(self.rule)[0])

    def test_per_hour(self):
        self.rule['brake'] = {'min_interval_s': 10, 'max_per_hour': 6}
        ok = 0
        for _ in range(10):
            ok += self.brake.allow(self.rule)[0]
            self.clock.t += 10
        self.assertEqual(ok, 6)
        self.clock.t += 3600
        self.assertTrue(self.brake.allow(self.rule)[0])

    def test_interval_zero_and_huge_rate_are_clamped(self):
        """ review R20c: interval 0 and any max_per_hour must not lift the brake """
        self.rule['brake'] = {'min_interval_s': 0, 'max_per_hour': 10 ** 9}
        self.assertTrue(R.validate_rule(self.rule)[0])
        self.assertEqual(R.brake_limits(self.rule), (R.BRAKE_HARD_MIN, R.BRAKE_HARD_MAX_PER_HOUR))
        self.brake.global_per_hour = 10 ** 6            # only the rule limits count here
        ok = 0
        for _ in range(3600):                           # one try per second for an hour
            ok += self.brake.allow(self.rule)[0]
            self.clock.t += 1
        self.assertEqual(ok, R.BRAKE_HARD_MAX_PER_HOUR)

    def test_hard_interval(self):
        self.rule['brake'] = {'min_interval_s': 0, 'max_per_hour': 60}
        self.assertTrue(self.brake.allow(self.rule)[0])
        self.clock.t += R.BRAKE_HARD_MIN - 1
        self.assertFalse(self.brake.allow(self.rule)[0])
        self.clock.t += 1
        self.assertTrue(self.brake.allow(self.rule)[0])

    def test_not_finite(self):
        """ NaN/Infinity: error in validation, factory values in the brake """
        for bad in (float('nan'), float('inf'), float('-inf')):
            for key in ('min_interval_s', 'max_per_hour'):
                r = dict(self.rule, brake=dict(R.brake_defaults(), **{key: bad}))
                self.assertTrue(any('finite' in e for e in R.validate_rule(r)[0]), (key, bad))
                interval, per_hour = R.brake_limits(r)
                self.assertGreaterEqual(interval, R.BRAKE_HARD_MIN)
                self.assertTrue(1 <= per_hour <= R.BRAKE_HARD_MAX_PER_HOUR)
        r = dict(self.rule, brake={'min_interval_s': float('nan'), 'max_per_hour': 'x'})
        self.assertEqual(R.brake_limits(r), (R.BRAKE_MIN_INTERVAL, R.BRAKE_PER_HOUR))

    def test_global(self):
        ok = 0
        for idx in range(30):
            r = dict(self.rule, id=f'r{idx}')
            ok += self.brake.allow(r)[0]
        self.assertEqual(ok, R.BRAKE_GLOBAL_PER_HOUR)

    def test_remote_floor(self):
        self.rule.update(source='remote', brake={'min_interval_s': 10, 'max_per_hour': 60})
        self.assertTrue(self.brake.allow(self.rule)[0])
        self.clock.t += 59
        self.assertFalse(self.brake.allow(self.rule)[0])


class EngineTest(unittest.TestCase):
    def test_level_on_off(self):
        env = Env([rule('l', {'type': 'gpio_level', 'pin': 5, 'level': True})])
        env.pins[5] = False
        env.step()
        env.pins[5] = True
        env.step()
        env.step()
        env.pins[5] = False
        env.step()
        self.assertEqual([c[2] for c in env.events(kind='var') if c[2] != 'tick'], ['on', 'off'])

    def test_edge_debounce_and_flutter(self):
        """ a fluttering input (contact bounce) gives exactly one rising edge """
        env = Env([rule('e', {'type': 'gpio_edge', 'pin': 7, 'edge': 'rising', 'debounce_ms': 100})])
        env.pins[7] = False
        env.step(0.01)
        for level in (True, False, True, False, True):
            env.pins[7] = level
            env.step(0.01)
        for _ in range(20):
            env.step(0.01)
        self.assertEqual(len(env.events('on')), 1)
        env.pins[7] = False                     # falling edge: no event for 'rising'
        for _ in range(20):
            env.step(0.01)
        self.assertEqual(len(env.events('on')), 1)

    def test_no_edge_on_first_reading(self):
        env = Env([rule('e', {'type': 'gpio_edge', 'pin': 7, 'edge': 'both'})])
        env.pins[7] = True
        env.step()
        self.assertEqual(env.events('on'), [])

    def test_alarm_and_condition(self):
        env = Env([rule('d', {'type': 'alarm', 'alarm': 'dx'},
                        condition={'type': 'window', 'from': '22:00', 'to': '06:00'})])
        env.alarm['dx'] = True
        env.step()
        self.assertEqual(env.events('on'), [])             # 12:00, outside the window
        env.dt = datetime(2026, 12, 21, 23, 0)
        env.step()
        self.assertEqual(len(env.events('on')), 1)
        env.alarm['dx'] = False
        env.step()
        self.assertEqual(len(env.events('off')), 1)

    def test_sensor_hysteresis(self):
        env = Env([rule('s', {'type': 'sensor', 'name': 'cpu', 'above': 60, 'hysteresis': 5})])
        for value in (59, 61, 58, 56, 54, 61):
            env.sens['cpu'] = value
            env.step()
        self.assertEqual([c[2] for c in env.calls if c[2] != 'tick'], ['on', 'off', 'on'])

    def test_sensor_below_hysteresis(self):
        env = Env([rule('s', {'type': 'sensor', 'name': 'out', 'below': 0, 'hysteresis': 1})])
        for value in (1, -0.5, 0.5, 1.5):
            env.sens['out'] = value
            env.step()
        self.assertEqual([c[2] for c in env.calls if c[2] != 'tick'], ['on', 'off'])

    def test_sensor_missing_is_off(self):
        env = Env([rule('s', {'type': 'sensor', 'name': 'x', 'above': 1})])
        env.step()
        self.assertEqual(env.calls, [])

    def test_time_once_per_day(self):
        env = Env([rule('t', {'type': 'time', 'at': '12:01'})], start=datetime(2026, 12, 21, 12, 0, 50))
        for _ in range(240):                  # 2 min
            env.step()
        self.assertEqual(len(env.events('on')), 1)
        env.dt = datetime(2026, 12, 22, 12, 1)
        env.step()
        self.assertEqual(len(env.events('on')), 2)

    def test_time_missed_is_skipped(self):
        """ PoPT started an hour after the time: no late firing """
        env = Env([rule('t', {'type': 'time', 'at': '11:00'})])
        env.step()
        self.assertEqual(env.events('on'), [])

    def test_cli_event(self):
        env = Env([rule('c', {'type': 'cli', 'command': 'Door'})])
        env.eng.fire('cli', 'DOOR')
        env.step()
        env.step()
        self.assertEqual([c[2] for c in env.calls if c[2] != 'tick'], ['on', 'off'])

    def test_radio_only_on_and_braked(self):
        """ a flapping input never becomes a beacon flood: radio actions only on 'on',
        at most one per 600 s """
        env = Env([rule('f', {'type': 'gpio_level', 'pin': 4},
                        [{'type': 'beacon', 'beacon_id': 'b1'}, {'type': 'var', 'name': 'v'}])])
        for idx in range(400):              # toggles every 0.5 s for 200 s
            env.pins[4] = bool(idx % 2)
            env.step()
        self.assertEqual(len(env.events(kind='beacon')), 1)
        self.assertEqual(len(env.events('on', 'var')), 200)        # local actions are not braked
        self.assertEqual(env.events('off', 'beacon'), [])

    def test_brake_counts_every_send_action(self):
        """ review R20c: many beacon actions in one rule must not multiply the global limit """
        many = [{'type': 'beacon', 'beacon_id': f'b{i}'} for i in range(15)]
        r1 = rule('m1', {'type': 'cli', 'command': 'A'}, many, brake={'min_interval_s': 600, 'max_per_hour': 60})
        r2 = rule('m2', {'type': 'cli', 'command': 'B'}, many, brake={'min_interval_s': 600, 'max_per_hour': 60})
        env = Env([r1, r2])
        env.eng.fire('cli', 'A')
        env.eng.fire('cli', 'B')
        env.step()
        self.assertEqual(len(env.events('on', 'beacon')), R.BRAKE_GLOBAL_PER_HOUR)

    def test_brake_per_rule_counts_sends(self):
        many = [{'type': 'beacon', 'beacon_id': f'b{i}'} for i in range(10)]
        env = Env([rule('m', {'type': 'cli', 'command': 'A'}, many)])      # factory 6/h
        env.eng.fire('cli', 'A')
        env.step()
        self.assertEqual(len(env.events('on', 'beacon')), R.BRAKE_PER_HOUR)

    def test_tick_actions(self):
        env = Env([rule('g', {'type': 'gpio_level', 'pin': 4}, [{'type': 'gpio_follow', 'pin': 17}])])
        env.pins[4] = True
        env.step()
        env.step()
        self.assertEqual([c[2] for c in env.calls], ['on', 'tick', 'tick'])

    def test_executor_error_does_not_stop_others(self):
        env = Env([rule('a', {'type': 'gpio_level', 'pin': 1}), rule('b', {'type': 'gpio_level', 'pin': 1})])

        def boom(act, ev, rule_):
            if rule_['id'] == 'a':
                raise RuntimeError('boom')
            env.calls.append((rule_['id'], 'var', ev))

        env.eng.executors['var'] = boom
        env.pins[1] = True
        with self.assertLogs('', level='ERROR'):
            env.step()
        self.assertEqual(env.calls, [('b', 'var', 'on')])

    def test_missing_executor_logged(self):
        env = Env([rule('a', {'type': 'gpio_level', 'pin': 1})])
        del env.eng.executors['var']
        env.pins[1] = True
        with self.assertLogs('', level='WARNING'):
            env.step()

    def test_disabled_rule(self):
        env = Env([rule('a', {'type': 'gpio_level', 'pin': 1}, enabled=False)])
        env.pins[1] = True
        env.step()
        self.assertEqual(env.calls, [])

    def test_invalid_rule_not_loaded(self):
        with self.assertLogs('', level='ERROR'):
            eng = R.RuleEngine([rule('a', {'type': 'nope'}), rule('b', {'type': 'cli', 'command': 'X'})])
        self.assertEqual([r['id'] for r in eng.rules()], ['b'])

    def test_set_rules_turns_off_removed_and_keeps_unchanged(self):
        a = rule('a', {'type': 'gpio_level', 'pin': 1})
        b = rule('b', {'type': 'gpio_level', 'pin': 1})
        env = Env([a, b])
        env.pins[1] = True
        env.step()
        env.eng.set_rules([a])
        self.assertIn(('b', 'var', 'off'), env.calls)
        self.assertNotIn(('a', 'var', 'off'), env.calls)
        self.assertTrue(env.eng.is_active('a'))
        env.eng.set_rules([dict(a, name='new')])            # a new name alone is no change (decision c)
        self.assertNotIn(('a', 'var', 'off'), env.calls)
        self.assertTrue(env.eng.is_active('a'))
        changed = dict(a, trigger={'type': 'gpio_level', 'pin': 2})
        env.eng.set_rules([changed])
        self.assertIn(('a', 'var', 'off'), env.calls)
        self.assertFalse(env.eng.is_active('a'))

    def test_rules_are_json(self):
        import json
        r = rule('a', {'type': 'window', 'from': '22:00', 'to': '06:00', 'days': [0, 6]},
                 [{'type': 'gpio_set', 'pin': 17}])
        self.assertEqual(json.loads(json.dumps(r)), r)


if __name__ == '__main__':
    unittest.main()
