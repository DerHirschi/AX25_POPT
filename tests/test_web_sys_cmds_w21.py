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
                     'prp.gpio_client_send', 'cfg.set', 'cfg.patch'):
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
