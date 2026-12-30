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
from web.sys_facade import LIST_MAX, LOG_LINES, SECTIONS, SysFacade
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
        # TESTWACHE (R59): _fail logs once per 60 s and key ('web_auth', 'block check', RuntimeError) - the same key as
        # a test of test_web_auth before it: a throttle of its own for this test
        from cfg.log_helpers import Throttle
        with mock.patch('cfg.log_helpers._THROTTLE', Throttle()), self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(acc.lookup('MD1SYS').can_login)


class StubFacade:
    allowed = staticmethod(SysFacade.allowed)
    sections_for = SysFacade.sections_for

    def __init__(self):
        self.data = {name: {'items': [], 'name': name} for name in SECTIONS}
        self.bbs_roles = {'overview': 'viewer', 'partners': 'viewer', 'queue': 'viewer', 'hold': 'operator',
                          'mail': 'viewer', 'bulletin': 'viewer'}
        self.bbs_calls = []

    def section(self, name, role=''):
        self.role = role
        return self.data.get(name)

    def bbs_role(self, part):
        return self.bbs_roles.get(part, '')

    def bbs(self, part, args=None):
        self.bbs_calls.append((part, args))
        return None if part == 'partners' else {'items': [], 'part': part}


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
        self.assertIn('rights', SECTIONS)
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
        self.facade.data['rules'] = None
        _status, _data, cookie = self.login()
        self.assertEqual(self.request('GET', '/api/rules', cookie=cookie)[1], {'available': False})
        self.assertEqual(self.request('GET', '/api/bbs', cookie=cookie)[0], 404)       # old section: gone

    def test_rights_only_for_admin(self):
        """ RECHTE>WEB-1 L-W1: the section 'rights' only for admin - viewer and operator get 403 'role' (the page
        keeps the session), /api/me leaves it out; the facade is never asked. """
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        for call, role in (('MD2VWR', 'viewer'), ('MD6OPR', 'operator')):
            _status, _data, cookie = self.login(call)
            self.facade.role = None
            self.assertEqual(self.request('GET', '/api/rights', cookie=cookie)[:2],
                             (403, {'error': 403, 'key': 'role'}), call)
            self.assertIsNone(self.facade.role)
            me = self.request('GET', '/api/me', cookie=cookie)[1]
            self.assertEqual((me['role'], 'rights' in me['sections']), (role, False))
            self.assertEqual(self.request('GET', '/api/overview', cookie=cookie)[0], 200)      # session stays
        _status, _data, cookie = self.login()
        self.assertEqual(self.request('GET', '/api/rights', cookie=cookie)[1]['name'], 'rights')

    def test_bbs_area_roles_and_arguments(self):
        """ R43 BBS sysop stage A: GET /api/bbs/<part> - role from the ROLES table of DEV-BBS (unknown part 400,
        higher role 403 'role'), arguments checked here (only the names of the part, each once, calls A-Z0-9-/,
        positive numbers, typ P|B, subject printable <= 40) - a bad one is 400 and nothing is read. """
        _status, _data, cookie = self.login('MD2VWR')
        get = lambda path: self.request('GET', path, cookie=cookie)[:2]     # noqa: E731
        self.assertEqual(get('/api/bbs/overview'), (200, {'items': [], 'part': 'overview', 'available': True}))
        self.assertEqual(get('/api/bbs/partners'), (200, {'available': False}))
        self.assertEqual(get('/api/bbs/hold'), (403, {'error': 403, 'key': 'role'}))      # viewer < operator
        self.facade.bbs_roles.pop('queue')
        self.assertEqual(get('/api/bbs/queue'), (400, {'error': 400, 'key': 'part'}))
        self.facade.bbs_roles['queue'] = 'viewer'
        self.assertEqual(get('/api/bbs/nope')[0], 404)
        self.facade.bbs_calls.clear()
        good = (('/api/bbs/queue?partner=md7nod', ('queue', {'partner': 'MD7NOD'})),
                ('/api/bbs/mail?typ=B&before=12&subject=Contest&to_call=all',
                 ('mail', {'typ': 'B', 'before': 12, 'subject': 'Contest', 'to_call': 'ALL'})),
                ('/api/bbs/mail?typ=P', ('mail', {'typ': 'P'})),
                ('/api/bbs/bulletin?mid=7', ('bulletin', {'mid': 7})))
        for path, call in good:
            self.assertEqual(get(path)[0], 200, path)
        self.assertEqual(self.facade.bbs_calls, [c for _p, c in good])
        self.facade.bbs_calls.clear()
        for path in ('/api/bbs/mail', '/api/bbs/mail?typ=X', '/api/bbs/mail?typ=P&typ=B', '/api/bbs/mail?typ=B&before=0',
                     '/api/bbs/mail?typ=B&before=-1', '/api/bbs/mail?typ=B&before=1e3', '/api/bbs/mail?typ=B&x=1',
                     '/api/bbs/mail?typ=B&subject=' + 'a' * 41, '/api/bbs/mail?typ=B&subject=%1b%5b2J',
                     '/api/bbs/mail?typ=B&to_call=MD1%3CB', '/api/bbs/queue?partner=MD7NOD%40X',
                     '/api/bbs/queue?partner=' + 'A' * 13, '/api/bbs/bulletin', '/api/bbs/bulletin?mid=abc',
                     '/api/bbs/overview?x=1', '/api/bbs/mail?typ=B&subject=' + 'x' * 300):
            self.assertEqual(get(path), (400, {'error': 400, 'key': 'args'}), path)
        self.assertEqual(self.facade.bbs_calls, [])                                   # nothing was read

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

    def test_bbs_area_from_the_read_facade(self):
        """ R43 BBS sysop stage A: the parts come only from the read facade of DEV-BBS (bbs_web_sysop), with the
        checked arguments; the overview tile counts its queue and errors. A throwing reader: None, logged. """
        calls = []

        class Reader:
            def overview(self):
                return {'queue': 7, 'errors': 1}

            def partners(self):
                return {'items': [{'call': 'MD7NOD'}], 'more': 0}

            def queue(self, partner):
                calls.append(('queue', partner))
                return {'items': [], 'total': 0}

            def hold(self):
                raise RuntimeError('192.0.2.9')

            def mail(self, typ, before, subject, to_call):
                calls.append(('mail', typ, before, subject, to_call))
                return {'items': [], 'next': None}

            def bulletin(self, mid):
                calls.append(('bulletin', mid))
                return None
        self.f._bbs_read = Reader()
        o = self.f.section('overview')
        self.assertEqual((o['forward_waiting'], o['forward_errors']), (7, 1))
        self.assertEqual(self.f.bbs('partners')['items'][0]['call'], 'MD7NOD')
        self.f.bbs('queue', {'partner': 'MD7NOD'})
        self.f.bbs('mail', {'typ': 'P', 'before': 9})
        self.assertIsNone(self.f.bbs('bulletin', {'mid': 3}))
        self.assertEqual(calls, [('queue', 'MD7NOD'), ('mail', 'P', 9, '', ''), ('bulletin', 3)])
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertIsNone(self.f.bbs('hold'))
        self.assertNotIn('192.0.2.9', '\n'.join(logs.output))
        self.assertIsNone(self.f.bbs('nope'))
        self.assertNotIn('bbs', SECTIONS)                       # the old section is gone (WEB>BBS-13)

    def test_bbs_area_without_facade_not_available(self):
        """ The BBS module missing or no running BBS: every part None (fail closed), the overview tile '–'. """
        self.core.get_bbs = lambda: None
        self.assertIsNone(self.f.bbs('overview'))
        self.assertIsNone(self.f.section('overview')['forward_waiting'])

    def test_rights_overview_only_known_fields(self):
        """ RECHTE>WEB-1 L-W1: rights_overview of DEV-Rechte, only the known fields pass (a hash the source would
        add never reaches the page), types forced, texts cleaned, at most LIST_MAX calls. """
        from web import sys_facade
        raw = {'default_level': 'user', 'remote_locked': True, 'remote_access_allowed': 1,
               'login_required_for_extended': False, 'block_list': ['MD9BAD', 'MD\x1b[2J'],
               'levels': [{'name': 'user', 'no_login': 4, 'with_login': 7, 'all': False, 'protected': True,
                           'secret': 'x'}],
               'calls': [{'call': 'MD1SYS', 'rights': 'custom', 'custom_no_login': 2, 'custom_with_login': 3,
                          'custom_all': False, 'blocked': False, 'prp_pw': True, 'tn_mode': 'password',
                          'tn_pw': True, 'gui_role': 'admin', 'gui_pw': True, 'gui_pw_hash': 'pbkdf2$secret',
                          'ip': '192.0.2.4'}, 'broken'] + [{'call': 'MD%dX' % i} for i in range(LIST_MAX + 5)]}
        self.f._rights_source = lambda: raw
        got = self.f.section('rights')
        self.assertEqual(got['default_level'], 'user')
        self.assertEqual((got['remote_locked'], got['remote_access_allowed']), (True, False))     # 1 is not True
        self.assertEqual(got['block_list'], ['MD9BAD', 'MD?[2J'])
        self.assertEqual(got['levels'], [{'name': 'user', 'no_login': 4, 'with_login': 7, 'all': False,
                                          'protected': True}])
        first = got['calls'][0]
        self.assertEqual(set(first), {'call'} | set(sys_facade.RIGHTS_CALL_FIELDS))
        self.assertEqual((first['rights'], first['custom_with_login'], first['tn_mode'], first['gui_pw']),
                         ('custom', 3, 'password', True))
        self.assertNotIn('secret', json.dumps(got))
        self.assertNotIn('192.0.2.4', json.dumps(got))
        self.assertEqual((len(got['calls']), got['more']), (LIST_MAX, 6))
        self.f._rights_source = lambda: ['no dict']
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(self.f.section('rights'))
        self.assertFalse(SysFacade.allowed('rights', 'operator'))
        self.assertFalse(SysFacade.allowed('rights', ''))
        self.assertTrue(SysFacade.allowed('rights', 'admin'))
        self.assertTrue(SysFacade.allowed('log', 'viewer'))

    def test_mh_only_by_get_mh(self):
        """ CORE>WEB-3: on PoPTCore the old MH name is a property (not callable); the facade asks get_mh() only.
        A core without get_mh: section 'not available', never a crash. """
        self.assertIsNotNone(self.f.section('mh'))                      # FakeCore has get_mh()
        self.f.core = SimpleNamespace(get_all_ports=self.core.get_all_ports, get_all_connections=lambda: {})
        self.assertIsNone(self.f.section('mh'))                         # (logged throttled - no assert here)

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
            for name in ('ports', 'conns', 'mh', 'security', 'log'):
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

    def test_private_subject_and_rights_nav(self):
        """ R43: a hidden PN subject (subject_hidden, SECURITY>BBS-29) shows '(privat)'; the rights entry is hidden
        unless the role is admin (the server says 403 'role' anyway); a 403 'role' never ends the session. """
        js = self.read('sys.js')
        self.assertIn("r.subject_hidden ? ['(privat)'", js)
        self.assertIn("$('nav-rights').hidden = role !== 'admin'", js)
        self.assertIn("r.data.key === 'role'", js)
        self.assertRegex(self.read('index.html'), r'id="nav-rights" hidden')

    def test_read_only_page(self):
        js = self.read('sys.js')
        posts = set(re.findall(r"api\('POST', '([^']+)'", js))
        # stage B (R43): /api/sudo and /api/act/<name>; the page sends only B2 bbs_hold_release and B3 bbs_mail_trash, B4 (R46) sec_unban
        # PRIO 100 W1: POST /api/ui/query is a read through the facade (web/sys_bridge.py: no reveal, no command way)
        # PRIO 100 W2: POST /api/ui/form saves a settings form; the password once more goes to pendingWay
        # ('/api/sudo' of the actions or '/api/ui/step_up' of the facade)
        # PRIO 100 W2-2: POST /api/ui/call sends a command of the catalog, on a click after the question (cmdSend)
        # PRIO 100 W2-3: POST /api/ui/row a row action, on a click after the question (rowSend); the bridge reads
        # the row again (fingerprint)
        self.assertEqual(posts, {'/api/login', '/api/logout', '/api/act/', '/api/ui/query', '/api/ui/form',
                                 '/api/ui/call', '/api/ui/row'})
        self.assertIn("api('POST', pendingWay,", js)
        self.assertEqual(set(re.findall(r"pendingWay = '([^']+)'", js)), {'/api/sudo', '/api/ui/step_up'})
        self.assertEqual(set(re.findall(r"\bact\('([a-z_]+)'", js)), {'bbs_hold_release', 'bbs_mail_trash', 'sec_unban', 'web_account_down', 'login_unlock'})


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
        """ KOORDINATION>WEB-17: behind_proxy is greyed out (no proxy before W3-3); an old value no longer keeps the
        System-Web from starting - ignored (the listener never sees it, proxy headers stay refused) and cleared once
        in the config, with a WARNING line. PRIO 100 W3-1: TLS is free - kept, never cleared. W3-2 (review):
        allowed_hosts with web.sys.net off is not taken by the listener but stays in the config (no note) """
        with self.assertLogs('PoPT', level='WARNING') as logs:
            svc, problem = self.start(behind_proxy=True)
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertTrue(listener.refuse_proxy_headers)
        self.assertFalse(listener.cfg.get('behind_proxy'))
        self.assertTrue(any('ignored and cleared' in ln and 'behind_proxy' in ln for ln in logs.output))
        self.assertEqual(self.notes, [('web_note_stage_a_cleared', ('behind_proxy',))])
        self.assertEqual(self.cleared, [('sys', {'behind_proxy': False})])
        svc.apply()                                             # same config: no second note, no restart
        self.assertIs(svc.listeners.get('sys'), listener)
        svc.stop()

    def test_allowed_hosts_ignored_while_net_off_but_kept(self):
        svc, problem = self.start(allowed_hosts=['sys.example.org'])
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertEqual(listener.cfg.get('allowed_hosts'), [])
        self.assertEqual(self.cleared, [])
        self.assertNotIn('allowed_hosts', repr(self.notes))     # (a note of an earlier test may still arrive)
        svc.apply()                                             # same config: no restart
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
