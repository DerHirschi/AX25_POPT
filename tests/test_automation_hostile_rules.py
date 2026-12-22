"""
Bug hunt R42 (automation): broken or hostile rule files. A wrong type somewhere (object or list where a text is
expected, a number where an object is expected) must give a reason for that one rule, never an exception: an
exception lost the whole stored rule list, the import, or (engine) the builtin GPIO alarm rules too.
Fakes only, no PoPT start.
"""
import json
import random
import unittest

from automation import rules_store as rs
from automation.rule_api import describe
from automation.rules import RuleEngine, validate_rule

GOOD = {'id': 'good', 'name': 'n', 'enabled': True, 'trigger': {'type': 'time', 'at': '08:00'},
        'actions': [{'type': 'var', 'name': 'v', 'on': 'x'}]}


def bad(**kw):
    out = json.loads(json.dumps(GOOD))
    out['id'] = 'bad'
    out.update(kw)
    return out


HOSTILE = [
    bad(actions=[{'type': {'a': 1}}]),                  # unhashable type: crashed schema_errors
    bad(actions=[{'type': ['beacon']}]),
    bad(trigger={'type': {'x': 1}}),
    bad(condition={'type': ['window']}),
    bad(trigger=1e308),                                 # crashed validate_rule
    bad(trigger=[1, 2]),
    bad(actions=7),
    bad(actions=[None]),
    bad(actions=['var']),
    bad(brake=1),
    bad(brake=['x']),
    bad(id=['x']),                                      # unhashable id in the engine
    bad(id=float('nan')),
    bad(trigger={'type': 'time', 'at': '08:00', 'days': True}),     # 'bool' is not iterable
    bad(trigger={'type': 'time', 'at': '08:00', 'days': 5}),
]


class HostileTest(unittest.TestCase):
    def test_validate_gives_reasons(self):
        for rule in HOSTILE:
            with self.subTest(rule=rule):
                errors, _warn = validate_rule(rule)
                self.assertTrue(errors)

    def test_counter_check_good_rule_is_fine(self):
        self.assertEqual(validate_rule(GOOD), ([], []))
        self.assertEqual(rs.check_rule(GOOD), [])

    def test_load_rejects_only_the_bad_rule(self):
        for rule in HOSTILE:
            with self.subTest(rule=rule):
                ok, rejected = rs.load_rules_cfg({'version': 1, 'rules': [GOOD, rule]})
                self.assertEqual([r['id'] for r in ok], ['good'])
                self.assertEqual(len(rejected), 1)

    def test_import_takes_the_good_rule(self):
        new, rejected = rs.for_import({'version': 1, 'rules': [GOOD] + HOSTILE[:4]}, {}, merge=True)
        self.assertEqual([r['id'] for r in new['rules']], ['good'])
        self.assertEqual(len(rejected), 4)

    def test_engine_keeps_the_other_rules(self):
        builtin = {'id': 'gpio_alarm_sysop_17', 'builtin': True, 'trigger': {'type': 'alarm', 'alarm': 'sysop'},
                   'actions': [{'type': 'var', 'name': 'g', 'on': 'x'}]}
        with self.assertLogs(level='ERROR'):
            eng = RuleEngine([builtin, GOOD] + HOSTILE)
        self.assertEqual([r['id'] for r in eng.rules()], ['gpio_alarm_sysop_17', 'good'])
        eng.tick()

    def test_describe_never_raises(self):
        for rule in HOSTILE + [None, 5, [], {'trigger': 3, 'actions': 'x'}]:
            self.assertIsInstance(describe(rule), str)

    def test_fuzz(self):
        """ random structures from a fixed seed: no exception anywhere (60000 rounds found 0 after the fix) """
        atoms = [None, True, 0, -1, 2 ** 63, 1e308, float('inf'), float('nan'), '', 'x' * 300, '\x00', '08:00',
                 'GO', [], {}, [1], {'a': 1}, 'time', 'var', 'beacon', 'window', 'gpio_level', 'dx_mode']
        keys = ['id', 'trigger', 'condition', 'actions', 'brake', 'type', 'at', 'days', 'pin', 'on', 'ports',
                'from', 'to', 'name', 'min_interval_s', 'max_per_hour', 'beacon_id', 'command', 'follow']
        r = random.Random(4711)

        def rnd(depth=0):
            c = r.random()
            if depth > 3 or c < 0.4:
                return r.choice(atoms)
            if c < 0.7:
                return {r.choice(keys): rnd(depth + 1) for _ in range(r.randint(0, 5))}
            return [rnd(depth + 1) for _ in range(r.randint(0, 4))]

        for _ in range(3000):
            rule = bad()
            for _k in range(r.randint(1, 3)):
                part = r.choice([rule, rule['trigger'], rule['actions'][0]] if isinstance(rule.get('trigger'), dict)
                                and isinstance(rule.get('actions'), list) and rule['actions']
                                and isinstance(rule['actions'][0], dict) else [rule])
                part[r.choice(keys)] = rnd()
            rs.load_rules_cfg({'version': 1, 'rules': [rule]})
            rs.for_import({'version': 1, 'rules': [rule]}, {}, merge=True)
            if isinstance(rule.get('id'), str) or not validate_rule(rule)[0]:
                RuleEngine([rule]).tick()
            describe(rule)


if __name__ == '__main__':
    unittest.main()
