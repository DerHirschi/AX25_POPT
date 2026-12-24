""" System-Web stage B, step B1: the frame for actions (web/sys_actions.py; sketch SKIZZE_SYSWEB_STUFE_B §4, §10,
SECURITY>WEB-30). No real action: a test registry with a harmless action. Each check of §4 with its counter test.
Calls MD<n>xxx, addresses RFC 5737, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import time
import unittest
from unittest import mock

from web import sys_actions
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import (ACT_RATE, ACT_WINDOW, AUDIT_REFUSED_GAP, SUDO_WINDOW, Action, ActionRefused,
                             ActionRegistry, install_actions)
from web.sys_auth import SysAccounts
from tests.test_web_server import WebEnv
from tests.test_web_sys import PW, Entry, StubFacade, user_db

TARGET = 'MD7ABC'


class Clock:
    def __init__(self):
        self.now = time.monotonic()

    def __call__(self):
        return self.now


class Demo:
    """ harmless actions: 'note' (operator), 'note_admin' (admin, sudo), 'ban' (target an address) """
    def __init__(self):
        self.ran = []
        self.state = {TARGET: 'v1', 'MD8BAD': 'v1', '192.0.2.7': 'v1'}
        self.fail = None

    def clean(self, raw):
        return raw if isinstance(raw, str) and raw in self.state else None

    def fp(self, target):
        return self.state.get(target)

    def check(self, target, ctx):
        return 'own_target' if target == 'MD8BAD' else ''

    def run(self, target, ctx):
        if self.fail:
            raise self.fail
        self.ran.append((target, ctx['user'], ctx['role']))
        return {'done': target, 'ok': 'page must not set this'}

    def registry(self):
        reg = ActionRegistry()
        reg.register(Action('note', 'operator', self.run, self.clean, self.fp, self.check))
        reg.register(Action('note_admin', 'admin', self.run, self.clean, self.fp, self.check, sudo=True))
        reg.register(Action('ban', 'admin', self.run, self.clean, self.fp))
        return reg


class ActHelpers:
    """ HTTP helpers of the action tests (B1 here, B2 in test_web_sys_actions_bbs) """
    def post(self, path, body, cookie='', csrf='', act=True, raw=False):
        c = self.conn()
        headers = {'Host': self.host(), 'Content-Type': 'application/json', 'X-CSRF': csrf}
        if cookie:
            headers['Cookie'] = cookie
        if act:
            headers['X-Act'] = '1'
        c.request('POST', path, body=json.dumps(body), headers=headers)
        r = c.getresponse()
        data = r.read()
        data = json.loads(data) if data else {}
        return (r.status, data, r.getheader('Set-Cookie')) if raw else (r.status, data)

    def login(self, call='MD1SYS'):
        """ -> (cookie, csrf) of a new sysop session """
        cookie, csrf = self.session(self.conn())
        status, data, set_cookie = self.post('/api/login', {'call': call, 'password': PW}, cookie, csrf,
                                             act=False, raw=True)
        self.assertEqual(status, 200, call)
        return set_cookie.split(';')[0], data['csrf']

    def act(self, name, target=TARGET, fp='v1', who=None, act=True):
        cookie, csrf = who or self.login()
        return self.post('/api/act/' + name, {'target': target, 'fp': fp}, cookie, csrf, act=act)

    def audits(self, kind='sys_action'):
        return [c for c in self.sec.names('audit') if c[1][1] == kind]


class TestSysActions(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), StubFacade())
        self.demo = Demo()
        self.clock = Clock()
        self.gate = install_actions(self.api, registry=self.demo.registry())
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True
        self.lock = {'on': False}
        patcher = mock.patch('web.sys_actions.is_remote_locked', lambda: self.lock['on'])
        patcher.start()
        self.addCleanup(patcher.stop)

    # ------------------------------------------------------------------ 1 switch and code stage
    def test_registry_of_the_running_popt(self):
        """ each action only with its own release: R43 B2 bbs_hold_release (admin, sudo), B3 bbs_mail_trash (admin),
        R46 B4 sec_unban (admin, sudo), R47 C1 rule_off, C2 web_account_down (operator), rule_off_guarded, C3 login_unlock (admin, sudo) """
        reg = sys_actions.build_registry(StubFacade())
        self.assertEqual(reg.names(), ('bbs_hold_release', 'bbs_mail_trash', 'login_unlock', 'rule_off', 'rule_off_guarded',
                                       'sec_unban', 'web_account_down'))
        self.assertEqual((reg.get('sec_unban').role, reg.get('sec_unban').sudo), ('admin', True))
        self.assertEqual((reg.get('bbs_mail_trash').role, reg.get('bbs_mail_trash').sudo), ('admin', False))
        self.assertEqual((reg.get('bbs_hold_release').role, reg.get('bbs_hold_release').sudo), ('admin', True))
        api = SysApi(self.make_listener({}), SysAccounts(self.db, {'block_list': []}), StubFacade())
        self.assertEqual(sorted(p for (_m, p) in api.listener.app.routes if p.startswith('/api/act')),
                         ['/api/act/bbs_hold_release', '/api/act/bbs_mail_trash', '/api/act/login_unlock',
                          '/api/act/rule_off', '/api/act/rule_off_guarded',
                          '/api/act/sec_unban', '/api/act/web_account_down'])
        self.assertIn(('POST', '/api/sudo'), api.listener.app.routes)

    def test_switch_off_by_default_and_only_true(self):
        from cfg.web_cfg import getNew_web_area_cfg
        self.assertIs(getNew_web_area_cfg('sys')['sys_actions'], False)
        self.assertNotIn('sys_actions', getNew_web_area_cfg('bbs'))
        who = self.login()
        for value in (False, None, 1, 'true', 'on'):
            self.listener.cfg['sys_actions'] = value
            self.assertEqual(self.act('note', who=who)[0], 404, value)
        self.listener.cfg.pop('sys_actions')
        self.assertEqual(self.act('note', who=who)[0], 404)
        self.listener.cfg['sys_actions'] = True
        with mock.patch.object(sys_actions, 'ACT_STAGE', 'A'):
            self.assertEqual(self.act('note', who=who)[0], 404)
        self.assertEqual(self.demo.ran, [])
        self.assertEqual(self.act('note', who=who)[0], 200)                 # counter test

    def test_switch_local_only(self):
        """ SECURITY>WEB-30 1: never by PRP SET_CONFIG / remote admin, an import may switch it off, never on """
        from cfg.cfg_transfer import IMPORT_NEVER_SWITCHED_ON, _never_switched_on
        from cfg.schema import remote_write_refused
        from cfg.schema.web import ENTRIES
        self.assertTrue(remote_write_refused('web.sys.sys_actions'))
        entry = [e for e in ENTRIES if e['path'] == 'web.sys.sys_actions'][0]
        self.assertEqual((entry['remote'], entry['type'], entry['owner']), (False, 'bool', 'DEV-Web'))
        self.assertIn(('sys', 'sys_actions'), IMPORT_NEVER_SWITCHED_ON['web'])
        new = {'sys': {'sys_actions': True}}
        _never_switched_on({'sys': {'sys_actions': False}}, new, ('sys', 'sys_actions'))
        self.assertIs(new['sys']['sys_actions'], False)
        new = {'sys': {'sys_actions': False}}                                 # off: taken
        _never_switched_on({'sys': {'sys_actions': True}}, new, ('sys', 'sys_actions'))
        self.assertIs(new['sys']['sys_actions'], False)
        new = {'sys': {'sys_actions': True}}                                  # on locally and in the file: stays
        _never_switched_on({'sys': {'sys_actions': True}}, new, ('sys', 'sys_actions'))
        self.assertIs(new['sys']['sys_actions'], True)

    def test_unknown_action_404(self):
        who = self.login()
        self.assertEqual(self.act('nothing', who=who)[0], 404)
        self.assertEqual(self.act('note', who=who)[0], 200)

    # ------------------------------------------------------------------ 2-4
    def test_peer_must_be_loopback(self):
        who = self.login()
        with mock.patch('web.sys_actions.is_loopback', lambda ip: False):
            self.assertEqual(self.act('note', who=who), (403, {'error': 403, 'key': 'local'}))
        self.assertEqual(self.demo.ran, [])

    def test_remote_lock_ends_the_session(self):
        cookie, csrf = self.login()
        with mock.patch('web.api_sys.is_remote_locked', lambda: True):
            self.assertIn(self.act('note', who=(cookie, csrf))[0], (401, 403))  # the server's recheck or the gate
        self.assertEqual(self.demo.ran, [])
        self.assertEqual(self.act('note', who=(cookie, csrf))[0], 401)        # session gone

    def test_needs_x_act_and_csrf(self):
        cookie, csrf = self.login()
        self.assertEqual(self.act('note', who=(cookie, csrf), act=False), (403, {'error': 403, 'key': 'act'}))
        self.assertEqual(self.act('note', who=(cookie, 'wrong-csrf'))[0], 403)
        self.assertIn(self.act('note', who=('', csrf))[0], (401, 403))       # no session
        self.assertEqual(self.demo.ran, [])
        self.assertEqual(self.act('note', who=(cookie, csrf))[0], 200)

    # ------------------------------------------------------------------ 5-6
    def test_account_fresh_each_action(self):
        cookie, csrf = self.login('MD6OPR')
        self.db.db['MD6OPR'].blocked = True
        self.assertEqual(self.act('note', who=(cookie, csrf))[0], 401)
        cookie, csrf = self.login('MD1SYS')
        self.db.db['MD1SYS'].gui_role = 'operator'                             # role taken away: not the session's
        self.assertEqual(self.act('note', who=(cookie, csrf))[0], 401)
        self.assertEqual(self.demo.ran, [])

    def test_account_check_itself(self):
        """ the gate asks _account_ok itself (not only the server's recheck): False or an exception -> 401 """
        who = self.login()
        for answer in (lambda *a: False, mock.Mock(side_effect=RuntimeError('db'))):
            with mock.patch.object(self.api, '_account_ok', answer):
                with mock.patch.object(self.listener, 'recheck_every', 3600.0):
                    self.assertEqual(self.act('note', who=who)[0], 401)
            who = self.login()
        self.assertEqual(self.demo.ran, [])

    def test_role(self):
        viewer = self.login('MD2VWR')
        self.assertEqual(self.act('note', who=viewer), (403, {'error': 403, 'key': 'role'}))
        operator = self.login('MD6OPR')
        self.assertEqual(self.act('ban', '192.0.2.7', who=operator)[:1], (403,))
        self.assertEqual(self.act('note', who=operator)[0], 200)
        self.assertEqual(self.act('ban', '192.0.2.7', who=self.login())[0], 200)
        self.assertEqual([r[1:] for r in self.demo.ran], [('MD6OPR', 'operator'), ('MD1SYS', 'admin')])

    # ------------------------------------------------------------------ 7 rate
    def test_rate_per_user_over_all_sessions(self):
        first, second = self.login(), self.login()
        for i in range(ACT_RATE):
            self.assertEqual(self.act('note', who=(first, second)[i % 2])[0], 200)
        self.assertEqual(self.act('note', who=second), (429, {'error': 429, 'key': 'rate'}))
        self.assertEqual(self.act('ban', '192.0.2.7', who=first)[0], 429)       # one budget for all actions
        self.assertEqual(self.act('note', who=self.login('MD6OPR'))[0], 200)    # another user: own budget
        self.clock.now += ACT_WINDOW
        self.assertEqual(self.act('note', who=first)[0], 200)

    def test_rate_abuse_from_third_full_window(self):
        who = self.login()
        for window in range(3):
            for _ in range(ACT_RATE):
                self.act('note', who=who)
            self.assertEqual(self.act('note', who=who)[0], 429)
            self.assertEqual(len(self.sec.reports('http_abuse')), 1 if window == 2 else 0, window)
            self.clock.now += ACT_WINDOW
        self.clock.now += 3 * ACT_WINDOW                                         # a pause: count from new
        for _ in range(ACT_RATE + 1):
            self.act('note', who=who)
        self.assertEqual(len(self.sec.reports('http_abuse')), 1)

    # ------------------------------------------------------------------ 8 sudo
    def test_sudo_window(self):
        who = self.login()
        self.assertEqual(self.act('note_admin', who=who)[0], 200)                # login counts as the check
        self.clock.now = time.monotonic() + SUDO_WINDOW + 1    # login stamps auth_at by the real clock
        self.assertEqual(self.act('note_admin', who=who), (403, {'error': 403, 'key': 'sudo'}))
        self.assertEqual(self.act('note', who=who)[0], 200)                      # without sudo: still fine
        cookie, csrf = who
        self.assertEqual(self.post('/api/sudo', {'password': 'Wrong-Test-Pw-1'}, cookie, csrf)[0], 401)
        self.assertTrue(self.sec.reports('login_fail'))
        self.assertEqual(self.act('note_admin', who=who)[0], 403)
        self.assertEqual(self.post('/api/sudo', {'password': 123}, cookie, csrf)[0], 400)
        self.gate._clock = time.monotonic                                       # /api/sudo stamps the real clock
        self.assertEqual(self.post('/api/sudo', {'password': PW}, cookie, csrf), (200, {'ok': True}))
        self.assertEqual(self.act('note_admin', who=who)[0], 200)
        self.assertTrue(self.audits('sys_sudo'))
        self.assertFalse(any(PW in repr(c) for c in self.sec.calls))            # never a password in a line

    def test_sudo_off_with_the_switch(self):
        cookie, csrf = self.login()
        self.listener.cfg['sys_actions'] = False
        self.assertEqual(self.post('/api/sudo', {'password': PW}, cookie, csrf)[0], 404)

    # ------------------------------------------------------------------ 9-10 target
    def test_target_cleaned_and_fingerprint(self):
        who = self.login()
        for bad in (None, 5, ['MD7ABC'], 'MD7ABC ', 'MD9XYZ', {'a': 1}):
            self.assertEqual(self.act('note', bad, who=who), (400, {'error': 400, 'key': 'target'}), bad)
        self.demo.state[TARGET] = 'v2'                                          # changed since the page read it
        self.assertEqual(self.act('note', fp='v1', who=who), (409, {'error': 409, 'key': 'changed'}))
        self.assertEqual(self.act('note', fp=None, who=who)[0], 409)
        self.assertEqual(self.demo.ran, [])
        self.assertEqual(self.act('note', fp='v2', who=who)[0], 200)

    def test_target_rules(self):
        who = self.login()
        self.assertEqual(self.act('note', 'MD8BAD', who=who), (403, {'error': 403, 'key': 'target'}))
        with mock.patch.object(self.demo, 'check', mock.Mock(side_effect=ValueError('x'))):
            gate_reg = self.demo.registry()                                     # check raising: refused
            self.gate.registry = gate_reg
            self.assertEqual(self.act('note', who=who)[0], 403)
        self.assertEqual(self.demo.ran, [])

    # ------------------------------------------------------------------ 11 run
    def test_remote_lock_checked_again_at_the_run(self):
        """ Security M3: a lock that came while the action waited (core queue) refuses it """
        def queue(fn):
            self.lock['on'] = True
            return fn()
        self.gate.executor = queue
        self.assertEqual(self.act('note')[:1], (403,))
        self.assertEqual(self.demo.ran, [])
        self.assertTrue(any(c[2].get('why') == 'remote_lock' for c in self.audits()))
        self.lock['on'] = False
        self.gate.executor = sys_actions.direct_executor
        self.assertEqual(self.act('note')[0], 200)

    def test_action_failure_is_500_never_ok(self):
        who = self.login()
        self.demo.fail = OSError('disk')
        self.assertEqual(self.act('note', who=who), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')
        self.demo.fail = ActionRefused('gone')
        self.assertEqual(self.act('note', who=who), (403, {'error': 403, 'key': 'gone'}))
        self.demo.fail = None
        status, data = self.act('note', who=who)
        self.assertEqual((status, data), (200, {'done': TARGET, 'ok': True}))

    # ------------------------------------------------------------------ 12 audit
    def test_audit_fields_masked_and_refusals_throttled(self):
        admin = self.login()
        self.assertEqual(self.act('ban', '192.0.2.7', who=admin)[0], 200)
        line = self.audits()[-1]
        self.assertEqual((line[2]['call'], line[2]['act'], line[2]['role'], line[2]['result']),
                         ('MD1SYS', 'ban', 'admin', 'ok'))
        self.assertTrue(line[2]['target'].startswith('host-'))
        self.assertNotIn('192.0.2', repr(self.sec.calls[-1]))
        viewer = self.login('MD2VWR')
        before = len(self.audits())
        for _ in range(5):
            self.act('note', who=viewer)
        self.assertEqual(len(self.audits()) - before, 1)                         # once per (user, reason)
        self.act('note', who=viewer, act=False)
        self.assertEqual(len(self.audits()) - before, 2)                         # another reason: a line
        self.clock.now += AUDIT_REFUSED_GAP
        self.act('note', who=viewer)
        self.assertEqual(len(self.audits()) - before, 3)

    def test_registry_rules(self):
        reg = ActionRegistry()
        good = Action('x', 'viewer', print, print, print)
        reg.register(good)
        with self.assertRaises(ValueError):
            reg.register(good)
        for bad in (Action('y', 'sysop', print, print, print), Action('a/b', 'admin', print, print, print),
                    ('z', 'admin')):
            with self.assertRaises(ValueError):
                reg.register(bad)


if __name__ == '__main__':
    unittest.main()
