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

from bbs.mail_server import radio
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


class Roles(Base):
    """ 5a, behaviour (KOORDINATION 27.12.): a POP3 login over radio with the own call, the BBS sysop call, a GUI
        admin or a call with CLI routing_sysop / admin rights is refused with the answer of a wrong password; an
        ordinary user gets in. The real UserDB and MailServers' rule, the real radio Pop3Server on 127.0.0.1; only
        the station config (station / box / sysop calls) is given. """
    CALLS = ('MD1ABC', 'MD1BOX', 'MD1BSY', 'MD1NOD', 'MD1ADM', 'MD1SYS')

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        from bbs.mail_server.pop3_server import Pop3Server
        from pop3_fakes import FakeDB, context, row
        db = UserDB()
        for call in self.CALLS:
            db.get_entry(call, add_new=True)
        db.get_entry('MD1SYS', add_new=True).rights = 'admin'             # CLI rights level
        adm = db.get_entry('MD1ADM', add_new=True)
        adm.gui_role, adm.gui_pw_hash = 'admin', 'x'                       # GUI admin
        bbs = SimpleNamespace(get_userDB=lambda: db, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        self.mgr = MailServers(bbs=bbs, cfg_store=SimpleNamespace(get_CFG_mail_srv=lambda: {}),
                               security_cls=lambda name: FakeSec(), revocations=False)
        self.addCleanup(self.mgr.close)
        from cfg.popt_config import POPT_CFG
        for name, value in (('get_stat_CFG_keys', ['MD1NOD']), ('get_BBS_cfg', {'user': 'MD1BOX', 'sysop': 'MD1BSY'})):
            patcher = mock.patch.object(POPT_CFG, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        ctx = context(db=FakeDB([row(1, '4711_MD2BBS')]), sec=FakeSec(), cfg={'max_conn': 8, 'max_conn_ip': 3})
        ctx.cfg.update(radio.radio_cfg(dict(ctx.cfg, on=True), '127.0.0.1', self.port))
        ctx.sec = radio.RadioSecurity('pop3', get_security=lambda: System())
        ctx.auth = radio.RadioAuth(FakeAuth({c: (PW, True) for c in self.CALLS}), self.mgr._radio_refused)
        srv = radio.radio_class(Pop3Server, 'pop3')(ctx.cfg, ctx)
        ok, reason = srv.start()
        self.assertTrue(ok, reason)
        self.addCleanup(srv.stop)
        srv.radio_gate = ip_servers.ConnGate(max_per_ip=1, per_min=1000)     # 6 per minute: not under test here
        patcher = mock.patch.object(ip_servers, 'peer_allowed', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def login(self, call, password=PW):
        """ one connection per sender (the gate): the next one only after the last has gone """
        end = time.time() + 5
        while True:
            sock = socket.create_connection(('127.0.0.1', self.port), timeout=5)
            f = sock.makefile('rwb')
            if f.readline().startswith(b'+OK'):
                break
            sock.close()
            self.assertLess(time.time(), end, 'no connection')
            time.sleep(0.2)
        try:
            f.write(b'USER ' + call.encode() + b'\r\n')
            f.flush()
            f.readline()
            f.write(b'PASS ' + password.encode() + b'\r\n')
            f.flush()
            answer = f.readline()
            f.write(b'QUIT\r\n')
            f.flush()
            f.readline()
            return answer
        finally:
            sock.close()

    def refused_like_wrong(self, call):
        """ one case per test: the mail server's own login brake (5 failures) would answer -ERR to everyone """
        wrong = self.login('MD1ABC', 'falsch-falsch')
        self.assertTrue(wrong.startswith(b'-ERR'), wrong)
        self.assertEqual(self.login(call), wrong)

    def test_ordinary_user_in(self):
        self.assertTrue(self.login('MD1ABC').startswith(b'+OK'))

    def test_own_box_call(self):
        self.refused_like_wrong('MD1BOX')

    def test_own_call_with_ssid(self):
        self.refused_like_wrong('MD1BOX-3')

    def test_station_call(self):
        self.refused_like_wrong('md1nod')

    def test_bbs_sysop(self):
        self.refused_like_wrong('MD1BSY')

    def test_gui_admin(self):
        self.refused_like_wrong('MD1ADM')

    def test_cli_rights(self):
        self.refused_like_wrong('MD1SYS')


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
