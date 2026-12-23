"""
SECURITY>CLI-28 SOLL 1 (RULE FIRE review): an imported rule never runs in the engine, even when 'enabled' is
true and an event of its trigger comes (RULE FIRE / rule_api.fire_cli counted only the rules that are not
imported, the engine still ran them). Fakes only, no PoPT start.
"""
import unittest
from types import SimpleNamespace

from automation.rule_api import RuleApi
from automation.rules import RuleEngine


def cli_rule(rid, **kw):
    out = {'id': rid, 'enabled': True, 'trigger': {'type': 'cli', 'command': 'GO'},
           'actions': [{'type': 'var', 'name': 'v', 'on': 'x'}]}
    out.update(kw)
    return out


class ImportedNeverRunsTest(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.eng = RuleEngine([cli_rule('own'), cli_rule('imp', imported=True)],
                              executors={'var': lambda a, e, r: e == 'on' and self.ran.append(r['id'])})

    def test_fire_runs_only_the_own_rule(self):
        self.eng.fire('cli', 'GO')
        self.eng.tick()
        self.assertEqual(self.ran, ['own'])

    def test_fire_cli_answer_matches_what_runs(self):
        api = RuleApi(get_manager=lambda: SimpleNamespace(engine=self.eng), cfg=SimpleNamespace(),
                      security=SimpleNamespace(audit=lambda *a, **k: None))
        res = api.fire_cli('GO', lambda: True)
        self.eng.tick()
        self.assertEqual(res['rules'], self.ran)

    def test_state_trigger_too(self):
        eng = RuleEngine([cli_rule('imp', imported=True, trigger={'type': 'alarm', 'alarm': 'sysop'})],
                         executors={'var': lambda a, e, r: self.ran.append(r['id'])})
        eng.facts.alarms = lambda name: True
        eng.tick()
        self.assertEqual(self.ran, [])

    def test_counter_check_switched_on_here_runs(self):
        self.eng.set_rules([cli_rule('own'), cli_rule('imp')])         # mark removed (switch_on)
        self.eng.fire('cli', 'GO')
        self.eng.tick()
        self.assertEqual(sorted(self.ran), ['imp', 'own'])


if __name__ == '__main__':
    unittest.main()
