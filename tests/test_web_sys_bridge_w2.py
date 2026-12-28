"""
PRIO 100 W2 (berichte/SKIZZE_SYSWEB_P100.md §5 W2, KOORDINATION release 28.12.): the way 'call' and the step-up of
the System-Web bridge (web/sys_bridge.py) behind the ActionGate checks 1-7 (web/sys_actions.admit).

- only names of CALLS; the switch web.sys.sys_actions off: 404; not loopback, remote lock, no X-Act, a stale
  account, a role too low and the rate limit refuse before the facade is asked;
- the facade decides as for the remote GUI: its refusal (CommandRefused) and StepUpRequired come back; the step-up
  goes to the facade's step_up (the password is not kept, not logged);
- job_done of a call reaches the page with name, ok and error text, never a result;
- the audit names 'ui:<name>' and the area, never a value.
Calls MD<n>xxx, addresses loopback and RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import commands, net_admin
from test_gui_net_api_r66 import PW
from test_web_sys_bridge_p100 import ADMIN, IP, OP, Env
from web import sys_bridge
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
        self.assertEqual(self.body(self.bridge.views(req))['calls'], [])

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


class TestPageWays(unittest.TestCase):
    def test_no_command_in_a_beat(self):
        with open('web/static/sys/sys.js', encoding='utf-8') as f:
            js = f.read()
        self.assertNotIn('setInterval', js)


if __name__ == '__main__':
    unittest.main()
