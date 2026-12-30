"""
PRIO 100 W2-1 (berichte/PLAN_P100_W2W3_R83.md, KOORDINATION 30.12.): the command catalog of System-Web comes from
the facade (web/sys_cmds.py, web/sys_bridge.py) - no table of rights in web/.

- the catalog of a login = what its facade login offered (commands.names_for('net', role)), known to the core,
  minus the interactive streams and cfg.* (EXCLUDED, question 3); a core without the list: no catalog;
- /api/ui/call takes a catalog name after the ActionGate checks 1-7 with the command's own role; any other name
  404, nothing runs; the facade decides again (role, REMOTE_SYSTEM without its switch);
- /api/ui/commands?area= gives the forms of one area from the argument check (types, required, choices, secret);
  /api/ui/views lists the areas;
- Gegenprobe: without the catalog in the bridge a catalog command is 404 (test_without_catalog_nothing_free).
Calls MD<n>xxx, addresses loopback and RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import unittest
from unittest import mock

from core.ui_port import commands, net_admin
from web.sys_actions import ACT_RATE
from test_gui_net_api_r66 import PW
from test_web_sys_bridge_p100 import ADMIN, IP, OP
from test_web_sys_bridge_w2 import W2Env
from web import sys_bridge, sys_cmds

OPCMD = 'zzcat.set'         # operator, from the net
ADMCMD = 'zzcat.admin'      # admin, from the net
SYSCMD = 'zzcat.sys'        # admin, local_only: from the net through net_admin, which says REMOTE_SYSTEM
STREAM = 'zzcat.stream'     # an interactive stream (added to EXCLUDED here): never in the catalog
SECRET_VALUE = 'MD9ZZZ-pw-not-in-audit'


class CatEnv(W2Env):
    def setUp(self):
        self.ran = []
        for name, role in ((OPCMD, 'operator'), (ADMCMD, 'admin'), (SYSCMD, 'admin'), (STREAM, 'operator')):
            self._register(name, role)
        for patcher in (mock.patch.object(net_admin, 'REMOTE_SYSTEM', net_admin.REMOTE_SYSTEM | {SYSCMD}),
                        mock.patch.object(sys_cmds, 'EXCLUDED', sys_cmds.EXCLUDED | {STREAM}),
                        mock.patch.dict(sys_cmds.EXCLUDED_WHY, {STREAM: 'stream'})):
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()

    def _register(self, name, role):
        def run(core, call='', password='', mode='a', n=0):
            self.ran.append((name, call, n))
        run.__doc__ = 'a test command\n  of the catalog'
        commands.command(name, role=role, local_only=name == SYSCMD,
                         args={'call': str, 'password': (str, ''), 'mode': (str, 'a'), 'n': (int, 0)},
                         choices={'mode': ('a', 'b')})(run)
        self.addCleanup(commands.COMMANDS.pop, name, None)

    def operator(self, key='o1'):
        sess = self.sess(key, 'operator')
        sess.user = OP
        sess.csrf = 'x'
        self.assertTrue(self.bridge.open(sess, OP, PW, IP))
        return sess

    def wait_ran(self, n=1):
        for _ in range(200):
            if len(self.ran) >= n:
                return
            import time
            time.sleep(0.01)

    def commands_of(self, sess, area='zzcat'):
        req = self.req(sess, query='area=' + area)
        return self.bridge.commands(req)


class TestCatalog(unittest.TestCase):
    def test_streams_and_settings_are_never_in_it(self):
        from core.ui_port import areas
        areas.load()
        offered = commands.names_for('net', 'admin')
        cat = sys_cmds.catalog(offered)
        self.assertGreater(len(cat), 200)
        self.assertTrue(set(cat) <= set(offered))
        for name in cat:
            with self.subTest(name=name):
                self.assertFalse(name.startswith(sys_cmds.EXCLUDED_PREFIXES))
                self.assertNotIn(name, sys_cmds.EXCLUDED)
        for name in ('chan.send', 'converse.console', 'tncterm.send', 'prp.shell_client_send',
                     'prp.gpio_client_send', 'cfg.set', 'cfg.patch', 'wizard.apply', 'meshchat.send'):
            with self.subTest(name=name):
                self.assertTrue(sys_cmds.excluded(name))
                self.assertNotIn(name, cat)

    def test_every_exclusion_has_a_reason_and_names_real_commands(self):
        from core.ui_port import areas
        areas.load()
        for key in list(sys_cmds.EXCLUDED) + list(sys_cmds.EXCLUDED_PREFIXES):
            with self.subTest(key=key):
                self.assertIn(sys_cmds.EXCLUDED_WHY[key], ('stream', 'form'))
                self.assertTrue(any(n == key or n.startswith(key) for n in commands.COMMANDS), key)

    def test_allowed_config_setters_and_ui_send_stay(self):
        # KOORDINATION W2-1 review, decisions 2 and 3: the facade covers these (net_admin), so they stay
        from core.ui_port import areas
        areas.load()
        cat = sys_cmds.catalog(commands.names_for('net', 'admin'))
        for name in ('security.cfg_set', 'dx.set_cfg', 'sched.set_options', 'routing.config_apply', 'sound.set',
                     'sound.voice_set', 'conn.comp_set', 'port.apply_cfg', 'ui.send'):
            with self.subTest(name=name):
                if name in commands.names_for('net', 'admin'):
                    self.assertIn(name, cat)
                self.assertEqual(sys_cmds.excluded(name), '')
        self.assertFalse([n for n in cat if n.startswith('wizard.')])

    def test_secret_flag_from_the_redaction_rules_of_the_facade(self):
        from core.ui_port import areas
        areas.load()

        def secret(name, arg):
            return {a['name']: a['secret'] for a in sys_cmds.describe(name)['args']}[arg]
        # C6: pin, code and the passwords come from the facade's rules, not from parts of names here
        expect = {('bbs.fwdneg_start', 'code'): True, ('chan.priv_login', 'sys_pw'): True,
                  ('gui.own_password_set', 'old_password'): True, ('gui.own_password_set', 'new_password'): True,
                  ('chan.priv_login', 'ch_id'): False, ('ft.pause', 'key'): False,
                  ('guestbook.add', 'text'): False, ('guestbook.add', 'pinned'): False}
        for (name, arg), want in expect.items():
            if name not in commands.COMMANDS or arg not in commands.COMMANDS[name].args:
                continue
            with self.subTest(name=name, arg=arg):
                self.assertIs(secret(name, arg), want)
        for name, args in commands.AUDIT_REDACT.items():
            if name in commands.COMMANDS and not sys_cmds.excluded(name):
                for arg in args:
                    if arg in commands.COMMANDS[name].args and arg not in commands.AUDIT_LENGTH.get(name, ()) \
                            and arg not in commands.AUDIT_SWITCH.get(name, ()):
                        with self.subTest(name=name, arg=arg):
                            self.assertTrue(sys_cmds.is_secret(name, arg))

    def test_no_list_no_catalog(self):
        self.assertEqual(sys_cmds.catalog(None), [])
        self.assertEqual(sys_cmds.catalog('chan.set_rnr'), [])
        self.assertEqual(sys_cmds.catalog(['no.such', 3]), [])

    def test_describe_every_command_of_the_table_as_json(self):
        from core.ui_port import areas
        areas.load()
        for name in sys_cmds.catalog(commands.names_for('net', 'admin')):
            with self.subTest(name=name):
                form = sys_cmds.describe(name)
                json.dumps(form)
                self.assertLessEqual(len(form['doc']), sys_cmds.DOC_MAX)
                self.assertEqual([a['name'] for a in form['args']], list(commands.COMMANDS[name].args))
        self.assertIsNone(sys_cmds.describe('no.such'))


class TestCall(CatEnv):
    def test_a_catalog_command_goes_through_the_facade(self):
        sess = self.operator()
        resp = self.call(sess, {'name': OPCMD, 'args': {'call': 'MD1ABC', 'password': SECRET_VALUE, 'n': 2}})
        self.assertEqual(resp.status, 200, resp.body)
        self.wait_ran()
        self.assertEqual(self.ran, [(OPCMD, 'MD1ABC', 2)])
        line = self.audits()[-1]
        self.assertEqual((line[3]['act'], line[3]['target'], line[3]['result']),
                         ('ui:' + OPCMD, 'call=MD1ABC', 'sent'))
        self.assertNotIn(SECRET_VALUE, json.dumps(self.sys_api.listener.security.lines))

    def test_a_stream_or_an_unknown_name_is_404_and_nothing_runs(self):
        sess = self.admin()
        for name in (STREAM, 'cfg.set', 'zzcat.none', 'chan.send'):
            with self.subTest(name=name):
                self.assertEqual(self.call(sess, {'name': name, 'args': {'call': 'MD1ABC'}}).status, 404)
        self.assertEqual(self.ran, [])

    def test_the_role_of_the_command_is_check_6_and_the_facade_offers_only_its_own(self):
        sess = self.operator()
        # an admin command is not in an operator's catalog: 404 before the gate
        self.assertEqual(self.call(sess, {'name': ADMCMD, 'args': {'call': 'MD1ABC'}}).status, 404)
        # the page says operator, the catalog of an admin login has the admin command: check 6 refuses
        adm = self.admin('a2')
        adm.data['gui_role'] = 'operator'
        resp = self.call(adm, {'name': ADMCMD, 'args': {'call': 'MD1ABC'}})
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'role'))
        self.assertEqual(self.ran, [])

    def test_names_of_a_wrong_type_or_spelling_are_404_and_audited_once(self):
        sess = self.admin()
        for name in (['x'], 3, 'CFG.SET', ' chan.send', 'zzcat.set\u200b', 'ZZCAT.SET', None, {'a': 1}):
            with self.subTest(name=repr(name)):
                self.assertEqual(self.call(sess, {'name': name, 'args': {'call': 'MD1ABC'}}).status, 404)
        self.assertEqual(self.ran, [])
        unknown = [a for a in self.audits() if a[3]['why'] == 'unknown']
        self.assertEqual(len(unknown), 1)                   # once per user and gap (the gate's throttle)
        self.assertEqual(unknown[0][3]['act'], 'ui:?')
        self.assertEqual(unknown[0][3]['target'], 'name=?')     # ['x'] first: never raw
        self.assertNotIn('\u200b', json.dumps(self.sys_api.listener.security.lines))

    def test_unknown_name_in_the_audit_only_as_a_name(self):
        sess = self.admin()
        self.call(sess, {'name': 'CFG.SET', 'args': {}})
        self.assertEqual(self.audits()[-1][3]['target'], 'name=CFG.SET')

    def test_real_core_only_and_excluded_names_are_404(self):
        from core.ui_port import areas
        areas.load()
        sess = self.admin('a5')
        for name in ('notify.popup_take', 'ft.ftp_put_path', 'prp.shell_client_send', 'tncterm.send',
                     'converse.console', 'chan.send', 'meshchat.send', 'wizard.apply', 'cfg.set'):
            with self.subTest(name=name):
                self.assertEqual(self.call(sess, {'name': name, 'args': {}}).status, 404)

    def test_rate_limit_of_catalog_calls(self):
        sess = self.operator()
        codes = [self.call(sess, {'name': OPCMD, 'args': {'call': 'MD%dABC' % i}}).status
                 for i in range(ACT_RATE + 2)]
        self.assertEqual(codes[:ACT_RATE], [200] * ACT_RATE)
        self.assertEqual(codes[ACT_RATE:], [429, 429])
        self.assertEqual(self.audits()[-1][3]['why'], 'rate')

    def test_too_large_or_too_deep_args_are_refused_and_nothing_runs(self):
        sess = self.operator()
        deep = 'x'
        for _ in range(60):
            deep = [deep]
        # (a number of 400 digits passes the facade's size check - reported to DEV-Core, not a rule of the bridge)
        for args in ({'call': 'M' * 200000}, {'call': deep},
                     {'call': 'MD1ABC', 'other': 1}, {'call': ['x'] * 100000}):
            with self.subTest(args=str(args)[:40]):
                resp = self.call(sess, {'name': OPCMD, 'args': args})
                self.assertNotEqual(resp.status, 200, resp.body)
        self.wait_ran()
        self.assertEqual(self.ran, [])

    def test_gate_first(self):
        sess = self.admin()
        body = {'name': ADMCMD, 'args': {'call': 'MD1ABC'}}
        self.on = False
        self.assertEqual(self.call(sess, body).status, 404)
        self.on = True
        self.assertEqual(self.call(sess, body, ip='192.0.2.9').status, 403)
        self.assertEqual(self.call(sess, body, act='').status, 403)
        self.assertEqual(self.ran, [])

    def test_remote_system_without_the_switch_the_facade_refuses(self):
        sess = self.admin()
        resp = self.call(sess, {'name': SYSCMD, 'args': {'call': 'MD1ABC'}})
        self.assertEqual(resp.status, 403, resp.body)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.audits()[-1][3]['result'], 'refused')

    def test_without_catalog_nothing_free(self):
        # Gegenprobe: the bridge without the catalog (a core before PRIO 137 sends no list) - no free call
        with mock.patch.object(sys_bridge, '_catalog', lambda offered: []):
            sess2 = self.sess('a3', 'admin')
            sess2.user = ADMIN
            sess2.csrf = 'x'
            self.assertTrue(self.bridge.open(sess2, ADMIN, PW, IP))
        self.assertEqual(self.call(sess2, {'name': ADMCMD, 'args': {'call': 'MD1ABC'}}).status, 404)
        self.assertEqual(self.ran, [])


class TestForms(CatEnv):
    def test_commands_of_an_area(self):
        sess = self.admin()
        body = self.body(self.commands_of(sess))
        names = [c['name'] for c in body['commands']]
        self.assertEqual(names, [ADMCMD, OPCMD, SYSCMD])
        form = body['commands'][1]
        self.assertEqual((form['role'], form['doc'], form['remote_system']), ('operator', 'a test command of the catalog',
                                                                              False))
        args = {a['name']: a for a in form['args']}
        self.assertEqual((args['call']['type'], args['call']['required'], args['call']['secret']), ('text', True, False))
        self.assertEqual((args['password']['secret'], args['password']['default']), (True, ''))
        self.assertEqual(args['mode']['choices'], ['a', 'b'])
        self.assertEqual((args['n']['type'], args['n']['default']), ('int', 0))
        self.assertTrue(body['commands'][2]['remote_system'])
        self.assertNotIn(STREAM, names)
        self.assertEqual(self.body(self.commands_of(sess, 'tncterm'))['commands'], [])

    def test_operator_switch_off_and_bad_area(self):
        sess = self.operator()
        self.assertEqual([c['name'] for c in self.body(self.commands_of(sess))['commands']], [OPCMD])
        self.on = False
        self.assertEqual(self.body(self.commands_of(sess))['commands'], [])
        for area in ('', 'zz cat', 'a' * 40, 'zz.cat'):
            with self.subTest(area=area):
                self.assertEqual(self.commands_of(sess, area).status, 400)
        nobody = self.sess('n1', 'admin')
        self.assertEqual(self.commands_of(nobody).status, 503)

    def test_views_list_the_areas(self):
        sess = self.admin()
        body = self.body(self.bridge.views(self.req(sess)))
        self.assertIn(['zzcat', 3], body['command_areas'])
        self.assertNotIn(STREAM, body['calls'])


if __name__ == '__main__':
    unittest.main()
