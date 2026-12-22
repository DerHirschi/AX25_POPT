""" SYS-Web stage A (read only): sysop login from gui_role + gui_pw_hash, read facade, service rule loopback only.
Calls MD<n>xxx, addresses RFC 5737, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs

from web import register
from web.api_sys import SysApi
from web.auth import STATE_FULL, hash_web_password
from web.server import WebListener
from web.service import WebService
from web.sys_auth import SysAccounts
from web.sys_facade import LOG_LINES, SECTIONS, SysFacade
from tests.test_web_server import FakeSec, LOCAL, WebEnv, make_hook

PW = 'Sysop-Test-Pw-1'
WEB_PW = 'Bbs-Test-Pw-12'


class SysRecheckBoom(Exception):
    pass


class Entry(SimpleNamespace):
    pass


class FakeDB:
    def __init__(self, **entries):
        self.db = entries
        self.fail = None

    def get_entry(self, call, add_new=False):
        if self.fail:
            raise self.fail
        return self.db.get(call)


def user_db():
    return FakeDB(
        MD1SYS=Entry(gui_role='admin', gui_pw_hash=hash_web_password(PW), blocked=False),
        MD2VWR=Entry(gui_role='viewer', gui_pw_hash=hash_web_password(PW), blocked=False),
        MD3USR=Entry(web_state=STATE_FULL, web_pw_hash=hash_web_password(WEB_PW), gui_role='', blocked=False),
        MD4NOP=Entry(gui_role='admin', gui_pw_hash=None, blocked=False),
        MD5BAD=Entry(gui_role='admin', gui_pw_hash=hash_web_password(PW), blocked=True),
        MD6ODD=Entry(gui_role='sysop', gui_pw_hash=hash_web_password(PW), blocked=False),
    )


class TestSysAccounts(unittest.TestCase):
    def setUp(self):
        self.db = user_db()
        self.acc = SysAccounts(self.db, {'block_list': []})

    def test_sysop_with_role_and_own_password(self):
        a = self.acc.lookup('md1sys-3')
        self.assertEqual((a.call, a.role, a.can_login), ('MD1SYS', 'admin', True))
        self.assertEqual(a.pw_hash, self.db.db['MD1SYS'].gui_pw_hash)
        self.assertTrue(self.acc.lookup('MD2VWR').can_login)

    def test_bbs_account_is_never_sysop(self):
        a = self.acc.lookup('MD3USR')
        self.assertFalse(a.can_login)
        self.assertEqual(a.pw_hash, '')                     # web_pw_hash is never used here

    def test_no_password_unknown_role_unknown_call(self):
        self.assertFalse(self.acc.lookup('MD4NOP').can_login)
        self.assertFalse(self.acc.lookup('MD6ODD').can_login)
        self.assertIsNone(self.acc.lookup('MD9XXX'))
        self.assertIsNone(self.acc.lookup(''))

    def test_blocked_entry_and_block_list(self):
        self.assertFalse(self.acc.lookup('MD5BAD').can_login)
        acc = SysAccounts(self.db, {'block_list': ['MD1SYS']})
        self.assertFalse(acc.lookup('MD1SYS').can_login)

    def test_db_read_throws_no_access(self):
        """ B-0318: throwing stub -> no account, one ERROR line without the call. """
        self.db.fail = RuntimeError('MD1SYS boom')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertIsNone(self.acc.lookup('MD1SYS'))
        self.assertNotIn('MD1SYS', '\n'.join(logs.output))

    def test_block_check_throws_blocked(self):
        def rights():
            raise RuntimeError('cfg')
        acc = SysAccounts(self.db, rights)
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(acc.lookup('MD1SYS').can_login)


class StubFacade:
    def __init__(self):
        self.data = {name: {'items': [], 'name': name} for name in SECTIONS}

    def section(self, name, role=''):
        self.role = role
        return self.data.get(name)


class TestSysApi(WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.facade = StubFacade()
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)

    def request(self, method, path, body=None, cookie='', csrf=''):
        c = self.conn()
        headers = {'Host': self.host()}
        if cookie:
            headers['Cookie'] = cookie
        if method != 'GET':
            headers.update({'X-CSRF': csrf, 'Content-Type': 'application/json'})
        c.request(method, path, body=json.dumps(body or {}) if method != 'GET' else None, headers=headers)
        r = c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else {}), r.getheader('Set-Cookie')

    def login(self, call='MD1SYS', pw=PW):
        cookie, csrf = self.session(self.conn())
        status, data, set_cookie = self.request('POST', '/api/login', {'call': call, 'password': pw}, cookie, csrf)
        if status == 200:
            cookie = set_cookie.split(';')[0]
        return status, data, cookie

    def test_login_me_and_sections(self):
        status, data, cookie = self.login()
        self.assertEqual(status, 200)
        self.assertEqual((data['user'], data['role']), ('MD1SYS', 'admin'))
        status, me, _ = self.request('GET', '/api/me', cookie=cookie)
        self.assertEqual((status, me['role'], me['sections']), (200, 'admin', list(SECTIONS)))
        for name in SECTIONS:
            status, got, _ = self.request('GET', '/api/' + name, cookie=cookie)
            self.assertEqual((status, got['available'], got['name']), (200, True, name))
            self.assertEqual(self.facade.role, 'admin')             # the role of the session reaches the facade
        self.assertTrue(any(c[1][1] == 'login' and c[2]['call'] == 'MD1SYS' for c in self.sec.names('audit')))

    def test_wrong_password_bbs_account_blocked(self):
        self.assertEqual(self.login(pw='Wrong-Test-Pw-1')[0], 401)
        self.assertEqual(self.login('MD3USR', WEB_PW)[0], 401)          # BBS account: never sysop
        self.assertEqual(self.login('MD3USR', PW)[0], 401)
        self.assertEqual(self.login('MD5BAD')[0], 401)
        self.assertGreaterEqual(len(self.sec.reports('login_fail')), 4)

    def test_sections_need_login(self):
        cookie, _ = self.session(self.conn())
        for name in ('me',) + SECTIONS:
            self.assertEqual(self.request('GET', '/api/' + name, cookie=cookie)[0], 401)

    def test_section_not_available(self):
        self.facade.data['bbs'] = None
        _status, _data, cookie = self.login()
        self.assertEqual(self.request('GET', '/api/bbs', cookie=cookie)[1], {'available': False})

    def test_nothing_writes(self):
        _status, _data, cookie = self.login()
        for name in SECTIONS:
            self.assertIn(self.request('POST', '/api/' + name, {}, cookie, '')[0], (403, 404, 405))

    def test_role_taken_away_ends_session(self):
        _status, _data, cookie = self.login()
        self.db.db['MD1SYS'].gui_role = ''
        self.listener.recheck_user('MD1SYS')
        self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)

    def test_role_changed_or_password_changed_ends_session(self):
        _status, _data, cookie = self.login()
        self.db.db['MD1SYS'].gui_role = 'viewer'
        self.listener.recheck_user('MD1SYS')
        self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)
        self.db.db['MD1SYS'].gui_role = 'admin'
        _status, _data, cookie = self.login()
        self.db.db['MD1SYS'].gui_pw_hash = hash_web_password('Other-Test-Pw-1')
        self.listener.recheck_user('MD1SYS')
        self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)

    def test_every_change_reaches_the_session_at_once(self):
        """ SECURITY N7 (before stage B): role taken, role lowered, password changed, station blocked - the next
        request of the sysop session is 401, without recheck_user (no hook in the UserDB needed). The BBS-Web
        keeps SESSION_RECHECK. """
        from web.server import SESSION_RECHECK
        self.assertEqual(self.listener.recheck_every, 0.0)
        self.assertEqual(SESSION_RECHECK, 60.0)
        for change in (lambda e: setattr(e, 'gui_role', ''), lambda e: setattr(e, 'gui_role', 'viewer'),
                       lambda e: setattr(e, 'gui_pw_hash', hash_web_password('Other-Test-Pw-1')),
                       lambda e: setattr(e, 'blocked', True)):
            entry = self.db.db['MD1SYS']
            saved = (entry.gui_role, entry.gui_pw_hash, entry.blocked)
            _status, _data, cookie = self.login()
            self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 200)
            change(entry)
            self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)
            entry.gui_role, entry.gui_pw_hash, entry.blocked = saved

    def test_recheck_throws_session_ends(self):
        """ B-0318: the account check throws -> the session ends (server fail closed, logged). """
        _status, _data, cookie = self.login()

        def boom(call):
            raise SysRecheckBoom('MD1SYS')
        self.api.accounts.lookup = boom
        self.listener.recheck_user('MD1SYS')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)
        self.assertNotIn('MD1SYS', '\n'.join(logs.output))

    def test_db_throws_on_recheck_session_ends(self):
        _status, _data, cookie = self.login()
        self.db.fail = RuntimeError('db')
        self.listener.recheck_user('MD1SYS')
        self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 401)


# ---------------------------------------------------------------------- facade
class Port(SimpleNamespace):
    pass


class FakeMH:
    def __init__(self, now):
        old = now - timedelta(hours=3)
        self.db = {1: {'MD2ABC': SimpleNamespace(own_call='MD2ABC', last_seen=now, pac_n=12, route=['MD7NOD'],
                                                 locator='JO40HD'),
                       'MD4OLD': SimpleNamespace(own_call='MD4OLD', last_seen=old, pac_n=2, route=[], locator='')}}

    def get_port_byte_counters(self):
        return {1: (1000, 2000, 10, 20)}

    def get_bandwidth(self, port_id, baud=1200):
        return [5.0, 0.0, 12.5]

    def get_mh_db_by_port(self, port_id):
        return self.db.get(port_id, {})


class FakeSecurity:
    def __init__(self, now):
        self.now = now

    def snapshot(self):
        return {'status': {'enabled': True, 'running': True, 'bans': 1, 'notices_open': 2},
                'bans': [{'key': '192.0.2.44', 'is_net': False, 'start': self.now - 60, 'until': self.now + 600,
                          'count': 2, 'reason': 'login_fail x5'}],
                'events': [{'t': self.now - 5, 'service': 'telnet', 'kind': 'login_fail', 'ip': '198.51.100.7'}],
                'hours': [{'t': self.now - 100, 'events': {'login_fail:telnet': 3, 'probe:axip': 1}}],
                'login_waits': [1, 2]}


class FakeCore:
    def __init__(self, now):
        self.now_dt = datetime.fromtimestamp(now)
        self.mh = FakeMH(self.now_dt)
        self.sec = FakeSecurity(now)
        self.ports = {1: Port(portname='KISS-1', port_typ='KISS', device_is_running=True,
                              connections={1: object(), 2: None}),
                      2: Port(portname='AXIP', port_typ='AXIP', device_is_running=False, connections={})}
        self.conns = {3: SimpleNamespace(port_id=1, my_call_str='MD1NOD', to_call_str='MD2ABC-1', is_link=False,
                                         time_start=self.now_dt - timedelta(minutes=5), rx_byte_count=10,
                                         tx_byte_count=20)}
        self.port_manager = SimpleNamespace(ax25_ports=self.ports)

    def get_all_ports(self):
        return self.ports

    def get_all_connections(self):
        return self.conns

    def get_mh(self):
        return self.mh

    def get_security(self):
        return self.sec

    def get_stat_timer(self):
        return self.now_dt - timedelta(hours=2)

    def get_bbs(self):
        return SimpleNamespace()


class Accounts:
    def list_accounts(self):
        return [{'call': 'MD3USR', 'state': 'full', 'pw_set': '20.12.2026', 'blocked': False},
                {'call': 'MD8NEW', 'state': 'limited', 'pw_set': '', 'blocked': False}]


class TestSysFacade(unittest.TestCase):
    def setUp(self):
        self.now = 1797800000.0
        self.core = FakeCore(self.now)
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, 'popt.log')
        with open(self.log, 'w', encoding='utf-8') as f:
            f.write('2026-12-22 01:00:00.000 INFO     [MainThread] PoPT x:1: start\n')
            f.write('2026-12-22 01:00:01.000 WARNING  [MainThread] PoPT x:2: from 203.0.113.9 and 2001:db8::1\n')
        self.f = SysFacade(self.core, Accounts(), log_path=lambda: self.log,
                           port_cfg=lambda pid: {'parm_baud': 9600}, clock=lambda: self.now)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ports(self):
        p = self.f.section('ports')['items']
        self.assertEqual([r['name'] for r in p], ['KISS-1', 'AXIP'])
        self.assertEqual((p[0]['running'], p[0]['conns'], p[0]['rx'], p[0]['tx'], p[0]['baud']), (True, 1, 1000, 2000, 9600))
        self.assertEqual(p[0]['load'], [12.5, 0.0, 5.0])        # oldest first
        self.assertFalse(p[1]['running'])

    def test_conns_mh_accounts(self):
        c = self.f.section('conns')['items'][0]
        self.assertEqual((c['ch'], c['peer'], c['kind'], c['age']), (3, 'MD2ABC-1', 'user', 300))
        mh = self.f.section('mh')
        self.assertEqual([r['call'] for r in mh['items']], ['MD2ABC', 'MD4OLD'])
        self.assertEqual(mh['items'][0]['via'], 'MD7NOD')
        self.assertEqual(len(self.f.section('accounts')['items']), 2)

    def test_security_masks_addresses(self):
        s = self.f.section('security')
        text = json.dumps(s)
        self.assertNotIn('192.0.2.44', text)
        self.assertNotIn('198.51.100.7', text)
        self.assertTrue(s['items'][0]['target'].startswith('host-'))
        self.assertEqual((s['bans'], s['login_fail_24h'], s['login_waits'], s['notices_open']), (1, 3, 2, 2))

    def test_log_tail_masked_with_levels(self):
        items = self.f.section('log')['items']
        self.assertEqual([i['level'] for i in items], ['INFO', 'WARNING'])
        self.assertNotIn('203.0.113.9', items[1]['text'])
        self.assertNotIn('2001:db8::1', items[1]['text'])
        with open(self.log, 'a', encoding='utf-8') as f:
            for i in range(LOG_LINES + 50):
                f.write(f'2026-12-22 01:00:02.000 INFO     [MainThread] PoPT x:3: line {i}\n')
        items = self.f.section('log')['items']
        self.assertEqual(len(items), LOG_LINES)
        self.assertTrue(items[-1]['text'].endswith(f'line {LOG_LINES + 49}'))

    def test_log_hides_host_names_and_this_computer(self):
        """ SECURITY N4 (before stage B): the log view masks DNS names (mask_host, as IPs) and replaces host name,
        platform/kernel, Python and paths of this computer; file names and calls stay readable. """
        import os
        import platform
        import sys
        from cfg.log_helpers import mask_host
        with open(self.log, 'a', encoding='utf-8') as f:
            f.write('2026-12-22 01:00:03.000 INFO     [MainThread] PoPT logger_config:179: PoPT 2.1, Python %s, %s, '
                    'pid 3, cwd %s\n' % (sys.version.split()[0], platform.platform(), os.getcwd()))
            f.write('2026-12-22 01:00:04.000 WARNING  [MainThread] PoPT tls:9: peer node.example.org:443 refused, '
                    'mail to op@mail.example.net, host %s, see web/server.py and popt.log, MD3ABC-7 ok, e.g. 1.5 s\n'
                    % platform.node())
        sysinfo, warn = [i['text'] for i in self.f.section('log')['items'][-2:]]
        for secret in (platform.platform(), os.getcwd(), sys.version.split()[0]):
            self.assertNotIn(secret, sysinfo)
        self.assertIn('cwd …', sysinfo)
        for secret in ('node.example.org', 'mail.example.net', platform.node()):
            self.assertNotIn(secret, warn)
        self.assertIn(mask_host('node.example.org') + ':443', warn)            # same mask as in the logs
        for kept in ('web/server.py', 'popt.log', 'MD3ABC-7', 'e.g. 1.5 s'):
            self.assertIn(kept, warn)

    def test_bbs_partner_states(self):
        self.core.get_bbs = lambda: SimpleNamespace(get_partner_states=lambda: {
            'MD7NOD': {'state': 'connected', 'queued_pn': 2, 'queued_bl': 1, 'last_ok': self.now - 60,
                       'next_try': None, 'last_err': ''},
            'MD8FAR': {'state': 'error', 'queued_pn': 4, 'queued_bl': 0, 'last_ok': None,
                       'next_try': self.now + 300, 'last_err': 'refused by 192.0.2.9'},
            'MD9ODD': {'state': '<b>x</b>'}})
        rows = self.f.section('bbs')['items']
        self.assertEqual([(r['bbs'], r['state'], r['waiting']) for r in rows],
                         [('MD7NOD', 'connected', 3), ('MD8FAR', 'error', 4), ('MD9ODD', '', 0)])
        self.assertNotIn('192.0.2.9', rows[1]['error'])
        o = self.f.section('overview')
        self.assertEqual((o['forward_waiting'], o['forward_errors']), (7, 1))

    def test_bbs_calls_printable_ascii_only(self):
        """ BBS>WEB-10: call fields with ESC or bidi characters reach the page as '?' """
        self.core.get_bbs = lambda: SimpleNamespace(get_partner_states=lambda: {'MD7\x1b[2J': {'state': 'idle'},
                                                                              'MD8\u202eX': {'state': 'idle'}})
        self.assertEqual(sorted(r['bbs'] for r in self.f.section('bbs')['items']), ['MD7?[2J', 'MD8?X'])

    def test_mh_only_by_get_mh(self):
        """ CORE>WEB-3: on PoPTCore the old MH name is a property (not callable); the facade asks get_mh() only.
        A core without get_mh: section 'not available', never a crash. """
        self.assertIsNotNone(self.f.section('mh'))                      # FakeCore has get_mh()
        self.f.core = SimpleNamespace(get_all_ports=self.core.get_all_ports, get_all_connections=lambda: {})
        self.assertIsNone(self.f.section('mh'))                         # (logged throttled - no assert here)

    def test_bbs_missing_not_available(self):
        self.assertIsNone(self.f.section('bbs'))                    # BBS object without get_partner_states
        self.core.get_bbs = lambda: None                            # no BBS at all
        self.assertIsNone(self.f.section('bbs'))

    def test_overview(self):
        o = self.f.section('overview')
        self.assertEqual((o['ports_running'], o['ports'], o['uptime'], o['mh_1h'], o['accounts_waiting'], o['bans']),
                         (1, 2, 7200, 1, 1, 1))
        self.assertIsNone(o['forward_waiting'])
        self.assertEqual(len(o['events']), 1)

    def test_section_error_is_not_available(self):
        """ B-0318: a throwing source -> None for that section only, one ERROR line, other sections stay. """
        def boom():
            raise RuntimeError('192.0.2.1 MD2ABC')
        self.core.get_all_connections = boom
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertIsNone(self.f.section('conns'))
        self.assertNotIn('MD2ABC', '\n'.join(logs.output))
        self.assertNotIn('192.0.2.1', '\n'.join(logs.output))
        self.assertIsNotNone(self.f.section('ports'))
        self.assertIsNone(self.f.section('nope'))

    def test_no_core_nothing_available(self):
        f = SysFacade(None, Accounts(), log_path=lambda: '')
        with self.assertLogs('PoPT', level='ERROR'):
            for name in ('ports', 'conns', 'mh', 'security', 'log', 'bbs'):
                self.assertIsNone(f.section(name), name)

    def test_network_text_is_cleaned(self):
        self.core.conns[3].to_call_str = 'MD2\x1b[2JABC'
        self.assertNotIn('\x1b', self.f.section('conns')['items'][0]['peer'])


# ---------------------------------------------------------------------- service and page
def factory(area, area_cfg):
    listener = WebListener(area, dict(area_cfg), security=make_hook(area, FakeSec()))
    listener.cfg['port'] = 0
    return listener


class TestSysService(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)

    def test_sys_runs_on_loopback_with_sys_api(self):
        svc = WebService(get_cfg=lambda: {'sys': {'enabled': True, 'host': LOCAL}}, listener_factory=factory,
                         sys_accounts=SysAccounts(user_db(), {'block_list': []}))
        self.addCleanup(svc.stop)
        self.assertEqual(svc.start()['sys'], '')
        self.assertIsInstance(svc.apis['sys'], SysApi)
        self.assertIn(('GET', '/api/overview'), svc.listeners['sys'].app.routes)

    def test_sys_refused_outside_loopback_also_with_tls(self):
        svc = WebService(get_cfg=lambda: {'sys': {'enabled': True, 'host': '0.0.0.0', 'tls_cert': '/x/c.pem',
                                                  'tls_key': '/x/k.pem'}}, listener_factory=factory)
        self.addCleanup(svc.stop)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertIn('loopback host', svc.start()['sys'])
        self.assertNotIn('sys', svc.listeners)


class TestSysRules(unittest.TestCase):
    """ PLAN-AUTOMATION>WEB-1 W1 (stage A): automation rules view only - the list fields and the short text, never
    action texts, targets or beacon keys; an error gives 'not available' (B-0318) """
    SECRET = 'GEHEIMER-BAKENTEXT'

    def api(self, rules, rejected=(), manager=None):
        from automation.rule_api import RuleApi
        cfg = SimpleNamespace(get_automation_rules_cfg=lambda: {'version': 1, 'rules': rules})
        man = manager if manager is not None else SimpleNamespace(engine=None, rejected_rules=list(rejected))
        return RuleApi(get_manager=lambda: man, cfg=cfg, security=SimpleNamespace(audit=lambda *a, **k: None))

    def rule(self, rid='r1', **kw):
        rule = {'id': rid, 'name': 'Morgenbake', 'enabled': True, 'source': 'local',
                'trigger': {'type': 'time', 'at': '08:00'},
                'actions': [{'type': 'sysop_msg', 'on': self.SECRET}, {'type': 'beacon', 'beacon_id': 'MD1ABC-' + self.SECRET}]}
        rule.update(kw)
        return rule

    def test_list_without_texts(self):
        api = self.api([self.rule(), self.rule('r2', name='<b>x</b>', imported=True)],
                       rejected=[('r9', 'unknown trigger 192.0.2.7')])
        data = SysFacade(rule_api=api).section('rules', role='admin')
        self.assertEqual([r['id'] for r in data['items']], ['r1', 'r2'])
        first = data['items'][0]
        self.assertEqual((first['name'], first['enabled'], first['trigger'], first['actions']),
                         ('Morgenbake', True, 'time', ['sysop_msg', 'beacon']))
        self.assertIn('08:00', first['text'])
        self.assertFalse(data['items'][1]['enabled'])                  # imported: off until confirmed at the GUI
        self.assertTrue(data['items'][1]['imported'])
        self.assertNotIn(self.SECRET, json.dumps(data))                # counter-check: the rules hold it
        self.assertEqual(data['rejected'][0]['id'], 'r9')
        self.assertNotIn('192.0.2.7', data['rejected'][0]['reason'])   # addresses masked
        with mock.patch('automation.rule_api.describe', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(SysFacade(rule_api=api).section('rules'))  # fail closed, never half data

    def test_refused_rule_shown_once(self):
        """ PLAN-AUTOMATION>WEB-4: list_rules marks a refused stored rule ('rejected': reason); the facade shows it
        in its row and not again under rejected(); an older rule_api without the field: '' (runs) """
        api = self.api([self.rule(), self.rule('r2')], rejected=[('r2', 'port 9 gone'), ('r9', 'bad file')])
        plain = api.list_rules

        def marked():
            return [dict(r, rejected='port 9 gone at 198.51.100.4' if r['id'] == 'r2' else '') for r in plain()]
        api.list_rules = marked
        data = SysFacade(rule_api=api).section('rules')
        self.assertEqual([r['rejected'] for r in data['items']][0], '')
        self.assertIn('port 9 gone', data['items'][1]['rejected'])
        self.assertNotIn('198.51.100.4', data['items'][1]['rejected'])
        self.assertEqual([r['id'] for r in data['rejected']], ['r9'])       # r2 only in its row
        api.list_rules = plain                                              # older rule_api: reason from rejected()
        data = SysFacade(rule_api=api).section('rules')
        self.assertEqual([r['rejected'] for r in data['items']], ['', 'port 9 gone'])
        self.assertEqual([r['id'] for r in data['rejected']], ['r9'])

    def test_cli_command_only_for_operator_and_admin(self):
        """ PLAN-AUTOMATION>WEB-5 (decision Koordination 22.12.): the RULE FIRE words of a CLI rule only for
        operator and admin; viewer and no role without them; a rule_api without hide_command: no text (fail
        closed) """
        api = self.api([self.rule('c1', trigger={'type': 'cli', 'command': 'FIRE-WORT-MD1'})])
        texts = {}

        def fake_describe(rule, lang='de', hide_command=False):
            return 'CLI' + ('' if hide_command else ' ' + rule['trigger']['command']) + ' -> Bake'
        with mock.patch('automation.rule_api.describe', fake_describe):
            for role in ('admin', 'operator', 'viewer', '', 'ADMIN'):
                texts[role] = SysFacade(rule_api=api).section('rules', role=role)['items'][0]['text']
        self.assertIn('FIRE-WORT-MD1', texts['admin'])
        self.assertIn('FIRE-WORT-MD1', texts['operator'])
        for role in ('viewer', '', 'ADMIN'):
            self.assertEqual(texts[role], 'CLI -> Bake', role)

        def old_describe(rule, lang='de'):
            return 'CLI ' + rule['trigger']['command']
        with mock.patch('automation.rule_api.describe', old_describe):
            row = SysFacade(rule_api=api).section('rules', role='viewer')['items'][0]
        self.assertEqual(row['text'], '')
        self.assertEqual(row['name'], 'Morgenbake')                     # the rest stays

    def test_without_rule_core_not_available(self):
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(SysFacade(popt_core=SimpleNamespace()).section('rules'))

    def test_page_shows_rules_read_only(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')
        with open(os.path.join(root, 'sys.js'), encoding='utf-8') as f:
            js = f.read()
        with open(os.path.join(root, 'index.html'), encoding='utf-8') as f:
            html = f.read()
        self.assertIn("'rules'", js.split('const VIEWS = ')[1].split(';')[0])
        self.assertIn('rules: renderRules', js)
        self.assertIn('data-v="rules"', html)
        self.assertIn('id="rows-rules"', html)
        self.assertNotRegex(js, r"api\('POST', '/api/rules")       # stage A: no switching

    def test_view_change_while_loading(self):
        """ O-4: a view change while a load runs was dropped (busy) - the new view stayed empty up to 5 s. Now
        it is noted and loaded at the end of the running load; a background poll is not. """
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')
        with open(os.path.join(root, 'sys.js'), encoding='utf-8') as f:
            load = f.read().split('function load(poll) {')[1].split('function schedule')[0]
        self.assertIn("if (busy) { if (poll !== true) { again = true; } return; }", load)
        self.assertIn('if (again) { load(); }', load)

    def test_phone_filters_own_line(self):
        """ browser hunt 375x812: the filter buttons (accounts, log) were squeezed beside the title and cut off -
        on a phone the head wraps and they get a line of their own """
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')
        with open(os.path.join(root, 'sys.css'), encoding='utf-8') as f:
            phone = f.read().split('@media (max-width: 699px)')[1]
        self.assertRegex(phone, r'\.vhead \{[^}]*flex-wrap: wrap')
        self.assertRegex(phone, r'\.tabs \{[^}]*flex: 1 1 100%')


class TestSysPage(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')

    def read(self, name):
        with open(os.path.join(self.ROOT, name), encoding='utf-8') as f:
            return f.read()

    def test_no_inline_code_or_style(self):
        html = self.read('index.html')
        self.assertNotRegex(html, r'<script(?![^>]*\bsrc=)')
        self.assertNotIn('style=', html)
        self.assertNotRegex(html, r'\son[a-z]+=')
        for v in SECTIONS:
            self.assertIn(f'data-view="{v}"', html)

    def test_text_only_via_textcontent(self):
        js = self.read('sys.js')
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')
        self.assertNotRegex(js, r'https?://(?!www\.w3\.org/2000/svg)')     # nothing from outside

    def test_read_only_page(self):
        js = self.read('sys.js')
        posts = set(re.findall(r"api\('POST', '([^']+)'", js))
        self.assertEqual(posts, {'/api/login', '/api/logout'})


if __name__ == '__main__':
    unittest.main()


class TestSysNoProxy(unittest.TestCase):
    """ SECURITY>WEB-15 MUSS-1: stage A is for this computer only - a reverse proxy on this computer must not make
    it reachable from outside (behind_proxy, allowed_hosts, proxy headers). Each with the counter test. """

    def setUp(self):
        self.addCleanup(register.set_active, None)

    def start(self, **sys_cfg):
        cfg = dict(enabled=True, host=LOCAL)
        cfg.update(sys_cfg)
        self.cleared = []
        from cfg import cfg_notices
        self.notes = []
        # only the notes of the web: in the full suite notes of other modules (routing, rights) wait in the queue
        # and arrive at set_sink (failed in the suite on ws, 22.12.)
        cfg_notices.set_sink(lambda key, args: self.notes.append((key, args)) if key.startswith('web_') else None)
        self.addCleanup(cfg_notices.set_sink, None)
        svc = WebService(get_cfg=lambda: {'sys': cfg}, listener_factory=factory,
                         sys_accounts=SysAccounts(user_db(), {'block_list': []}),
                         clear_cfg=lambda area, values: (self.cleared.append((area, values)), cfg.update(values)))
        self.addCleanup(svc.stop)
        return svc, svc.start()['sys']

    def test_old_proxy_values_ignored_and_cleared(self):
        """ KOORDINATION>WEB-17: behind_proxy / allowed_hosts / TLS are greyed out in stage A; old values no
        longer keep the System-Web from starting (no way out in the GUI) - they are ignored (the listener never
        sees them, proxy headers stay refused) and cleared once in the config, with a WARNING line """
        for old in ({'behind_proxy': True}, {'allowed_hosts': ['sys.example.org']},
                    {'tls_cert': '/x/c.pem', 'tls_key': '/x/k.pem'}):
            with self.subTest(old=old):
                with self.assertLogs('PoPT', level='WARNING') as logs:
                    svc, problem = self.start(**old)
                self.assertEqual(problem, '')
                listener = svc.listeners['sys']
                self.assertTrue(listener.refuse_proxy_headers)
                for key in old:
                    self.assertFalse(listener.cfg.get(key), key)
                self.assertTrue(any('ignored and cleared' in ln and sorted(old)[0] in ln for ln in logs.output))
                self.assertEqual(self.notes, [('web_note_stage_a_cleared', (', '.join(sorted(old)),))])
                self.assertEqual(len(self.cleared), 1)
                area, values = self.cleared[0]
                self.assertEqual((area, values['behind_proxy'], values['allowed_hosts'], values['tls_cert']),
                                 ('sys', False, [], ''))
                svc.apply()                                             # same config: no second note, no restart
                self.assertIs(svc.listeners.get('sys'), listener)
                svc.stop()

    def test_cleared_note_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            text = get_strTab('web_note_stage_a_cleared', lang)
            self.assertEqual(text.count('{}'), 1, lang)
            self.assertIn('behind_proxy', text.format('behind_proxy'))

    def test_counter_no_old_values_nothing_cleared(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            svc, problem = self.start(behind_proxy=False, allowed_hosts=[], tls_cert='')
        self.assertEqual(problem, '')
        self.assertEqual(self.cleared, [])
        self.assertEqual(self.notes, [])

    def test_counter_plain_loopback_runs(self):
        svc, problem = self.start(behind_proxy=False, allowed_hosts=[])
        self.assertEqual(problem, '')
        self.assertTrue(svc.listeners['sys'].refuse_proxy_headers)

    def test_proxy_headers_refused(self):
        import http.client
        svc, _problem = self.start()
        port = svc.listeners['sys'].address[1]
        for name, value in (('X-Forwarded-For', '192.0.2.7'), ('Forwarded', 'for=192.0.2.7'), ('X-Real-IP', '192.0.2.7'),
                            ('X-Forwarded-Host', 'popt.example'), ('X-Forwarded-Proto', 'https'),
                            ('Via', '1.1 proxy'), ('x-forwarded-proto', 'http'), (None, None)):
            c = http.client.HTTPConnection(LOCAL, port, timeout=3)
            self.addCleanup(c.close)
            headers = {'Host': f'127.0.0.1:{port}'}
            if name:
                headers[name] = value
            c.request('GET', '/api/session', headers=headers)
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 400 if name else 200, name)

    def test_bbs_area_unchanged(self):
        """ only the sys area refuses proxy headers """
        listener = WebListener('bbs', dict(enabled=True, host=LOCAL), security=make_hook('bbs', FakeSec()))
        self.assertFalse(listener.refuse_proxy_headers)
