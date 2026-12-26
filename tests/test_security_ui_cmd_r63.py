"""
R63 (Fern-GUI S2 step C, KOORDINATION>SECURITY): the commands of the security window
(core/security/security_ui_cmd.py). Tk-free.

- every command is admin, local only, slow, with a doc; operator and NetSession are refused, nothing changes;
- bounds: a value out of range is refused with its reason (ok False), nothing changes;
- an expected refusal of the security system (protected address, bad entry) comes back in the result;
- without a running security system (or a getter that raises) every command fails 'not running', never 'done';
- the audit is the admin's, who = 'GUI';
- security.cfg_set merges in the core: a change made meanwhile elsewhere stays, an unknown field is refused.
Addresses from RFC 5737, calls invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest
from unittest import mock

import core.security.security_ui_cmd as C
from core.ui_port.client import NetSession
from core.ui_port.commands import COMMANDS, CommandRefused
from tests import test_security_gui as base
from tests.test_security_ui_window_r63 import World
from ui_port_area_check import AreaContract  # noqa: E402 (tests/ on the path, as discover -s tests)

NAMES = ('security.ban', 'security.unban', 'security.reset_history', 'security.ban_note', 'security.login_unlock',
         'security.call_block', 'security.call_unblock', 'security.notice_state', 'security.fix_hint',
         'security.run_checks', 'security.own_call_known', 'security.own_call_known_remove',
         'security.port_allow_set', 'security.port_allow_add', 'security.port_allow_remove', 'security.cfg_set')


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_r63_cmd_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.eng, self.sec = base.make_engine(self.dir, base.Clock(base.window_now()))
        self.eng.pump()
        self.eng.tick()
        self.w = World(self, self.sec)

    def do(self, name, **args):
        """ (ok, error, result) of a command """
        job = self.w.client.call(name, **args)
        self.w.pump()
        rec = self.w.got.pop(job)
        return rec['ok'], rec.get('error'), rec.get('result')

    def audit(self):
        self.eng.publish_snapshot()
        return list((self.sec.snapshot() or {}).get('audit') or [])


class TestSecurityCmdContract(AreaContract, unittest.TestCase):
    """ core/ui_port/REGISTRIEREN.md 3 (the module has commands only) """
    MODULE = 'core.security.security_ui_cmd'
    AREA = 'security'


class TestRegistered(unittest.TestCase):
    def test_all_admin_local_slow_with_result(self):
        mine = sorted(n for n, c in COMMANDS.items() if c.fnc.__module__ == C.__name__)
        self.assertEqual(mine, sorted(NAMES))
        for name in NAMES:
            cmd = COMMANDS[name]
            with self.subTest(name):
                self.assertEqual(cmd.role, 'admin')
                self.assertTrue(cmd.local_only)
                self.assertTrue(cmd.slow)
                self.assertTrue(cmd.doc)


class TestRefused(Case):
    def test_operator_and_net_refused_nothing_changes(self):
        from core.ui_port import LocalClient
        for client in (LocalClient(self.w.core, role='operator'), NetSession(self.w.core, 'operator')):
            with self.subTest(type(client).__name__):
                with self.assertRaises(CommandRefused):
                    client.call('security.ban', target='203.0.113.7')
        self.assertFalse(self.sec.is_banned('203.0.113.7'))

    def test_bounds(self):
        cases = [('security.ban', {'target': ''}), ('security.ban', {'target': 'x' * 65}),
                 ('security.ban', {'target': '203.0.113.7', 'duration': -1}),
                 ('security.ban', {'target': '203.0.113.7', 'duration': C.DURATION_MAX + 1}),
                 ('security.ban', {'target': '203.0.113.7', 'reason': 'r' * 201}),
                 ('security.ban', {'target': '203.0.113.7', 'reason': 'a\nb'}),
                 ('security.call_block', {'call': 'MD1ABCDEFGHIJ', 'state': 1}),
                 ('security.call_block', {'call': 'MD1ABC', 'state': 1, 'ports': [256]}),
                 ('security.call_block', {'call': 'MD1ABC', 'state': 1, 'ports': list(range(65))}),
                 ('security.notice_state', {'ids': [], 'state': 'seen'}),
                 ('security.notice_state', {'ids': ['1'] * 501, 'state': 'seen'}),
                 ('security.own_call_known', {'call': 'MD1ABC', 'hours': -1.0}),
                 ('security.own_call_known', {'call': 'MD1ABC', 'hours': float('nan')}),
                 ('security.own_call_known', {'call': 'MD1ABC', 'hours': C.HOURS_MAX + 1}),
                 ('security.port_allow_set', {'port_id': 1, 'fields': {'secret': 1}}),
                 ('security.port_allow_set', {'port_id': 1, 'fields': {}}),
                 ('security.port_allow_add', {'port_id': -1, 'entry': 'MD1ABC'}),
                 ('security.cfg_set', {'base': {}, 'edit': {'api_key': 'x'}})]
        for name, args in cases:
            with self.subTest(name=name, args=str(args)[:60]):
                ok, error, _res = self.do(name, **args)
                self.assertFalse(ok)
                self.assertTrue(error)
        self.assertFalse(self.sec.is_banned('203.0.113.7'))
        self.assertEqual(self.audit(), [])

    def test_choices(self):
        for name, args in (('security.call_block', {'call': 'MD1ABC', 'state': 3}),
                           ('security.notice_state', {'ids': ['1'], 'state': 'gone'}),
                           ('security.fix_hint', {'kind': 'rm_rf'})):
            with self.subTest(name):
                with self.assertRaises(CommandRefused):
                    self.w.client.call(name, **args)

    def test_not_running(self):
        """ B-0318: no system, a getter that raises: 'not running', never 'done' """
        for sec in (None, 'raise'):
            if sec == 'raise':
                def broken():
                    raise RuntimeError('broken')
                self.w.core.get_security = broken
            else:
                self.w.sec = None
                self.w.core.get_security = lambda: None
            for name, args in (('security.ban', {'target': '203.0.113.7'}), ('security.run_checks', {}),
                               ('security.cfg_set', {'base': {}, 'edit': {}})):
                with self.subTest(sec=sec, name=name):
                    ok, error, _res = self.do(name, **args)
                    self.assertFalse(ok)
                    self.assertIn('not running', error)


class TestActions(Case):
    def test_ban_unban_audited_by_gui(self):
        ok, _e, res = self.do('security.ban', target='203.0.113.7', duration=600, reason='test')
        self.assertTrue(ok)
        self.assertEqual(res['ban']['key'], '203.0.113.7')
        self.assertEqual(res['error'], '')
        self.assertTrue(self.sec.is_banned('203.0.113.7'))
        ok, _e, res = self.do('security.unban', target='203.0.113.7')
        self.assertEqual(res, {'done': True})
        self.assertFalse(self.sec.is_banned('203.0.113.7'))
        rows = [r for r in self.audit() if r.get('action') in ('sec_ban', 'sec_unban')]
        self.assertEqual(sorted(r['action'] for r in rows), ['sec_ban', 'sec_unban'])
        self.assertTrue(all(r.get('service') == 'gui' for r in rows), rows)     # who 'GUI' as before

    def test_protected_reason_in_the_result(self):
        self.eng.protect.replace([{'net': '192.0.2.0/24', 'note': 'lan'}])
        ok, _e, res = self.do('security.ban', target='192.0.2.5')
        self.assertTrue(ok)
        self.assertIsNone(res['ban'])
        self.assertIn('protected', res['error'])
        self.assertFalse(self.sec.is_banned('192.0.2.5'))
        ok, _e, res = self.do('security.ban', target='192.0.2.5', force=True)
        self.assertTrue(self.sec.is_banned('192.0.2.5'))

    def test_call_block_and_unblock(self):
        ok, _e, res = self.do('security.call_block', call='md2xyz', state=2, ports=[1], reason='flood')
        self.assertTrue(ok)
        self.assertEqual(res, {'ports': [1]})
        ok, _e, res = self.do('security.call_unblock', call='MD2XYZ', ports=None)
        self.assertEqual(res, {'ports': [1]})

    def test_notice_state(self):
        nid = self.sec.notice('bbs', 'login_fail', text='3 failed logins of MD1ABC', ref='call:MD1ABC')
        ok, _e, res = self.do('security.notice_state', ids=[str(nid)], state='done')
        self.assertTrue(ok)
        self.assertEqual(res, {'ids': [str(nid)]})

    def test_port_allow_errors_in_the_result(self):
        ok, _e, res = self.do('security.port_allow_add', port_id=1, entry='MD1ABC')
        self.assertTrue(ok)
        self.assertEqual(res, {'errors': []})
        ok, _e, res = self.do('security.port_allow_remove', port_id=1, entry='MD1ABC')
        self.assertEqual(res, {'done': True})
        ok, _e, res = self.do('security.port_allow_add', port_id=1, entry='?')
        self.assertTrue(ok)
        self.assertTrue(res['errors'])

    def test_own_call_known(self):
        ok, _e, res = self.do('security.own_call_known', call='MD2SAW-1', path='', hours=24)
        self.assertTrue(ok)
        self.assertEqual(res, {'errors': []})
        ok, _e, res = self.do('security.own_call_known_remove', call='MD2SAW-1')
        self.assertEqual(res, {'done': True})


class TestCfgSet(Case):
    def test_merge_keeps_a_change_made_elsewhere(self):
        base_cfg = self.sec.admin.get_cfg()
        other = dict(base_cfg, retention_days=base_cfg['retention_days'] + 1)     # e.g. the CLI, meanwhile
        self.assertEqual(self.sec.admin.set_cfg(other, who='test'), [])
        edit = dict(base_cfg, ban_base_min=25)
        ok, _e, res = self.do('security.cfg_set', base=base_cfg, edit=edit)
        self.assertTrue(ok)
        self.assertEqual(res, {'errors': [], 'overwritten': []})
        now = self.sec.admin.get_cfg()
        self.assertEqual(now['ban_base_min'], 25)
        self.assertEqual(now['retention_days'], base_cfg['retention_days'] + 1)
        self.assertTrue(any(r.get('service') == 'gui' and r.get('action') == 'sec_cfg' for r in self.audit()))

    def test_invalid_config_changes_nothing(self):
        base_cfg = self.sec.admin.get_cfg()
        ok, _e, res = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, ban_base_min=-5))
        self.assertTrue(ok)
        self.assertTrue(res['errors'])
        self.assertEqual(self.sec.admin.get_cfg()['ban_base_min'], base_cfg['ban_base_min'])


class TestCfgSetRechte85(Case):
    """ RECHTE>KOORDINATION-85: SOLL 1/2 and the three KANN, each with its counter check """

    def test_incoming_mode_never_over_cfg_set(self):
        base_cfg = self.sec.admin.get_cfg()
        ok, error, _r = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, incoming_mode='reject'))
        self.assertFalse(ok)
        self.assertIn('security.incoming_set', error)
        self.assertEqual(self.sec.admin.get_cfg()['incoming_mode'], base_cfg['incoming_mode'])
        # counter check: closed meanwhile over its own way; a save of the rules tab with the old value keeps it
        self.assertEqual(self.sec.admin.set_incoming_mode('reject', save=False, who='test'), [])
        ok, _e, res = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, ban_base_min=25))
        self.assertTrue(ok)
        self.assertEqual(res['errors'], [])
        now = self.sec.admin.get_cfg()
        self.assertEqual((now['incoming_mode'], now['ban_base_min']), ('reject', 25))

    def test_version_and_cli_rights_stay(self):
        base_cfg = self.sec.admin.get_cfg()
        for key, value in (('version', 99), ('cli_rights', 7)):
            with self.subTest(key):
                ok, error, _r = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, **{key: value}))
                self.assertFalse(ok)
                self.assertIn(key, error)
                self.assertEqual(self.sec.admin.get_cfg()[key], base_cfg[key])
        # counter check: the same values pass, the value in force stays even if the window's copy is older
        migrated = base_cfg['cli_rights'] + 1
        self.assertEqual(self.sec.admin.set_cfg(dict(base_cfg, cli_rights=migrated), save=False, who='test'), [])
        ok, _e, res = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, retention_days=30))
        self.assertTrue(ok)
        self.assertEqual(res['errors'], [])
        now = self.sec.admin.get_cfg()
        self.assertEqual((now['cli_rights'], now['version'], now['retention_days']),
                         (migrated, base_cfg['version'], 30))

    def test_base_and_edit_same_fields(self):
        base_cfg = self.sec.admin.get_cfg()
        edit = dict(base_cfg)
        del edit['f2b_log']
        ok, error, _r = self.do('security.cfg_set', base=base_cfg, edit=edit)
        self.assertFalse(ok)
        self.assertIn('same fields', error)
        ok, _e, _r = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg))      # counter check
        self.assertTrue(ok)

    def test_merge_and_write_under_the_lock(self):
        from core.security import config
        seen = []
        real = config.merge_cfg

        def spy(*a, **k):
            seen.append(self.sec.admin._lock.locked())
            return real(*a, **k)
        base_cfg = self.sec.admin.get_cfg()
        with mock.patch.object(config, 'merge_cfg', spy):
            ok, _e, _r = self.do('security.cfg_set', base=base_cfg, edit=dict(base_cfg, ban_base_min=26))
        self.assertTrue(ok)
        self.assertEqual(seen[:1], [True])
        self.assertFalse(self.sec.admin._lock.locked())                    # counter check: released after
        self.assertEqual(self.sec.admin.get_cfg()['ban_base_min'], 26)

    def test_update_cfg_errors_change_nothing(self):
        before = self.sec.admin.get_cfg()
        errors, extra = self.sec.admin.update_cfg(lambda cur: (dict(cur, ban_base_min=-1), 'x'), who='test')
        self.assertTrue(errors)
        self.assertEqual(extra, 'x')
        self.assertEqual(self.sec.admin.get_cfg(), before)
        self.assertFalse(self.sec.admin._lock.locked())

    def test_port_allow_remove_normalized(self):
        self.assertEqual(self.do('security.port_allow_add', port_id=1, entry='MD1ABC')[2], {'errors': []})
        self.assertEqual(self.do('security.port_allow_remove', port_id=1, entry='md1abc')[2], {'done': True})
        self.assertEqual(self.do('security.port_allow_remove', port_id=1, entry='md1abc')[2], {'done': False})


if __name__ == '__main__':
    unittest.main()
