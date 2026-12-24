""" System-Web stage B4: lift a ban (web/sys_actions_sec.py; KOORDINATION R46, plan A3: admin only, sudo, question,
audit, off by default). Through the real ActionGate, the real SysApi and the real SysFacade over a fake security
system. Calls MD<n>xxx, addresses RFC 5737, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import time
import os
import unittest
from types import SimpleNamespace

from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import ACT_WINDOW, SUDO_WINDOW
from web.sys_actions_sec import NAME_UNBAN
from web.sys_auth import SysAccounts
from web.sys_facade import EVENTS_MAX, SysFacade
from tests.test_web_sys import PW, Entry, StubFacade, user_db
from tests.test_web_server import WebEnv
from tests.test_web_sys_actions import ActHelpers, Clock

PATH = '/api/act/' + NAME_UNBAN
IP_A, IP_B, NET_C = '192.0.2.17', '198.51.100.4', '203.0.113.0/24'


class FakeSecurity:
    """ core.security.api as the facade uses it: snapshot() with the bans, unban(key, source, who) """
    def __init__(self):
        self.bans = [{'key': IP_A, 'start': 100.0, 'until': 5000.0, 'count': 1, 'reason': 'login_fail', 'source': 'auto'},
                     {'key': IP_B, 'start': 200.0, 'until': None, 'count': 3, 'reason': 'scan', 'source': 'auto'},
                     {'key': NET_C, 'is_net': True, 'start': 300.0, 'until': 9000.0, 'count': 1, 'reason': 'net',
                      'source': 'auto'}]
        self.calls = []
        self.fail = None
        self.gone = False

    def snapshot(self):
        return {'status': {'running': True}, 'bans': [dict(b) for b in self.bans]}

    def unban(self, target, source='manual', who=''):
        if self.fail:
            raise self.fail
        self.calls.append((target, source, who))
        if self.gone:
            return False
        before = len(self.bans)
        self.bans = [b for b in self.bans if b['key'] != target]
        return len(self.bans) < before


class SecFacade(StubFacade):
    """ the stub for the read sections, bans and unban through the real SysFacade """
    def __init__(self, sec):
        super().__init__()
        self.real = SysFacade(popt_core=SimpleNamespace(get_security=lambda: sec))

    def ban_rows(self):
        return self.real.ban_rows()

    def security_unban(self, key, by_call):
        return self.real.security_unban(key, by_call)


class TestUnban(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.secsys = FakeSecurity()
        self.facade = SecFacade(self.secsys)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def row(self, key):
        """ the row of the security section as the page gets it (id, fp, masked target) """
        items = self.facade.real.section('security')['items']
        found = [r for r in items if r['id'] == self.facade.real._ban_ref(
            next(b for b in self.secsys.bans if b['key'] == key))[0]]
        self.assertEqual(len(found), 1)
        return found[0]

    def unban(self, key, fp=None, who=None):
        cookie, csrf = who or self.login()
        r = self.row(key)
        return self.post(PATH, {'target': r['id'], 'fp': r['fp'] if fp is None else fp}, cookie, csrf)

    def test_admin_lifts_one_ban_through_the_security_system(self):
        status, data = self.unban(IP_B)
        self.assertEqual((status, data), (200, {'unbanned': True, 'ok': True}))
        self.assertEqual(self.secsys.calls, [(IP_B, 'web', 'WEB MD1SYS')])
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result']), (NAME_UNBAN, 'ok'))
        self.assertNotIn(IP_B, json.dumps(line))                        # the audit of the web masks too
        self.assertEqual([b['key'] for b in self.secsys.bans], [IP_A, NET_C])

    def test_page_sees_no_address_and_refs_are_opaque(self):
        items = self.facade.real.section('security')['items']
        text = json.dumps(items)
        for raw in (IP_A, IP_B, NET_C):
            self.assertNotIn(raw, text)
        ids = [r['id'] for r in items]
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(len(r['id']) == 16 and len(r['fp']) == 16 for r in items))
        self.assertIn("b.id ? [unbanButton(b, name), 'act'] : [el('span', 'nur am Gerät'", TestUnbanPage().read('sys.js'))
        other = SysFacade(popt_core=SimpleNamespace(get_security=lambda: self.secsys))    # another process key
        self.assertNotEqual(ids, [r['id'] for r in other.section('security')['items']])

    def test_only_admin_and_sudo(self):
        for call in ('MD2VWR', 'MD6OPR'):
            self.assertEqual(self.unban(IP_A, who=self.login(call)), (403, {'error': 403, 'key': 'role'}))
        who = self.login()
        self.clock.now = time.monotonic() + SUDO_WINDOW + 1    # login stamps auth_at by the real clock
        self.assertEqual(self.unban(IP_A, who=who), (403, {'error': 403, 'key': 'sudo'}))
        self.assertEqual(self.secsys.calls, [])

    def test_me_and_switch(self):
        cookie, _csrf = self.login()
        c = self.conn()
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
        self.assertIn(NAME_UNBAN, json.loads(c.getresponse().read())['actions'])
        self.listener.cfg['sys_actions'] = False
        self.assertEqual(self.unban(IP_A)[0], 404)
        self.assertEqual(self.secsys.calls, [])

    def test_targets_checked(self):
        who = self.login()
        good = self.row(IP_A)['id']
        for bad in (None, '', good.upper(), good[:-1], good + '0', [good], {'id': good}, 5, IP_A, 'g' * 16):
            self.assertEqual(self.post(PATH, {'target': bad, 'fp': 'x'}, *who), (400, {'error': 400, 'key': 'target'}),
                             repr(bad)[:30])
        self.assertEqual(self.secsys.calls, [])

    def test_changed_or_gone_is_409_and_nothing_lifted(self):
        who = self.login()
        r = self.row(IP_A)
        self.secsys.bans[0]['until'] = 7000.0                               # extended meanwhile
        self.assertEqual(self.post(PATH, {'target': r['id'], 'fp': r['fp']}, *who),
                         (409, {'error': 409, 'key': 'changed'}))
        self.secsys.bans[0]['until'] = 5000.0
        self.secsys.bans[0]['count'] = 2                                    # hit again meanwhile
        self.assertEqual(self.post(PATH, {'target': r['id'], 'fp': r['fp']}, *who)[0], 409)
        self.secsys.bans[0]['count'] = 1
        self.secsys.bans[0]['start'] = 150.0                                # lifted and banned anew: another id
        self.assertEqual(self.post(PATH, {'target': r['id'], 'fp': r['fp']}, *who)[0], 409)
        self.clock.now += ACT_WINDOW
        self.assertEqual(self.post(PATH, {'target': '0' * 16, 'fp': r['fp']}, *who)[0], 409)   # unknown id
        self.assertEqual(self.unban(IP_B, fp='0' * 16, who=who)[0], 409)                         # wrong fp
        self.assertEqual(self.secsys.calls, [])

    def test_only_the_rows_the_page_shows(self):
        self.secsys.bans = [{'key': '192.0.2.%d' % i, 'start': float(i), 'until': None, 'count': 1, 'reason': 'x',
                             'source': 'auto'}
                         for i in range(1, EVENTS_MAX + 2)]
        last = self.secsys.bans[-1]
        bid, fp = self.facade.real._ban_ref(last)
        self.assertEqual(self.act(NAME_UNBAN, bid, fp)[0], 409)             # beyond the page: fail closed
        self.assertEqual(self.secsys.calls, [])

    def test_ended_between_check_and_run_and_errors(self):
        r = self.row(IP_A)
        self.secsys.gone = True                                          # ran out between check and run
        self.assertEqual(self.act(NAME_UNBAN, r['id'], r['fp']), (200, {'unbanned': False, 'ok': True}))
        self.secsys.gone = False
        self.clock.now += ACT_WINDOW
        self.secsys.fail = OSError('sec')
        self.assertEqual(self.act(NAME_UNBAN, r['id'], r['fp']), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')

    def test_manual_bans_only_at_the_device(self):
        """ SECURITY>WEB-39 MUSS 1: only source 'auto'; manual, missing or other -> no id/fp, 409 even with refs
        computed the way the facade would """
        def refs(ban):
            saved = ban.get('source')
            ban['source'] = 'auto'
            out = self.facade.real._ban_ref(ban)
            ban['source'] = saved
            return out
        who = self.login()
        for i, source in enumerate(('manual', None, 'web', 'AUTO')):
            ban = self.secsys.bans[1]
            ban['source'] = source
            if source is None:
                del ban['source']
            row = [r for r in self.facade.real.section('security')['items'] if r['count'] == 3][0]
            self.assertEqual((row['id'], row['fp']), (None, None), source)    # the row stays, without a button
            bid, fp = refs(ban)
            self.clock.now += ACT_WINDOW
            self.assertEqual(self.post(PATH, {'target': bid, 'fp': fp}, *who)[0], 409, source)
        self.assertEqual(self.secsys.calls, [])
        self.secsys.bans[1]['source'] = 'auto'                          # counter check: the same ban, auto
        self.assertEqual(self.unban(IP_B, who=who), (200, {'unbanned': True, 'ok': True}))

    def test_no_security_system_is_409(self):
        self.facade.real = SysFacade()                                    # no core: ban_rows None
        self.assertIsNone(self.facade.real.ban_rows())
        self.assertEqual(self.act(NAME_UNBAN, '0' * 16, '0' * 16)[0], 409)
        with self.assertRaises(LookupError):
            SysFacade().security_unban(IP_A, 'MD1SYS')


class TestUnbanPage(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')

    def read(self, name):
        with open(os.path.join(self.ROOT, name), encoding='utf-8') as f:
            return f.read()

    def test_unban_asks_and_sudo_is_shared(self):
        js, html = self.read('sys.js'), self.read('index.html')
        self.assertIn("act('sec_unban', b.id, b.fp,", js)
        self.assertIn("actions.indexOf('sec_unban') >= 0", js)             # only when /api/me offers it
        self.assertIn("window.confirm('Sperre für ' + name", js)
        self.assertIn('class="act" id="th-unban" hidden', html)
        self.assertEqual(html.count('id="sudo"'), 1)
        self.assertLess(html.index('id="sudo"'), html.index('id="shell"'))    # one form for every view
        self.assertIn('sudoOff();                     // the form sits outside the shell', js)
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')


if __name__ == '__main__':
    unittest.main()
