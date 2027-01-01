"""
PRIO 100 W2 (berichte/SKIZZE_SYSWEB_P100.md §5 W2, KOORDINATION release 28.12.): the way 'call' and the step-up of
the System-Web bridge (web/sys_bridge.py) behind the ActionGate checks 1-7 (web/sys_actions.admit).

- only names of CALLS; the switch web.sys.sys_actions off: 404; not loopback, remote lock, no X-Act, a stale
  account, a role too low and the rate limit refuse before the facade is asked;
- the facade decides as for the remote GUI: its refusal (CommandRefused) and StepUpRequired come back; the step-up
  goes to the facade's step_up (the password is not kept, not logged);
- job_done of a call reaches the page with name, ok and error text, never a result;
- the audit names 'ui:<name>' and the area, never a value;
- settings forms (web/sys_forms.py): fields from the schema with the facade's redacted values, a save sends only
  the changed fields; the bridge refuses a field outside the form, a bad value, a redacted or fixed field, a switch
  turned on, a limit raised and an old version, before the facade; else cfg.patch of only those paths with
  base_version (CORE-158), never a mark '***'.
Calls MD<n>xxx, addresses loopback and RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import copy
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.web_cfg import getNew_web_cfg
from core.ui_port import commands, net_admin, queries
from test_gui_net_api_r66 import PW
from test_web_sys_bridge_p100 import ADMIN, IP, OP, Env
from web import sys_bridge, sys_forms
from web.app import error_response
from web.sys_actions import ACT_RATE, ActionGate, ActionRegistry

CMD = 'zzsys.set'
SECRET_VALUE = 'MD9ZZZ-value-not-in-audit'


class AuditLog:
    def __init__(self):
        self.lines = []
        self.abuses = []

    def audit(self, kind, user, ip, **detail):
        self.lines.append((kind, user, ip, detail))

    def abuse(self, ip, user, why):
        self.abuses.append((ip, user, why))


class FakeSysApi:
    """ what the ActionGate needs of web.api_sys.SysApi """
    def __init__(self):
        self.listener = SimpleNamespace(security=AuditLog(), sessions=SimpleNamespace(drop=lambda cookie: None))
        self.locked = False
        self.fresh = True

    def _locked_out(self, req, what):
        return error_response(403) if self.locked else None

    def _account_ok(self, user, data=None):
        return self.fresh


class W2Env(Env):
    def setUp(self):
        super().setUp()
        self.got = []

        def run(core, area='', value=None):
            self.got.append((area, value))
            return None
        commands.command(CMD, role='admin', local_only=True, args={'area': str, 'value': object})(run)
        self.addCleanup(commands.COMMANDS.pop, CMD, None)
        patcher = mock.patch.dict(sys_bridge.CALLS, {CMD: 'admin'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sys_api = FakeSysApi()
        self.on = True
        self.gate = ActionGate(self.sys_api, ActionRegistry(), lambda: self.on)
        self.bridge.gate = self.gate

    def admin(self, key='a1'):
        sess = self.sess(key, 'admin')
        sess.user = ADMIN
        sess.csrf = 'x'
        self.assertTrue(self.bridge.open(sess, ADMIN, PW, IP))
        return sess

    def call_req(self, sess, body, ip=IP, act='1'):
        req = self.req(sess, body)
        req.ip = ip
        req.headers = {'X-Act': act} if act else {}
        req.cookie = 'c'
        return req

    def call(self, sess, body, **kw):
        return self.bridge.call(self.call_req(sess, body, **kw))

    def audits(self):
        return [line for line in self.sys_api.listener.security.lines if line[0] == 'sys_action']

    def events(self, sess):
        req = self.req(sess, query='seq=0&wait=1')
        return self.body(self.bridge.events(req))['events']


class TestCall(W2Env):
    def test_call_goes_through_the_facade_and_ends_as_job_done(self):
        sess = self.admin()
        resp = self.call(sess, {'name': CMD, 'args': {'area': 'web', 'value': SECRET_VALUE}})
        self.assertEqual(resp.status, 200, resp.body)
        job = self.body(resp)['job_id']
        done = []
        for _ in range(40):
            done = [e for e in self.events(sess) if e['kind'] == 'job_done']
            if done:
                break
        self.assertEqual(self.got, [('web', SECRET_VALUE)])
        self.assertEqual(len(done), 1)
        fields = done[0]['f']
        self.assertEqual((fields['id'], fields['name'], fields['ok'], fields['call']), (job, CMD, True, True))
        self.assertNotIn('result', fields)
        line = self.audits()[-1]
        self.assertEqual((line[1], line[3]['act'], line[3]['target'], line[3]['result']),
                         (ADMIN, 'ui:' + CMD, 'area=web', 'sent'))
        self.assertNotIn(SECRET_VALUE, json.dumps(self.sys_api.listener.security.lines))

    def test_audit_target_is_a_name_only(self):
        # SECURITY>WEB-79 SOLL 1: a client's area text never raw in the audit
        sess = self.admin()
        for i, area in enumerate(('web\r\nX=1', 'a' * 1000, 'wäb', 3)):
            with self.subTest(area=area):
                self.call(sess, {'name': CMD, 'args': {'area': area, 'value': i}})
                self.assertEqual(self.audits()[-1][3]['target'], 'area=?')
        self.call(sess, {'name': CMD, 'args': {'area': 'port_cfgs', 'value': 9}})
        self.assertEqual(self.audits()[-1][3]['target'], 'area=port_cfgs')

    def test_only_names_of_calls(self):
        sess = self.admin()
        for body in ({'name': 'cfg.save'}, {'name': 'zzsys.other'}, {'name': 3}, [], None):
            with self.subTest(body=body):
                self.assertEqual(self.call(sess, body).status, 404)
        self.assertEqual(self.got, [])

    def test_body_with_other_keys_or_bad_args(self):
        sess = self.admin()
        for body in ({'name': CMD, 'args': [], }, {'name': CMD, 'args': {}, 'reveal': True},
                     {'name': CMD, 'args': {}, 'step_up': True}):
            with self.subTest(body=body):
                resp = self.call(sess, body)
                self.assertEqual((resp.status, self.body(resp)['key']), (400, 'body'))
        self.assertEqual(self.got, [])

    def test_gate_checks_before_the_facade(self):
        sess = self.admin()
        body = {'name': CMD, 'args': {'area': 'web', 'value': 1}}
        self.on = False
        self.assertEqual(self.call(sess, body).status, 404)                    # 1 switch
        self.on = True
        self.assertEqual(self.call(sess, body, ip='192.0.2.9').status, 403)     # 2 loopback
        self.assertEqual(self.call(sess, body, act='').status, 403)             # 4 X-Act
        self.sys_api.locked = True
        self.assertEqual(self.call(sess, body).status, 403)                     # 3 remote lock
        self.sys_api.locked = False
        self.sys_api.fresh = False
        self.assertEqual(self.call(sess, body).status, 401)                     # 5 account
        self.sys_api.fresh = True
        sess.data['gui_role'] = 'operator'
        self.assertEqual(self.body(self.call(sess, body))['key'], 'role')      # 6 role
        self.assertEqual(self.got, [])

    def test_rate_limit_is_the_budget_of_the_actions(self):
        sess = self.admin()
        # another area each time: the facade itself refuses the same command while it still waits (429 there)
        codes = [self.call(sess, {'name': CMD, 'args': {'area': 'a%d' % i, 'value': 1}}).status
                 for i in range(ACT_RATE + 2)]
        self.assertEqual(codes[:ACT_RATE], [200] * ACT_RATE)
        self.assertEqual(codes[ACT_RATE:], [429, 429])
        self.assertEqual(self.audits()[-1][3]['why'], 'rate')

    def test_operator_login_is_refused_by_the_facade_too(self):
        # the page role says admin, the facade login is an operator: the facade refuses (its role decides)
        sess = self.sess('o1', 'admin')
        sess.user = OP
        self.assertTrue(self.bridge.open(sess, OP, PW, IP))
        resp = self.call(sess, {'name': CMD, 'args': {'area': 'web', 'value': 1}})
        self.assertEqual(resp.status, 403, resp.body)
        self.assertEqual(self.got, [])
        self.assertEqual(self.audits()[-1][3]['result'], 'refused')

    def test_no_bridge_login_or_no_gate(self):
        sess = self.sess('n1', 'admin')
        sess.user = ADMIN
        self.assertEqual(self.call(sess, {'name': CMD, 'args': {}}).status, 503)
        self.bridge.gate = None
        self.assertEqual(self.call(sess, {'name': CMD, 'args': {}}).status, 404)


class TestStepUp(W2Env):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(net_admin, 'STEP_UP_ALWAYS', frozenset({CMD}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_step_up_required_then_given(self):
        sess = self.admin()
        body = {'name': CMD, 'args': {'area': 'web', 'value': 1}}
        resp = self.call(sess, body)
        self.assertEqual(resp.status, 403, resp.body)
        self.assertIn('StepUpRequired', resp.body.decode('utf-8'))
        self.assertEqual(self.got, [])
        bad = self.bridge.step_up(self.call_req(sess, {'password': 'wrong-' + PW}))
        self.assertNotEqual(bad.status, 200)
        good = self.bridge.step_up(self.call_req(sess, {'password': PW}))
        self.assertEqual(good.status, 200, good.body)
        self.assertEqual(self.call(sess, dict(body, args={'area': 'web2', 'value': 1})).status, 200)
        kinds = [line[0] for line in self.sec.calls if line[0] == 'audit']
        self.assertTrue(kinds)
        self.assertNotIn(PW, json.dumps([str(c) for c in self.sec.calls]))

    def test_step_up_body_and_gate(self):
        sess = self.admin()
        for body in ({}, {'password': ''}, {'password': 3}, {'password': 'x' * 300}, {'password': PW, 'x': 1}):
            with self.subTest(body=body):
                self.assertEqual(self.bridge.step_up(self.call_req(sess, body)).status, 400)
        self.on = False
        self.assertEqual(self.bridge.step_up(self.call_req(sess, {'password': PW})).status, 404)
        self.on = True
        self.assertEqual(self.bridge.step_up(self.call_req(sess, {'password': PW}, ip='192.0.2.9')).status, 403)


class TestCallsForPage(W2Env):
    def test_views_lists_the_calls_of_the_role(self):
        sess = self.admin()
        req = self.req(sess)
        self.assertIn(CMD, self.body(self.bridge.views(req))['calls'])
        self.on = False
        self.assertEqual(self.body(self.bridge.views(req))['calls'], [])
        self.on = True
        sess.data['gui_role'] = 'operator'
        # W2-1: an operator page lists only the catalog commands of its role (the admin CALLS not)
        calls = self.body(self.bridge.views(req))['calls']
        self.assertNotIn(CMD, calls)
        self.assertTrue(all(commands.COMMANDS[n].role in ('viewer', 'operator') for n in calls), calls)

    def test_calls_of_the_bridge_are_known_facade_commands(self):
        from core.ui_port import areas
        import importlib
        for module in areas.AREA_MODULES:
            importlib.import_module(module)
        for name, role in sys_bridge.CALLS.items():
            if name == CMD:
                continue
            with self.subTest(name=name):
                self.assertIn(name, commands.COMMANDS)
                self.assertEqual(commands.COMMANDS[name].role, role)


class FormEnv(W2Env):
    def setUp(self):
        super().setUp()
        self.area = getNew_web_cfg()
        self.area.pop('gui', None)
        self.area['sys']['host'] = '***'            # an address redacted by the facade (no TLS)
        self.area['sys']['enabled'] = True
        self.area['bbs']['enabled'] = False
        self.version = 7
        # stand-ins of the core's cfg.get / cfg.patch (the real ones: test_web_sys_form_roundtrip_w2p)
        patcher = mock.patch.dict(queries.QUERIES)
        patcher.start()
        self.addCleanup(patcher.stop)
        queries.QUERIES.pop(sys_forms.READ, None)
        queries.query(sys_forms.READ, role='admin', local_only=True, args={'area': str})(
            lambda core, area: {'area': area, 'version': self.version, 'value': copy.deepcopy(self.area)})
        self.sets = []

        def fake_patch(core, area, changes, base_version):
            self.sets.append((area, changes, base_version))
        patcher = mock.patch.dict(commands.COMMANDS)
        patcher.start()
        self.addCleanup(patcher.stop)
        commands.COMMANDS.pop(sys_bridge.FORM_COMMAND, None)
        commands.command(sys_bridge.FORM_COMMAND, role='admin', local_only=True,
                         args={'area': str, 'changes': dict, 'base_version': int})(fake_patch)
        # net_admin's own cfg.patch rules belong to DEV-Core (tests there); here only the bridge's rules
        patcher = mock.patch.dict(net_admin.ARG_RULES, {sys_bridge.FORM_COMMAND: lambda args, rec: ''})
        patcher.start()
        self.addCleanup(patcher.stop)

    def get_form(self, sess, query='form=web'):
        req = self.req(sess, query=query)
        return self.bridge.form(req)

    def save(self, sess, changes, version=None, **extra):
        body = dict({'form': 'web', 'version': self.version if version is None else version, 'changes': changes},
                    **extra)
        return self.bridge.form_save(self.call_req(sess, body))


class TestForm(FormEnv):
    def test_fields_from_the_schema_with_the_values_of_the_facade(self):
        sess = self.admin()
        resp = self.get_form(sess)
        self.assertEqual(resp.status, 200, resp.body)
        data = self.body(resp)
        self.assertEqual((data['form'], data['version'], data['writable']), ('web', 7, True))
        fields = {f['path']: f for f in data['fields']}
        self.assertEqual(fields['web.sys.max_conn']['value'], self.area['sys']['max_conn'])
        # W2-4: "only narrower" ended - the facade decides (net_admin), local switches and secrets stay fixed
        self.assertEqual(fields['web.sys.max_conn']['rule'], 'free')
        self.assertEqual(fields['web.sys.enabled']['rule'], 'free')
        self.assertEqual(fields['web.sys.port']['rule'], 'free')
        self.assertEqual(fields['web.sys.sys_actions']['rule'], 'fixed')
        self.assertEqual((fields['web.sys.host']['value'], fields['web.sys.host']['redacted'],
                          fields['web.sys.host']['rule']), ('***', True, 'fixed'))
        self.assertTrue(all(f['label'] for f in data['fields']))

    def test_not_writable_with_the_switch_off_or_for_an_operator_page(self):
        sess = self.admin()
        self.on = False
        self.assertFalse(self.body(self.get_form(sess))['writable'])
        self.on = True
        sess.data['gui_role'] = 'operator'
        self.assertFalse(self.body(self.get_form(sess))['writable'])

    def test_unknown_form(self):
        sess = self.admin()
        for query in ('form=gui', 'form=web&form=web', 'x=1', 'form=' + 'w' * 80):
            with self.subTest(query=query):
                self.assertEqual(self.get_form(sess, query).status, 404)

    def test_the_facade_decides_the_read(self):
        # the facade login is an operator: its read of the area is refused there, the form says so
        sess = self.sess('o2', 'admin')
        sess.user = OP
        self.assertTrue(self.bridge.open(sess, OP, PW, IP))
        self.assertEqual(self.get_form(sess).status, 403)


class TestFormSave(FormEnv):
    def test_changes_go_to_cfg_patch_with_the_version(self):
        # W2-4: also wider (a limit up, a switch on) - the facade's net_admin decides at the core
        sess = self.admin()
        resp = self.save(sess, {'web.sys.max_conn': 8, 'web.sys.enabled': False, 'web.bbs.enabled': True,
                                'web.sys.idle_minutes': self.area['sys']['idle_minutes'] + 5})
        self.assertEqual(resp.status, 200, resp.body)
        for _ in range(100):
            if self.sets:
                break
            self.events(sess)
        area, changes, base = self.sets[0]
        self.assertEqual((area, base), ('web', 7))
        # only the changed paths below the area - never the rest, never the facade's marks '***' (SECURITY>WEB-80)
        self.assertEqual(changes, {'sys.max_conn': 8, 'sys.enabled': False, 'bbs.enabled': True,
                                   'sys.idle_minutes': self.area['sys']['idle_minutes'] + 5})
        line = self.audits()[-1]
        self.assertEqual((line[3]['act'], line[3]['target'], line[3]['result']),
                         ('ui:cfg.patch', 'area=web', 'sent'))

    def test_a_mark_is_never_sent(self):
        self.assertEqual(sys_forms.patch_changes('web', {'web.sys.max_conn': 8}), {'sys.max_conn': 8})
        for checked in ({'web.sys.tls_cert': '***'}, {'web.bbs.allowed_hosts': ['a.example', '***']},
                        {'web.x': {'k': '***'}}, {'bbs_main.x': 1}, {'web': 1}):
            with self.subTest(checked=checked), self.assertRaises(ValueError):
                sys_forms.patch_changes('web', checked)

    def test_refused_before_the_facade(self):
        sess = self.admin()
        cases = (({'web.sys.host': '192.0.2.5'}, 403, 'rule'),          # redacted and fixed
                 ({'web.sys.sys_actions': True}, 403, 'rule'),          # a local switch (SECURITY>WEB-79)
                 ({'web.sys.max_conn': 'many'}, 400, 'value'),          # schema
                 ({'web.sys.max_conn': 0}, 400, 'value'),               # range
                 ({'web.gui.enabled': False}, 400, 'path'),             # not in the form
                 ({'bbs_main.x': 1}, 400, 'path'),
                 ({}, 400, 'changes'),
                 ({'web.sys.max_conn': 8, 'web.sys.sys_actions': True}, 403, 'rule'))     # one refused: all
        for changes, status, key in cases:
            with self.subTest(changes=changes):
                resp = self.save(sess, changes)
                self.assertEqual((resp.status, self.body(resp)['key']), (status, key))
        self.assertEqual(self.sets, [])

    def test_old_version_body_and_unchanged(self):
        sess = self.admin()
        resp = self.save(sess, {'web.sys.max_conn': 8}, version=6)
        self.assertEqual((resp.status, self.body(resp)['key']), (409, 'changed'))
        for body in ({'form': 'web', 'version': '7', 'changes': {}}, {'form': 'gui', 'version': 7, 'changes': {}},
                     {'form': 'web', 'version': 7, 'changes': {}, 'reveal': True}):
            with self.subTest(body=body):
                self.assertEqual(self.bridge.form_save(self.call_req(sess, body)).status, 400)
        same = self.save(sess, {'web.sys.max_conn': self.area['sys']['max_conn']})
        self.assertEqual((same.status, self.body(same).get('unchanged')), (200, True))
        self.assertEqual(self.sets, [])

    def test_gate_first(self):
        sess = self.admin()
        self.on = False
        self.assertEqual(self.save(sess, {'web.sys.max_conn': 8}).status, 404)
        self.on = True
        req = self.call_req(sess, {'form': 'web', 'version': 7, 'changes': {'web.sys.max_conn': 8}}, act='')
        self.assertEqual(self.bridge.form_save(req).status, 403)
        self.assertEqual(self.sets, [])


class TestFormRules(unittest.TestCase):
    def test_every_rule_names_a_field_of_its_form(self):
        from cfg import cfg_schema
        for name, (area, group, _title, rules) in sys_forms.FORMS.items():
            paths = {item['path'] for item in cfg_schema.describe(group, 0)}
            for path, rule in rules.items():
                with self.subTest(path=path):
                    self.assertIn(path, paths)
                    self.assertIn(rule, ('off', 'down', 'fixed', 'free', 'system'))

    def test_local_switches_secrets_and_security_stay_fixed(self):
        # W2-4: what stays fixed in the bridge whatever the facade says
        from cfg import cfg_schema
        self.assertEqual(sys_forms.FORMS['web'][3]['web.sys.sys_actions'], 'fixed')     # SECURITY>WEB-79
        for name, (area, _group, _title, rules) in sys_forms.FORMS.items():
            self.assertNotIn(area, sys_forms.GUI_AREAS)
            for path, rule in rules.items():
                with self.subTest(path=path):
                    if cfg_schema.is_secret(path) or area in sys_forms.FIXED_AREAS or path in sys_forms.FIXED_PATHS:
                        self.assertEqual(rule, 'fixed')
                    self.assertIn(rule, ('free', 'fixed', 'system'))

    def test_a_form_for_every_area_of_the_schema(self):
        from cfg import cfg_schema
        areas = {e['path'].split('.')[0] for e in cfg_schema.SCHEMA if '*' not in e['path'].split('.')}
        self.assertEqual(set(sys_forms.FORMS), areas - sys_forms.GUI_AREAS)
        self.assertGreater(len(sys_forms.FORMS), 20)

    def test_write_rule_schema_mode_takes_only_remote_fields(self):
        with mock.patch.object(sys_forms, 'WRITE_RULE', 'schema'):
            self.assertEqual(sys_forms.write_rule('mh_cfg.x', {'secret': False, 'remote': True}), 'free')
            self.assertEqual(sys_forms.write_rule('mh_cfg.x', {'secret': False, 'remote': False}), 'fixed')
        self.assertEqual(sys_forms.write_rule('mh_cfg.x', {'secret': False, 'remote': False}), 'free')
        self.assertEqual(sys_forms.write_rule('mh_cfg.x', {'secret': True, 'remote': True}), 'fixed')


class TestPageWays(unittest.TestCase):
    def test_no_command_in_a_beat(self):
        with open('web/static/sys/sys.js', encoding='utf-8') as f:
            js = f.read()
        self.assertNotIn('setInterval', js)
        self.assertIn('window.confirm(ask)', js[js.index('function formSave'):js.index('function formAnswer')])


if __name__ == '__main__':
    unittest.main()
