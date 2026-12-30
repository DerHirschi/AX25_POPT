"""
Sysop command RULE / RULE FIRE <command> (gap audit R42 B2/A19, KOORDINATION>CLI-72): lists and fires own
automation rules with the trigger 'cli' through automation/rule_api.RuleApi. Fakes only, no PoPT start.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from cli_fake import make_cli, resolve
from automation import rule_api
from automation import rules_store as rs
from automation.rules import RuleEngine


def rule(rid='r', command='GO', **kw):
    out = {'id': rid, 'name': 'Licht ' + rid, 'enabled': True, 'trigger': {'type': 'cli', 'command': command},
           'actions': [{'type': 'sysop_msg', 'on': 'geheimer Text'}], 'source': 'local'}
    out.update(kw)
    return out


def beacon_rule(rid='b', command='BAKE'):
    return rule(rid, command, actions=[{'type': 'beacon', 'beacon_id': '0:MD1ABC>BEACON'}])


class FakeCfg:
    def __init__(self, rules):
        self.raw = rs.normalize_automation_rules_cfg({'version': 1, 'rules': list(rules)})

    def get_automation_rules_cfg(self):
        return json.loads(json.dumps(self.raw))


class Base(unittest.TestCase):
    def setUp(self):
        self.rules = [rule('a'), rule('b', 'OTHER'), rule('c', 'OFFR', enabled=False), beacon_rule('d')]
        self.man = SimpleNamespace(engine=RuleEngine(list(self.rules)))
        self.seen = []
        self.man.engine.executors['sysop_msg'] = lambda act, ev, r: self.seen.append(r['id'])
        p = mock.patch.object(rule_api, '_popt_cfg', lambda: FakeCfg(self.rules))
        p.start()
        self.addCleanup(p.stop)

    def cli(self, sysop=True, handler=None, lang=None):
        kw = {} if lang is None else {'lang': lang}
        c, _ = make_cli('NODE', sysop=sysop, call='MD2SYS', **kw)
        c._rule_cmds._popt_handler = handler if handler is not None else \
            SimpleNamespace(get_automation=lambda: self.man)
        return c

    def run_cmd(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._rule_cmds.cmd_rule()


class TestRule(Base):
    def test_resolver_and_sysop_list(self):
        c, _ = make_cli('NODE', sysop=True)
        self.assertEqual(resolve(c, 'RULE'), 'RULE')
        from cli.cli_const import CLI_SYSOP_ONLY_CMDS
        self.assertEqual(CLI_SYSOP_ONLY_CMDS['RULE'], '')

    def test_list_shows_switched_on_cli_rules_only(self):
        out = self.run_cmd(self.cli())
        self.assertIn('GO', out)
        self.assertIn('Licht a', out)
        self.assertIn('OTHER', out)
        self.assertNotIn('OFFR', out)                      # switched off
        self.assertIn('BAKE', out)
        self.assertIn('(radio)', out)
        self.assertNotIn('geheimer', out)                  # never action texts
        for line in out.split('\r'):
            self.assertLessEqual(len(line), 79)

    def test_fire_runs_in_next_tick(self):
        audit = []
        sec = SimpleNamespace(audit=lambda service, action, call='', **kw: audit.append((service, action, call, kw)))
        with mock.patch('core.security.get_security', return_value=sec):
            out = self.run_cmd(self.cli(), 'FIRE go')
            self.assertIn('Not fired', self.run_cmd(self.cli(), 'FIRE NOPE'))      # refused: no audit
        self.assertIn('GO fired: 1 rule(s)', out)
        self.man.engine.tick()
        self.assertEqual(self.seen, ['a'])
        self.assertEqual(audit, [('automation', 'rule_fire', 'MD2SYS', {'command': 'GO', 'rules': 'a'})])

    def test_audit_failure_does_not_stop_the_fire(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('gone')):
            self.assertIn('GO fired', self.run_cmd(self.cli(), 'FIRE GO'))

    def test_imported_rule_not_listed(self):
        self.rules.append(rule('imp', 'IMPO', imported=True))
        self.man.engine = RuleEngine(list(self.rules))
        self.assertNotIn('IMPO', self.run_cmd(self.cli()))

    def test_fire_unknown_and_bad(self):
        self.assertIn('Not fired: no switched-on rule', self.run_cmd(self.cli(), 'FIRE NOPE'))
        self.assertIn('Not fired: no switched-on rule', self.run_cmd(self.cli(), 'FIRE OFFR'))
        self.assertIn('Not fired: command: 1-12', self.run_cmd(self.cli(), 'FIRE A-B'))
        self.assertIn('RULE FIRE <command>', self.run_cmd(self.cli(), 'FIRE'))
        self.assertIn('RULE FIRE <command>', self.run_cmd(self.cli(), 'BLA'))
        self.man.engine.tick()
        self.assertEqual(self.seen, [])

    def test_refusal_in_the_language_of_the_cli(self):
        """ E13.50: 'Nicht ausgelöst: no switched-on rule with this command' - the reason was English """
        out = self.run_cmd(self.cli(lang=0), 'FIRE NOPE')
        self.assertIn('Nicht ausgelöst: keine eingeschaltete Regel', out)
        self.assertNotIn('switched-on', out)
        self.assertIn('Befehl: 1-12', self.run_cmd(self.cli(lang=0), 'FIRE A-B'))
        res = rule_api.RuleApi(get_manager=lambda: self.man).fire_cli('NOPE', lambda: True)
        self.assertEqual((res['code'], res['reason']), ('no_rule', 'no switched-on rule with this command'))
        from cli.cli_commands.cli_cmd_rule import FIRE_REASON_KEYS
        self.assertEqual(tuple(FIRE_REASON_KEYS), rule_api.RuleApi.FIRE_CODES)

    def test_without_sys_unknown_command(self):
        c = self.cli(sysop=False)
        for args in ('', 'FIRE GO'):
            self.assertEqual(self.run_cmd(c, args), c._unknown_cmd_text())
        self.man.engine.tick()
        self.assertEqual(self.seen, [])

    def test_remote_lock_refuses(self):
        """ SECURITY>CLI-23: sysop_right with the remote lock - nothing is fired """
        c = self.cli()
        with mock.patch('cli.cli_main.cliMain.is_remote_locked', return_value=True), \
                mock.patch('cli.cli_main.cliMain.remote_lock_refused'):
            self.assertEqual(self.run_cmd(c, 'FIRE GO'), c._unknown_cmd_text())
        self.man.engine.tick()
        self.assertEqual(self.seen, [])

    def test_no_automation(self):
        for handler in (SimpleNamespace(), SimpleNamespace(get_automation=lambda: None)):
            out = self.run_cmd(self.cli(handler=handler), 'FIRE GO')
            self.assertTrue('No automation rules here' in out or 'no rule core' in out, out)
        self.assertIn('No automation rules here', self.run_cmd(self.cli(handler=SimpleNamespace())))

    def test_radio_keeps_the_brake(self):
        sent = []
        self.man.engine.executors['beacon'] = lambda act, ev, r: sent.append(ev)
        c = self.cli()
        for _ in range(3):
            self.run_cmd(c, 'FIRE BAKE')
            self.man.engine.tick()
            self.man.engine.tick()
        self.assertEqual(sent, ['on'])

    def test_texts_in_all_languages(self):
        from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT as S
        keys = [k for k in S if k.startswith('cli_rule_')]
        self.assertEqual(len(keys), 12)                   # E13.50: + 5 cli_rule_rs_ refusals
        for k in keys:
            self.assertEqual(len(S[k]), 11, k)
            for text in S[k]:
                self.assertLessEqual(len(text), 76, (k, text))


if __name__ == '__main__':
    unittest.main()
