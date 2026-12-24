""" System-Web stage C: actions that act only on this station (web/sys_actions_local.py; KOORDINATION R47, nothing
on air, audit, off by default). Through the real ActionGate, the real SysApi, the real SysFacade and the real
RuleApi over the fakes of tests/test_automation_rule_api. Calls MD<n>xxx, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import time
import os
import unittest
from types import SimpleNamespace

from automation.rule_api import RuleApi
from web import register
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import ACT_WINDOW, SUDO_WINDOW
from web.register import Registrations
from web.sys_actions_local import NAME_ACCOUNT_DOWN, NAME_LOGIN_UNLOCK, NAME_RULE_OFF, NAME_RULE_OFF_GUARDED
from web.sys_auth import SysAccounts
from web.sys_facade import SysFacade, account_fp
from tests.test_automation_rule_api import FakeCfg, FakeManager, FakeSecurity, beacon_rule, rule
from tests.test_web_sys import PW, Entry, StubFacade, user_db
from tests.test_web_register import Clock as RegClock, Sec
from tests.test_web_server import WebEnv
from tests.test_web_sysop_accounts import ListingAccounts
from tests.test_web_sys_actions import ActHelpers, Clock

PATH = '/api/act/' + NAME_RULE_OFF


class LocalFacade(StubFacade):
    """ the stub for the other sections, rules through the real SysFacade over the real RuleApi """
    def __init__(self, api):
        super().__init__()
        self.real = SysFacade(rule_api=api)

    def rule_fps(self):
        return self.real.rule_fps()

    def rule_off(self, rule_id, fp, by_call):
        return self.real.rule_off(rule_id, fp, by_call)


class TestRuleOff(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        builtin = rule('gpio_alarm_sysop_alarm_17', builtin=True, actions=[{'type': 'gpio_follow', 'pin': 17}],
                       trigger={'type': 'alarm', 'alarm': 'sysop'})
        self.cfg = FakeCfg([beacon_rule('a'), beacon_rule('b', name='Zweite'), beacon_rule('c', enabled=False),
                            rule('alarm'), rule('fan', actions=[{'type': 'var', 'name': 'x', 'on': '1', 'off': '0'},
                                                                {'type': 'gpio_set', 'pin': 17}])])
        self.rsec = FakeSecurity()
        self.man = FakeManager([builtin])
        self.rapi = RuleApi(get_manager=lambda: self.man, cfg=self.cfg, security=self.rsec)
        self.facade = LocalFacade(self.rapi)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def rows(self):
        return {r['id']: r for r in self.facade.real.section('rules', role='admin')['items']}

    def off(self, rid, fp=None, who=None):
        cookie, csrf = who or self.login()
        return self.post(PATH, {'target': rid, 'fp': self.rows()[rid]['fp'] if fp is None else fp}, cookie, csrf)

    def enabled(self, rid):
        return next(r['enabled'] for r in self.cfg.raw['rules'] if r['id'] == rid)

    def test_operator_switches_an_own_rule_off_through_rule_api(self):
        status, data = self.off('b', who=self.login('MD6OPR'))
        self.assertEqual((status, data), (200, {'off': True, 'why': '', 'ok': True}))
        self.assertFalse(self.enabled('b'))
        self.assertTrue(self.enabled('a'))
        self.assertEqual((self.cfg.saves, self.man.reloads), (1, 1))
        self.assertEqual(self.rsec.entries[-1][1:3], ('rule_set', 'WEB MD6OPR'))     # rule_api audits who
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result'], line['target'], line['role']),
                         (NAME_RULE_OFF, 'ok', 'rule b', 'operator'))

    def test_viewer_not_and_switch(self):
        self.assertEqual(self.off('a', who=self.login('MD2VWR')), (403, {'error': 403, 'key': 'role'}))
        self.listener.cfg['sys_actions'] = False
        self.assertEqual(self.off('a')[0], 404)
        self.assertTrue(self.enabled('a'))

    def test_only_own_rules_that_are_on_have_an_fp(self):
        rows = self.rows()
        self.assertEqual({rid for rid, r in rows.items() if r['fp']}, {'a', 'b', 'alarm', 'fan'})
        self.assertEqual({rid for rid, r in rows.items() if r['guarded']}, {'alarm', 'fan', 'gpio_alarm_sysop_alarm_17'})
        self.assertIsNone(rows['c']['fp'])                                     # already off
        self.assertIsNone(rows['gpio_alarm_sysop_alarm_17']['fp'])             # builtin: never
        from automation.rule_api import fingerprint
        who = self.login()
        for rid in ('c', 'gpio_alarm_sysop_alarm_17'):                         # an fp computed anyway: 409
            self.assertEqual(self.off(rid, fp=fingerprint(self.rapi.get_rule(rid)), who=who)[0], 409, rid)
        self.assertEqual(self.cfg.saves, 0)

    def guarded(self, rid, who=None, name=NAME_RULE_OFF_GUARDED):
        cookie, csrf = who or self.login()
        return self.post('/api/act/' + name, {'target': rid, 'fp': self.rows()[rid]['fp']}, cookie, csrf)

    def test_alarm_and_protection_rules_only_admin_with_sudo(self):
        """ SECURITY>WEB-41 MUSS 1: sysop_msg, mqtt_publish, gpio_* (or unknown) -> admin with sudo """
        opr = self.login('MD6OPR')
        for rid in ('alarm', 'fan'):                                        # operator: neither way
            self.assertEqual(self.off(rid, who=opr)[0], 409, rid)            # rule_off has no fp for it
            self.assertEqual(self.guarded(rid, who=opr), (403, {'error': 403, 'key': 'role'}), rid)
        self.assertEqual((self.enabled('alarm'), self.enabled('fan')), (True, True))
        old = self.login()
        self.clock.now = time.monotonic() + SUDO_WINDOW + 1    # login stamps auth_at by the real clock
        self.assertEqual(self.guarded('alarm', who=old), (403, {'error': 403, 'key': 'sudo'}))
        self.assertTrue(self.enabled('alarm'))
        self.clock.now -= SUDO_WINDOW + 1                                   # the password just given again
        self.assertEqual(self.guarded('alarm', who=old), (200, {'off': True, 'why': '', 'ok': True}))
        self.assertFalse(self.enabled('alarm'))
        self.assertEqual(self.guarded('b')[0], 409)                         # a plain rule: not this way
        self.assertEqual(self.off('a', who=self.login('MD6OPR'))[0], 200)   # counter check: operator, beacon rule

    def test_unknown_or_no_action_is_guarded(self):
        from web.sys_facade import rule_guarded
        self.assertTrue(rule_guarded({'actions': [{'type': 'beacon'}, {'type': 'new_kind'}]}))
        self.assertTrue(rule_guarded({'actions': []}))
        self.assertTrue(rule_guarded({'actions': ['beacon']}))
        self.assertTrue(rule_guarded(None))
        self.assertFalse(rule_guarded({'actions': [{'type': t} for t in ('beacon', 'aprs_beacon', 'automail',
                                                                          'connect_cmd', 'var', 'text_variant',
                                                                          'dx_mode')]}))
        for t in ('sysop_msg', 'mqtt_publish', 'gpio_set', 'gpio_pulse', 'gpio_follow'):
            self.assertTrue(rule_guarded({'actions': [{'type': 'beacon'}, {'type': t}]}), t)

    def test_changed_meanwhile_is_409(self):
        who = self.login()
        fp = self.rows()['a']['fp']
        self.cfg.raw['rules'][0]['name'] = 'Umbenannt'                         # editor changed it
        self.assertEqual(self.off('a', fp=fp, who=who), (409, {'error': 409, 'key': 'changed'}))
        self.assertTrue(self.enabled('a'))

    def test_changed_between_gate_and_lock_is_off_false(self):
        """ rule_api checks the fp once more under its lock: the gate's fp goes to switch_off (ctx['fp']) """
        orig = self.rapi.switch_off

        def edit_first(rule_id, who='', expect=None):
            self.cfg.raw['rules'][0]['name'] = 'Umbenannt'                     # between the gate and the lock
            return orig(rule_id, who=who, expect=expect)
        self.rapi.switch_off = edit_first
        self.assertEqual(self.off('a'), (200, {'off': False, 'why': 'changed', 'ok': True}))
        self.assertTrue(self.enabled('a'))

    def test_targets_checked(self):
        who = self.login()
        for bad in (None, '', 'x' * 41, 'a\x00', 'a\n', 5, ['a'], {'id': 'a'}):
            self.assertEqual(self.post(PATH, {'target': bad, 'fp': 'x'}, *who), (400, {'error': 400, 'key': 'target'}),
                             repr(bad)[:20])
        self.clock.now += ACT_WINDOW
        self.assertEqual(self.off('a', fp='0' * 16, who=who)[0], 409)
        self.assertEqual(self.post(PATH, {'target': 'zz', 'fp': '0' * 16}, *who)[0], 409)
        self.assertEqual(self.cfg.saves, 0)

    def test_not_stored_is_500(self):
        def broken():
            raise OSError('disk')
        self.cfg.save_MAIN_CFG_to_file = broken
        self.assertEqual(self.off('a'), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertTrue(self.enabled('a'))                                     # rule_api put the old rules back
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')

    def test_no_automation_is_409(self):
        self.assertIsNone(SysFacade().rule_fps())
        self.facade.real = SysFacade()
        self.assertEqual(self.act(NAME_RULE_OFF, 'a', '0' * 16)[0], 409)


class RoleAccounts(ListingAccounts):
    """ lookup with the System-Web role of the entry, like web.auth.UserDBAccounts """
    def lookup(self, call):
        acc = super().lookup(call)
        if acc is not None:
            acc.role = self.entries[call].get('gui_role', '')
        return acc


class AccFacade(StubFacade):
    """ accounts through the real SysFacade over ListingAccounts, the change through the real Registrations (set
    active like a running BBS web) """
    def __init__(self, acc):
        super().__init__()
        self.real = SysFacade(accounts=acc)

    def account_fps(self):
        return self.real.account_fps()

    def account_down(self, call, state, by_call):
        return self.real.account_down(call, state, by_call)


class TestAccountDown(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.acc = RoleAccounts(MD3FUL={'web_state': 'full', 'web_pw_hash': 'x', 'web_pw_set': '2026-12-01'},
                                MD4LIM={'web_state': 'limited', 'web_pw_hash': 'x'},
                                MD5PEN={'web_state': 'pending', 'web_pw_hash': 'x'},
                                MD7OFF={'web_state': 'off', 'web_pw_hash': 'x'},
                                MD8ADM={'web_state': 'full', 'web_pw_hash': 'x', 'gui_role': 'admin'},
                                MD8OPR={'web_state': 'full', 'web_pw_hash': 'x', 'gui_role': 'operator'},
                                MD6OPR={'web_state': 'full', 'web_pw_hash': 'x'})
        self.regsec, self.ended = Sec(), []
        self.reg = Registrations(self.acc, self.regsec, on_change=self.ended.append, clock=RegClock())
        register.set_active(self.reg)
        self.addCleanup(register.set_active, None)
        self.facade = AccFacade(self.acc)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def fp(self, call):
        return next(r['fp'] for r in self.facade.real.section('accounts')['items'] if r['call'] == call)

    def down(self, call, state, fp=None, who=None):
        cookie, csrf = who or self.login()
        return self.post('/api/act/' + NAME_ACCOUNT_DOWN, {'target': {'call': call, 'state': state},
                                                           'fp': self.fp(call) if fp is None else fp}, cookie, csrf)

    def state(self, call):
        return self.acc.entries[call]['web_state']

    def test_operator_takes_an_account_down(self):
        who = self.login('MD6OPR')
        self.assertEqual(self.down('MD3FUL', 'limited', who=who), (200, {'done': True, 'why': '', 'ok': True}))
        self.assertEqual(self.state('MD3FUL'), 'limited')
        self.assertEqual(self.ended, [])                                    # limited: sessions stay (read only)
        self.assertEqual(self.down('MD3FUL', 'off', who=who)[0], 200)
        self.assertEqual((self.state('MD3FUL'), self.ended), ('off', ['MD3FUL']))   # off: its sessions end
        self.assertEqual(self.regsec.audits[-1][0], 'web_sysop_state')
        self.assertEqual(self.regsec.audits[-1][2], {'state': 'off', 'by': 'WEB MD6OPR'})
        self.assertEqual(self.down('MD5PEN', 'off', who=who)[0], 200)        # a pending registration too
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result'], line['target']), (NAME_ACCOUNT_DOWN, 'ok', 'account MD5PEN -> off'))

    def test_sysweb_accounts_and_the_own_one_never(self):
        """ SECURITY>WEB-42 MUSS 1: an account with a System-Web role is that sysop's login too """
        rows = {r['call']: r for r in self.facade.real.section('accounts')['items']}
        self.assertEqual([(rows[c]['fp'], rows[c]['sysweb']) for c in ('MD8ADM', 'MD8OPR')], [(None, True)] * 2)
        opr = self.login('MD6OPR')
        for call in ('MD8ADM', 'MD8OPR'):                                    # an fp computed anyway: 409
            fp = account_fp(self.acc.list_accounts()[[a['call'] for a in self.acc.list_accounts()].index(call)])
            for who in (opr, self.login()):
                self.assertEqual(self.down(call, 'off', fp=fp, who=who)[0], 409, call)
                self.clock.now += ACT_WINDOW / 4
        self.assertEqual(self.down('MD6OPR', 'off', who=opr), (403, {'error': 403, 'key': 'target'}))   # own
        self.assertEqual([self.state(c) for c in ('MD8ADM', 'MD8OPR', 'MD6OPR')], ['full'] * 3)
        self.assertEqual(self.down('MD3FUL', 'off', who=opr)[0], 200)        # counter check: a plain BBS account

    def test_role_not_readable_counts_as_set(self):
        def broken(call):
            raise OSError('db')
        self.acc.lookup = broken
        self.assertEqual(self.facade.real.account_fps(), {})
        self.assertIsNone(self.facade.real.section('accounts')['items'][0]['fp'])
        self.acc.lookup = lambda call: None                                  # no entry: the same
        self.assertEqual(self.facade.real.account_fps(), {})

    def test_never_up_never_the_same(self):
        who = self.login()
        for call, state in (('MD4LIM', 'limited'), ('MD7OFF', 'off'), ('MD7OFF', 'limited'), ('MD5PEN', 'limited')):
            self.assertEqual(self.down(call, state, who=who), (403, {'error': 403, 'key': 'target'}), (call, state))
            self.clock.now += ACT_WINDOW / 4
        self.assertEqual([self.state(c) for c in ('MD4LIM', 'MD5PEN', 'MD7OFF')], ['limited', 'pending', 'off'])
        self.assertEqual(self.regsec.audits, [])

    def test_targets_checked(self):
        who = self.login()
        for bad in ({'call': 'MD3FUL', 'state': 'full'}, {'call': 'MD3FUL', 'state': 'pending'},
                    {'call': 'md3ful', 'state': 'off'}, {'call': 'MD3FUL-1', 'state': 'off'},
                    {'call': 'MD3FUL', 'state': 'off', 'x': 1}, {'call': 'MD3FUL'}, ['MD3FUL', 'off'], 'MD3FUL', None,
                    {'call': 'ABCDEF', 'state': 'off'}):
            self.assertEqual(self.post('/api/act/' + NAME_ACCOUNT_DOWN, {'target': bad, 'fp': 'x'}, *who),
                             (400, {'error': 400, 'key': 'target'}), repr(bad)[:30])
        self.assertEqual(self.state('MD3FUL'), 'full')

    def test_changed_meanwhile_or_unknown_is_409(self):
        who = self.login()
        fp = self.fp('MD3FUL')
        self.acc.entries['MD3FUL']['web_state'] = 'limited'                  # another sysop meanwhile
        self.assertEqual(self.down('MD3FUL', 'off', fp=fp, who=who), (409, {'error': 409, 'key': 'changed'}))
        self.assertEqual(self.post('/api/act/' + NAME_ACCOUNT_DOWN, {'target': {'call': 'MD8NEW', 'state': 'off'},
                                                                       'fp': fp}, *who)[0], 409)
        self.assertEqual(self.state('MD3FUL'), 'limited')

    def test_viewer_not(self):
        self.assertEqual(self.down('MD3FUL', 'off', who=self.login('MD2VWR')), (403, {'error': 403, 'key': 'role'}))
        self.assertEqual(self.state('MD3FUL'), 'full')

    def test_bbs_web_not_running_changes_nothing(self):
        register.set_active(None)
        self.assertEqual(self.down('MD3FUL', 'off'), (200, {'done': False, 'why': 'not_running', 'ok': True}))
        self.assertEqual(self.state('MD3FUL'), 'full')

    def test_no_accounts_is_409(self):
        class Broken:
            def list_accounts(self):
                raise OSError('db')
        self.assertIsNone(SysFacade(accounts=Broken()).account_fps())
        self.facade.real = SysFacade(accounts=Broken())
        self.assertEqual(self.act(NAME_ACCOUNT_DOWN, {'call': 'MD3FUL', 'state': 'off'}, '0' * 16)[0], 409)


class WaitSecurity:
    """ core.security.api as C3 uses it: snapshot() with login_waits, admin.login_unlock(service, call, source) """
    def __init__(self):
        self.waits = [{'service': 'telnet', 'call': 'MD3ABC', 'fails': 4, 'left': 37.5},
                      {'service': 'bbs_call', 'call': 'MD4XYZ-7', 'fails': 6, 'left': 12.0},
                      {'service': 'telnet', 'call': '192.0.2.8', 'fails': 9, 'left': 99.0}]
        self.calls = []
        self.fail = None
        self.admin = SimpleNamespace(login_unlock=self.login_unlock)

    def snapshot(self):
        return {'status': {'running': True}, 'login_waits': [dict(w) for w in self.waits]}

    def login_unlock(self, service, call, source='manual'):
        if self.fail:
            raise self.fail
        self.calls.append((service, call, source))
        before = len(self.waits)
        self.waits = [w for w in self.waits if (w['service'], w['call']) != (service, call)]
        return len(self.waits) < before


class WaitFacade(StubFacade):
    def __init__(self, sec):
        super().__init__()
        self.real = SysFacade(popt_core=SimpleNamespace(get_security=lambda: sec))

    def login_wait_fps(self):
        return self.real.login_wait_fps()

    def login_unlock(self, service, call, by_call):
        return self.real.login_unlock(service, call, by_call)


class TestLoginUnlock(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.wsec = WaitSecurity()
        self.facade = WaitFacade(self.wsec)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def rows(self):
        return self.facade.real.section('security')['waits']

    def unlock(self, service, call, fp=None, who=None):
        cookie, csrf = who or self.login()
        if fp is None:
            fp = next(w['fp'] for w in self.rows() if (w['service'], w['call']) == (service, call))
        return self.post('/api/act/' + NAME_LOGIN_UNLOCK, {'target': {'service': service, 'call': call}, 'fp': fp},
                         cookie, csrf)

    def test_admin_lifts_a_wait_through_security_admin(self):
        self.assertEqual(self.unlock('bbs_call', 'MD4XYZ-7'), (200, {'unlocked': True, 'ok': True}))
        self.assertEqual(self.wsec.calls, [('bbs_call', 'MD4XYZ-7', 'WEB MD1SYS')])
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result'], line['target']), (NAME_LOGIN_UNLOCK, 'ok', 'login bbs_call MD4XYZ-7'))

    def test_rows_and_an_address_is_never_a_target(self):
        rows = self.rows()
        self.assertEqual([(w['call'], w['fails'], w['left'], bool(w['fp'])) for w in rows],
                         [('MD3ABC', 4, 37, True), ('MD4XYZ-7', 6, 12, True), (rows[2]['call'], 9, 99, False)])
        self.assertNotIn('192.0.2.8', json.dumps(rows))                       # masked, no fp
        who = self.login()
        self.assertEqual(self.post('/api/act/' + NAME_LOGIN_UNLOCK, {'target': {'service': 'telnet', 'call': '192.0.2.8'},
                                                                       'fp': 'x'}, *who)[0], 400)
        self.assertEqual(self.wsec.calls, [])

    def test_only_admin_with_sudo(self):
        self.assertEqual(self.unlock('telnet', 'MD3ABC', who=self.login('MD6OPR')), (403, {'error': 403, 'key': 'role'}))
        who = self.login()
        self.clock.now = time.monotonic() + SUDO_WINDOW + 1    # login stamps auth_at by the real clock
        self.assertEqual(self.unlock('telnet', 'MD3ABC', who=who), (403, {'error': 403, 'key': 'sudo'}))
        self.assertEqual(self.wsec.calls, [])

    def test_changed_or_gone_is_409(self):
        who = self.login()
        fp = next(w['fp'] for w in self.rows() if w['call'] == 'MD3ABC')
        self.wsec.waits[0]['fails'] = 5                                        # failed once more meanwhile
        self.assertEqual(self.unlock('telnet', 'MD3ABC', fp=fp, who=who), (409, {'error': 409, 'key': 'changed'}))
        self.assertEqual(self.unlock('prp', 'MD3ABC', fp=fp, who=who)[0], 409)  # another service
        self.wsec.waits = []                                                     # ran out
        self.assertEqual(self.unlock('telnet', 'MD3ABC', fp=fp, who=who)[0], 409)
        self.assertEqual(self.wsec.calls, [])

    def test_targets_checked(self):
        who = self.login()
        for bad in ({'service': 'telnet'}, {'service': 'Telnet', 'call': 'MD3ABC'}, {'service': 'telnet', 'call': 'md3abc'},
                    {'service': 'telnet', 'call': 'MD3ABC', 'x': 1}, {'service': 'tel net', 'call': 'MD3ABC'},
                    {'service': 'telnet', 'call': 'MD3ABC-123'}, ['telnet', 'MD3ABC'], None, 'MD3ABC'):
            self.assertEqual(self.post('/api/act/' + NAME_LOGIN_UNLOCK, {'target': bad, 'fp': 'x'}, *who),
                             (400, {'error': 400, 'key': 'target'}), repr(bad)[:30])

    def test_errors(self):
        r = next(w for w in self.rows() if w['call'] == 'MD3ABC')
        self.wsec.fail = OSError('sec')
        self.assertEqual(self.act(NAME_LOGIN_UNLOCK, {'service': 'telnet', 'call': 'MD3ABC'}, r['fp']),
                         (500, {'error': 500, 'key': 'action_failed'}))
        self.facade.real = SysFacade()
        self.assertIsNone(self.facade.real.login_wait_fps())
        self.clock.now += ACT_WINDOW
        self.assertEqual(self.act(NAME_LOGIN_UNLOCK, {'service': 'telnet', 'call': 'MD3ABC'}, r['fp'])[0], 409)


class TestLocalPage(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')

    def read(self, name):
        with open(os.path.join(self.ROOT, name), encoding='utf-8') as f:
            return f.read()

    def test_rule_off_asks_and_never_switches_on(self):
        js, html = self.read('sys.js'), self.read('index.html')
        self.assertIn("act(r.guarded ? 'rule_off_guarded' : 'rule_off', r.id, r.fp,", js)
        self.assertIn("const may = r.fp && (!r.guarded || offGuarded);", js)
        self.assertIn("actions.indexOf('rule_off') >= 0", js)
        self.assertIn("window.confirm('Regel „' + name", js)
        self.assertIn('id="th-rule-off" hidden', html)
        self.assertNotIn('rule_on', js)
        self.assertIn("act('web_account_down', { call: a.call, state: state }, a.fp,", js)
        self.assertIn("{ full: ['limited', 'off'], limited: ['off'], pending: ['off'] }[a.state] || []", js)
        self.assertIn('id="th-acc-down" hidden', html)
        self.assertIn("a.fp && a.call !== $('who').textContent ? accountButtons(a)", js)
        self.assertIn("act('login_unlock', { service: w.service, call: w.call }, w.fp,", js)
        self.assertIn("if (unlock) { cells.push([w.fp ? unlockButton(w) : '', 'act']); }", js)
        self.assertIn('id="th-unlock" hidden', html)
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')


if __name__ == '__main__':
    unittest.main()
