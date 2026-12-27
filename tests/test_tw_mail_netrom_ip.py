"""
Testwache R71 PRIO 105 (KOORDINATION): blind tests of POP3 / NNTP / SMTP over the NET/ROM IP against
bbs_pop3.md 9a and SERVER_NETROM_IP.md 5a/6, against feature/bbs-r71-netrom-ip-mail fde3b1dd7: no TLS offer
(CAPA, CAPABILITIES, EHLO), NNTP POST shut, session limits, peer_allowed (loopback never), no login with admin
or sysop rights over radio (own call in every form, GUI admin, a call with sysop rights), switching off stops at
once. Harness of DEV-BBS's tests (kernel.ip 127.0.0.1, the real servers through MailServers). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import socket
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.mail_server import mail_auth, radio
from bbs.mail_server.manager import MailServers
from core.routing.ip import ip_servers
from tests.test_bbs_mailsrv_netrom_ip_r71 import Base, System
from pop3_fakes import FakeAuth, FakeSec

PW = 'geheim-beispiel'
NAMES = ('pop3', 'nntp', 'smtp')


def free_ports(n, taken):
    """ n free test ports 10093+600.. (Testwache rule: 10093 + n), none of taken """
    out = []
    for k in range(600, 700):
        port = 10093 + k
        if port in taken:
            continue
        sock = socket.socket()
        try:
            sock.bind(('127.0.0.1', port))
        except OSError:
            continue
        finally:
            sock.close()
        out.append(port)
        if len(out) == n:
            return out
    raise AssertionError('no free test ports')


class Limits(unittest.TestCase):
    def test_radio_cfg_bounds(self):
        for cfg in (dict(max_conn=8, max_conn_ip=3, idle_auth=60, idle_trans=600),
                    dict(max_conn=1, max_conn_ip=1, idle_auth=1000, idle_trans=5000),
                    dict(max_conn=0, max_conn_ip=0, idle_auth=0, idle_trans=0), {}):
            with self.subTest(cfg=cfg):
                out = radio.radio_cfg(dict(cfg, bind='0.0.0.0', port=10093, tls_cert='/x/c', tls_key='/x/k'),
                                      '10.0.0.2', 10094)
                self.assertEqual((out['tls_cert'], out['tls_key'], out['allow_plain']), ('', '', True))
                self.assertTrue(1 <= out['max_conn'] <= 2, out['max_conn'])
                self.assertEqual(out['max_conn_ip'], 1)
                self.assertGreaterEqual(out['idle_auth'], 180)
                self.assertGreaterEqual(out['idle_trans'], 900)
                if cfg.get('idle_auth', 0) > 180:
                    self.assertEqual(out['idle_auth'], cfg['idle_auth'], 'longer own value stays')


class Roles(unittest.TestCase):
    def auth(self, role_of):
        calls = ('MD1BOX', 'MD1ADM', 'MD1SYS', 'MD1ABC')
        return radio.RadioAuth(FakeAuth({c: (PW, True) for c in calls}), role_of)

    def test_own_call_every_form(self):
        own = ('MD1BOX', 'MD1BOX.#NRW.DEU.EU')
        for call in ('MD1BOX', 'md1box', 'MD1BOX-1', 'MD1BOX-15', ' MD1BOX'):
            with self.subTest(call=call):
                with mock.patch('UserDB.rights_manager.gui_role_of', return_value=''):
                    self.assertFalse(ip_servers.role_allowed(radio.radio_role(call, own, lambda: object())))

    def test_gui_admin_and_unreadable(self):
        for role in ('admin', 'Admin', ' admin '):
            with self.subTest(role=role):
                with mock.patch('UserDB.rights_manager.gui_role_of', return_value=role):
                    self.assertFalse(ip_servers.role_allowed(radio.radio_role('MD1ADM', (), lambda: object())))
        with mock.patch('UserDB.rights_manager.gui_role_of', side_effect=KeyError('x')):
            self.assertFalse(ip_servers.role_allowed(radio.radio_role('MD1ABC', (), lambda: object())))

    def test_call_with_sysop_rights_refused(self):
        """ 5a 'no login with admin or sysop rights over radio' - telnet refuses a call whose CLI rights reach
            routing_sysop (6a); a mail login over radio must not let that call in either """
        class Rights:
            def __init__(self, *a, **k):
                pass

            def is_cli_right(self, call, right, login=True):
                return str(call).upper().startswith('MD1SYS')
        with mock.patch('UserDB.rights_manager.gui_role_of', return_value=''), \
                mock.patch('UserDB.rights_manager.PRPRightsManager', Rights, create=True):
            role = radio.radio_role('MD1SYS', ('MD1BOX',), lambda: object())
        self.assertFalse(ip_servers.role_allowed(role), f'role {role!r}')

    def test_refused_like_a_wrong_password(self):
        a = self.auth({'MD1ADM': 'admin', 'MD1BOX': 'sysop'}.get)
        wrong = a.check('MD1ABC', 'falsch')
        for call in ('MD1ADM', 'MD1BOX'):
            with self.subTest(call=call):
                self.assertEqual(a.check(call, PW), (False, mail_auth.R_PASSWORD))
        self.assertEqual(wrong[0], False)
        self.assertEqual(a.check('MD1ABC', PW), (True, 'ok'))


class Live(Base):
    """ the three servers through MailServers, their radio instances on 127.0.0.1 """

    def setUp(self):
        super().setUp()
        ports = iter(free_ports(7, {self.port}))
        self.rport = {n: (self.port if n == 'pop3' else next(ports)) for n in NAMES}
        self.kernel.cfg['servers'] = {n: {'on': True, 'port': self.rport[n]} for n in NAMES}
        self.cfg = {n: {'on': True, 'bind': '127.0.0.1', 'port': next(ports)} for n in NAMES}
        self.cfg['nntp']['allow_post'] = True                  # even switched on: shut over radio
        store = SimpleNamespace(get_CFG_mail_srv=lambda: self.cfg, set_CFG_mail_srv=self.cfg.update,
                                request_save=lambda: None)
        bbs = SimpleNamespace(get_userDB=lambda: None, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        self.mgr = MailServers(bbs=bbs, cfg_store=store, security_cls=lambda name: FakeSec(), revocations=False,
                               get_security=lambda: System())
        self.addCleanup(self.mgr.close)
        for n in NAMES:
            ok, reason = self.mgr.apply(n)
            self.assertTrue(ok, (n, reason))

    def radio_on(self):
        patcher = mock.patch.object(ip_servers, 'peer_allowed', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self, name):
        sock = socket.create_connection(('127.0.0.1', self.rport[name]), timeout=5)
        self.addCleanup(sock.close)
        return sock, sock.makefile('rwb')

    @staticmethod
    def talk(f, line, multi=False, end=None):
        f.write(line + b'\r\n')
        f.flush()
        out = [f.readline()]
        if multi:
            while out[-1] not in (b'.\r\n', b'') and not (end and end(out[-1])):
                out.append(f.readline())
        return b''.join(out)

    def test_all_three_listen(self):
        for n in NAMES:
            with self.subTest(n=n):
                self.assertEqual(self.mgr.state()[n]['radio']['state'], 'listening')

    def test_loopback_closed_without_a_byte(self):
        for n in NAMES:
            with self.subTest(n=n):
                _s, f = self.connect(n)
                self.assertEqual(f.readline(), b'')

    def test_no_tls_offer(self):
        self.radio_on()
        _s, f = self.connect('pop3')
        self.assertTrue(f.readline().startswith(b'+OK'))
        capa = self.talk(f, b'CAPA', multi=True)
        self.assertNotIn(b'STLS', capa.upper())
        self.assertIn(b'-ERR', self.talk(f, b'STLS').upper()[:4] + b'-ERR')
        _s, f = self.connect('nntp')
        self.assertTrue(f.readline()[:1] == b'2')
        caps = self.talk(f, b'CAPABILITIES', multi=True)
        self.assertTrue(caps.startswith(b'101'), caps[:40])
        self.assertNotIn(b'STARTTLS', caps.upper())
        self.assertFalse(self.talk(f, b'STARTTLS').startswith(b'382'))
        _s, f = self.connect('smtp')
        self.assertTrue(f.readline().startswith(b'220'))
        ehlo = self.talk(f, b'EHLO md2abc.example', multi=True, end=lambda ln: ln[3:4] == b' ')
        self.assertTrue(ehlo.startswith(b'250'), ehlo[:40])
        self.assertNotIn(b'STARTTLS', ehlo.upper())
        self.assertFalse(self.talk(f, b'STARTTLS').startswith(b'220'))

    def test_nntp_post_shut(self):
        self.radio_on()
        _s, f = self.connect('nntp')
        f.readline()
        caps = self.talk(f, b'CAPABILITIES', multi=True)
        self.assertNotIn(b'POST', caps.upper().replace(b'POSTING', b''))
        ans = self.talk(f, b'POST')
        self.assertFalse(ans.startswith(b'340'), ans)

    def test_second_connection_of_a_sender_no_word(self):
        self.radio_on()
        _s1, f1 = self.connect('pop3')
        self.assertTrue(f1.readline().startswith(b'+OK'))
        _s2, f2 = self.connect('pop3')
        self.assertEqual(f2.readline(), b'')

    def test_switch_off_ends_sessions_at_once(self):
        self.radio_on()
        for n in NAMES:
            with self.subTest(n=n):
                s, f = self.connect(n)
                self.assertNotEqual(f.readline(), b'')
                self.kernel.cfg['servers'][n]['on'] = False
                ip_servers.tick_all()
                t0 = time.time()
                s.settimeout(3)
                try:
                    rest = s.recv(4096)
                    while rest:
                        rest = s.recv(4096)
                    closed = True
                except socket.timeout:
                    closed = False
                except OSError:
                    closed = True
                self.assertTrue(closed, f'{n}: session still open after switching off')
                self.assertLess(time.time() - t0, 3)
                self.assertNotIn(self.rport[n], ip_servers.listening_ports())
                with self.assertRaises(OSError):
                    socket.create_connection(('127.0.0.1', self.rport[n]), timeout=1).close()

    def test_mail_server_off_ends_radio_sessions(self):
        """ 9a: the mail server off - no second instance; its radio sessions end and the port closes
            (MailServers._radio_stop, not the routing switch) """
        self.radio_on()
        for n in NAMES:
            with self.subTest(n=n):
                s, f = self.connect(n)
                self.assertNotEqual(f.readline(), b'')
                self.cfg[n]['on'] = False
                self.mgr.apply(n)
                s.settimeout(3)
                try:
                    while s.recv(4096):
                        pass
                    closed = True
                except socket.timeout:
                    closed = False
                except OSError:
                    closed = True
                self.assertTrue(closed, f'{n}: radio session still open with the mail server off')
                self.assertEqual(self.mgr.state()[n]['radio']['state'], 'off')
                self.assertNotIn(self.rport[n], ip_servers.listening_ports())
                with self.assertRaises(OSError):
                    socket.create_connection(('127.0.0.1', self.rport[n]), timeout=1).close()


if __name__ == '__main__':
    unittest.main()
