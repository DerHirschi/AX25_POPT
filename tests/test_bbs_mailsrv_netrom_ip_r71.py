"""PRIO 105: POP3 / NNTP / SMTP over the NET/ROM IP (bbs/mail_server/radio.py, SERVER_NETROM_IP.md 5a, 6).
Own tests of DEV-BBS. A false kernel interface (ip_servers.set_provider) whose kernel.ip is 127.0.0.1, so the
radio instance binds for real; invented calls, the passwords are invented test values."""
import socket
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.mail_server import mail_auth, radio
from bbs.mail_server.manager import MailServers
from bbs.mail_server.pop3_server import Pop3Server
from core.routing.ip import ip_servers
from pop3_fakes import FakeAuth, FakeDB, FakeSec, context, row

PW = 'geheim-beispiel'
PORTS = range(600, 640)


def free_port():
    for n in PORTS:
        sock = socket.socket()
        try:
            sock.bind(('127.0.0.1', 10093 + n))
            return 10093 + n
        except OSError:
            continue
        finally:
            sock.close()
    raise AssertionError('no free test port')


class Kernel:
    def __init__(self, port, on=True, exists=True):
        self.cfg = dict(my_ip='10.0.0.1', my_bits=24, kernel=dict(enabled=True, dev='popt0', ip='127.0.0.1', bits=32),
                        servers={name: {'on': on, 'port': port} for name in ('pop3', 'nntp', 'smtp')},
                        allowed_nets=[])
        self.dev = dict(exists=exists, operstate='unknown')

    def __call__(self):
        return self.cfg, self.dev


class System:
    """ core.security's object, switched on, recording the reports """

    def __init__(self):
        self.active = True
        self.reports = []

    def report(self, service, ip, kind, port_id=-1, **detail):
        self.reports.append((service, kind, detail))

    def __getattr__(self, name):
        if name in ('accept', 'check_data', 'allow', 'allow_tx'):
            return lambda *a, **k: True
        if name in ('login_wait', 'login_wait_ip'):
            return lambda *a, **k: 0.0
        if name in ('count', 'register_service', 'unregister_service', 'audit'):
            return lambda *a, **k: None
        raise AttributeError(name)


class Base(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.kernel = Kernel(self.port)
        ip_servers.set_provider(self.kernel)
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        from cfg import log_helpers         # the listener's throttled warnings: the next test sees its own
        self.addCleanup(log_helpers._THROTTLE.reset)


class TestRadioCfg(unittest.TestCase):
    def test_no_tls_plain_fixed_limits_and_idle(self):
        cfg = dict(bind='0.0.0.0', port=10093, tls_cert='/etc/popt/a.pem', tls_key='/etc/popt/a.key',
                   allow_plain=False, max_conn=8, max_conn_ip=3, idle_auth=60, idle_trans=600)
        out = radio.radio_cfg(cfg, '10.0.0.2', 10094)
        self.assertEqual((out['bind'], out['port'], out['tls_cert'], out['tls_key'], out['allow_plain']),
                         ('10.0.0.2', 10094, '', '', True))
        self.assertEqual((out['max_conn'], out['max_conn_ip']), (2, 1))
        self.assertGreaterEqual(out['idle_auth'], 120)
        self.assertEqual(out['idle_trans'], radio.RADIO_IDLE_TRANS)
        self.assertEqual(cfg['bind'], '0.0.0.0')                    # the normal settings stay


class TestRadioSecurity(unittest.TestCase):
    def sec(self):
        system = System()
        return radio.RadioSecurity('pop3', get_security=lambda: system), system

    def test_every_report_says_via_netrom_ip(self):
        sec, system = self.sec()
        sec.login_ok('10.0.0.5', 'MD1ABC')
        sec.login_fail('10.0.0.5', 'MD1ABC', 'password')
        sec.report('10.0.0.5', 'first_line')
        self.assertEqual([r[2].get('via') for r in system.reports], ['netrom_ip'] * 3)

    def test_no_registration(self):
        sec, system = self.sec()
        with mock.patch.object(system, 'register_service', create=True) as reg:
            sec.register(('10.0.0.2', 10094))
            sec.unregister()
        reg.assert_not_called()

    def test_own_brake_also_with_the_security_system_on(self):
        sec, _system = self.sec()
        self.assertTrue(sec.external)
        for n in range(5):
            sec.login_fail('10.0.0.5', 'MD1ABC', 'password', attempt=n)
        self.assertGreater(sec.login_wait('10.0.0.5', ''), 0)          # the engine says 0 (protect list)
        normal = radio.MailSecurity('pop3', get_security=lambda: System())
        for n in range(5):
            normal.login_fail('10.0.0.5', 'MD1ABC', 'password', attempt=n)
        self.assertEqual(normal.login_wait('10.0.0.5', ''), 0.0)       # the counter-check: the normal instance


class TestRoles(unittest.TestCase):
    def test_a_refused_login_fails_like_a_wrong_password(self):
        refused = {'MD1ADM', 'MD1BOX'}
        auth = radio.RadioAuth(FakeAuth({c: (PW, True) for c in ('MD1ADM', 'MD1BOX', 'MD1ABC')}), refused.__contains__)
        self.assertEqual(auth.check('MD1ADM', PW), (False, mail_auth.R_PASSWORD))
        self.assertEqual(auth.check('MD1BOX', PW), (False, mail_auth.R_PASSWORD))
        self.assertEqual(auth.check('MD1ABC', PW), (True, 'ok'))
        self.assertEqual(auth.check('MD1ABC', 'falsch'), (False, 'password'))
        self.assertEqual(auth.fingerprint('MD1ABC'), 'fp-MD1ABC')      # the rest as the normal login
        broken = radio.RadioAuth(FakeAuth({'MD1ABC': (PW, True)}), lambda call: None)
        self.assertEqual(broken.check('MD1ABC', PW), (False, mail_auth.R_PASSWORD))     # not a clear no: refused

        def raising(call):
            raise RuntimeError('rights gone')
        failing = radio.RadioAuth(FakeAuth({'MD1ABC': (PW, True)}), raising)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(failing.check('MD1ABC', PW), (False, mail_auth.R_PASSWORD))   # TESTWACHE>BBS-23


class TestSysopOverRadio(unittest.TestCase):
    """ KOORDINATION (a), sysop taken wide: MailServers._radio_refused through ip_servers.radio_login_refused """

    def setUp(self):
        from cfg import log_helpers         # the helper's throttled warning: the next test sees its own
        self.addCleanup(log_helpers._THROTTLE.reset)
        self.entries = {'MD1ADM': SimpleNamespace(gui_role='admin', gui_pw_hash='x'),
                        'MD1OPR': SimpleNamespace(gui_role='operator', gui_pw_hash='x'),
                        'MD1SYS': SimpleNamespace(), 'MD1ABC': SimpleNamespace()}
        self.db = SimpleNamespace(get_entry=lambda call, add_new=False: self.entries.get(call))
        bbs = SimpleNamespace(get_userDB=lambda: self.db, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        self.mgr = MailServers(bbs=bbs, cfg_store=SimpleNamespace(get_CFG_mail_srv=lambda: {}),
                               security_cls=lambda name: FakeSec(), revocations=False)
        for target, value in (('core.routing.ip.ip_servers.own_calls', lambda: {'MD1BOX', 'MD1STA', 'MD1OWN'}),
                              ('UserDB.rights_manager.blocked_reason', lambda *a, **k: '')):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch('UserDB.rights_manager.PRPRightsManager.is_cli_right',
                             lambda mgr, call, right, is_auth, level='': call == 'MD1SYS' and right == 'routing_sysop')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_own_calls_gui_admin_and_cli_sysop_are_refused(self):
        self.assertTrue(self.mgr._radio_refused('MD1BOX-2'))              # the box / station / BBS sysop call
        self.assertTrue(self.mgr._radio_refused('MD1OWN'))
        self.assertTrue(self.mgr._radio_refused('MD1ADM'))                # GUI role admin
        self.assertTrue(self.mgr._radio_refused('MD1SYS'))                # CLI rights routing_sysop
        self.assertFalse(self.mgr._radio_refused('MD1OPR'))               # operator may (role_allowed)
        self.assertFalse(self.mgr._radio_refused('MD1ABC'))

    def test_a_broken_check_refuses(self):
        with mock.patch('UserDB.rights_manager.gui_role_of', side_effect=OSError('db gone')):
            self.assertTrue(self.mgr._radio_refused('MD1ABC'))


class TestRealUserDb(unittest.TestCase):
    """ SECURITY>BBS-74: with the real UserDB (no mock of the rights) an ordinary user gets in over radio, a call
    with an admin level does not - the rights manager works on SimpleNamespace(userDB=...) """

    def setUp(self):
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)

    def test_ordinary_user_in_admin_level_out(self):
        from UserDB.UserDBmain import UserDB
        from log_assert import assert_no_logs
        db = UserDB()
        db.get_entry('MD1ABC', add_new=True)
        db.get_entry('MD1SYS', add_new=True).rights = 'admin'
        bbs = SimpleNamespace(get_userDB=lambda: db, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        mgr = MailServers(bbs=bbs, cfg_store=SimpleNamespace(get_CFG_mail_srv=lambda: {}),
                          security_cls=lambda name: FakeSec(), revocations=False)
        with mock.patch('core.routing.ip.ip_servers.own_calls', lambda: {'MD1BOX'}):
            with assert_no_logs(self, 'PoPT', 'WARNING'):            # no failed check behind either answer
                self.assertFalse(mgr._radio_refused('MD1ABC'))
                self.assertTrue(mgr._radio_refused('MD1SYS'))       # refused by the right, not by an exception


class TestCheckRaisesPerServer(Base):
    """ KOORDINATION (TW 0bbbd5066): the sysop check raising refuses the login like a wrong password on POP3, NNTP
    and SMTP over radio - logged, the session answers, the server keeps running """

    def setUp(self):
        super().setUp()
        from ax25.ax25_ports.telnet import telnet_auth
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        entry = SimpleNamespace(mail_access=True, mail_pw=telnet_auth.hash_password(PW, iterations=1000),
                                blocked=False)
        users = SimpleNamespace(get_entry=lambda call, add_new=False: entry if call == 'MD1ABC' else None)
        taken = {self.port}
        for name in ('nntp', 'smtp', 'n_pop3', 'n_nntp', 'n_smtp'):     # radio ports, then the normal ones
            taken.add(free_port_other(taken))
        ports = iter(sorted(taken - {self.port}))
        self.rport = {'pop3': self.port, 'nntp': next(ports), 'smtp': next(ports)}
        normal = ports
        self.kernel.cfg['servers'] = {n: {'on': True, 'port': p} for n, p in self.rport.items()}
        cfg = {n: {'on': True, 'bind': '127.0.0.1', 'port': next(normal)} for n in self.rport}
        store = SimpleNamespace(get_CFG_mail_srv=lambda: cfg, set_CFG_mail_srv=cfg.update, request_save=lambda: None)
        bbs = SimpleNamespace(get_userDB=lambda: users, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        self.mgr = MailServers(bbs=bbs, cfg_store=store, security_cls=lambda name: FakeSec(), revocations=False,
                               get_security=lambda: System())
        self.addCleanup(self.mgr.close)
        for target, value in (('bbs.mail_server.mail_auth.MailAuth._blocked', lambda self, call: False),
                              ('bbs.mail_server.mail_auth.MailAuth._bbs_locked', lambda self, call: False)):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        def broken(call):
            raise RuntimeError('rights gone')
        self.mgr._radio_refused = broken
        for name in self.rport:
            self.assertEqual(self.mgr.apply(name), (True, ''))

    def connect(self, name):
        sock = socket.create_connection(('127.0.0.1', self.rport[name]), timeout=5)
        self.addCleanup(sock.close)
        self.sock = sock
        return sock.makefile('rwb')

    @staticmethod
    def talk(file, line):
        file.write(line + b'\r\n')
        file.flush()
        return file.readline()

    def login(self, name):
        import base64
        file = self.connect(name)
        file.readline()
        if name == 'pop3':
            self.talk(file, b'USER MD1ABC')
            return file, self.talk(file, b'PASS ' + PW.encode())
        if name == 'nntp':
            self.talk(file, b'AUTHINFO USER MD1ABC')
            return file, self.talk(file, b'AUTHINFO PASS ' + PW.encode())
        file.write(b'EHLO md1abc.example\r\n')
        file.flush()
        while file.readline()[3:4] == b'-':
            pass
        return file, self.talk(file, b'AUTH PLAIN ' + base64.b64encode(b'\0MD1ABC\0' + PW.encode()))

    def test_refused_on_every_server_and_the_server_lives(self):
        wrong = {'pop3': b'-ERR', 'nntp': b'481', 'smtp': b'535'}
        with mock.patch.object(ip_servers, 'peer_allowed', return_value=True):
            for name in self.rport:
                with self.subTest(name=name):
                    with self.assertLogs('PoPT', 'WARNING') as logs:
                        file, answer = self.login(name)
                    self.assertTrue(answer.startswith(wrong[name]), answer)
                    self.assertTrue(any('login check failed' in line for line in logs.output), logs.output)
                    self.assertFalse(any('worker error' in line for line in logs.output), logs.output)
                    file.close()            # the client closes first: TIME_WAIT on its port, not on the test port
                    self.sock.close()
                    srv = self.mgr._radio_server(name)
                    self.assertTrue(srv.running)
                    self.assertEqual(srv.counts['busy'], 0)


class TestServer(Base):
    """ the radio class of the real Pop3Server on 127.0.0.1 """

    def serve(self, system=None):
        self.system = system or System()
        ctx = context(db=FakeDB([row(1, '4711_MD2BBS')]), sec=FakeSec(), cfg={'max_conn': 8, 'max_conn_ip': 3})
        ctx.cfg.update(radio.radio_cfg(dict(ctx.cfg, on=True), '127.0.0.1', self.port))
        ctx.sec = radio.RadioSecurity('pop3', get_security=lambda: self.system)
        ctx.auth = radio.RadioAuth(FakeAuth({'MD1XYZ': (PW, True), 'MD1ADM': (PW, True)}),
                                   lambda call: call == 'MD1ADM')
        srv = radio.radio_class(Pop3Server, 'pop3')(ctx.cfg, ctx)
        ok, reason = srv.start()
        self.assertTrue(ok, reason)
        self.addCleanup(srv.stop)
        return srv

    def connect(self):
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        self.addCleanup(sock.close)
        return sock.makefile('rwb')

    @staticmethod
    def talk(file, line):
        file.write(line + b'\r\n')
        file.flush()
        return file.readline()

    def test_loopback_never(self):
        self.serve()
        with mock.patch('core.security.get_security', return_value=self.system):
            file = self.connect()
            self.assertEqual(file.readline(), b'')                     # closed without a byte
            time.sleep(0.1)
        self.assertEqual([r[1] for r in self.system.reports], ['not_whitelisted'])
        self.assertEqual(self.system.reports[0][2]['via'], 'netrom_ip')

    def test_session_without_stls_and_no_admin(self):
        self.serve()
        with mock.patch.object(ip_servers, 'peer_allowed', return_value=True):
            file = self.connect()
            self.assertTrue(file.readline().startswith(b'+OK'))
            file.write(b'CAPA\r\n')
            file.flush()
            capa = []
            while True:
                line = file.readline()
                capa.append(line.strip())
                if line in (b'.\r\n', b''):
                    break
            self.assertNotIn(b'STLS', capa)
            self.assertIn(b'USER', capa)
            self.assertTrue(self.talk(file, b'USER MD1ADM').startswith(b'+OK'))
            bad = self.talk(file, b'PASS ' + PW.encode())
            self.assertTrue(bad.startswith(b'-ERR'), bad)
            self.talk(file, b'QUIT')
            other = self.connect_later()
            self.assertTrue(self.talk(other, b'USER MD1ADM').startswith(b'+OK'))
            self.assertEqual(self.talk(other, b'PASS falsch'), bad)     # the same answer as a wrong password

    def connect_later(self):
        """ the gate: 1 connection per sender; wait until the first one is gone """
        end = time.time() + 5
        while time.time() < end:
            file = self.connect()
            line = file.readline()
            if line.startswith(b'+OK'):
                return file
            time.sleep(0.2)
        raise AssertionError('no second connection')

    def test_gate_one_per_sender(self):
        srv = self.serve()
        with mock.patch.object(ip_servers, 'peer_allowed', return_value=True):
            first = self.connect()
            self.assertTrue(first.readline().startswith(b'+OK'))
            second = self.connect()
            self.assertEqual(second.readline(), b'')                   # no word, no security event
            self.assertEqual(srv.counts['busy'], 1)
            self.assertEqual(self.system.reports, [])
            self.assertTrue(self.talk(first, b'QUIT').startswith(b'+OK'))
            self.connect_later()                                       # left: free again

    def test_a_register_error_frees_the_gate(self):
        """ SECURITY>BBS-73 KANN 2: an error between accept and the selector leaves no place taken """
        srv = self.serve()
        with mock.patch.object(ip_servers, 'peer_allowed', return_value=True), \
                mock.patch.object(srv._sel, 'register', side_effect=ValueError('gone')):
            file = self.connect()
            self.assertEqual(file.readline(), b'')
        self.assertEqual(srv._clients, {})
        with mock.patch.object(ip_servers, 'peer_allowed', return_value=True):
            self.connect_later()                                       # the sender's one place is free

    def test_idle_clock_stands_while_the_answer_is_out(self):
        srv = self.serve()
        client = SimpleNamespace(closed=False, outbuf=bytearray(b'x' * 100), sock=None, ip='10.0.0.5', port=1,
                                 conn=None)
        conn_ticks = []
        fake = SimpleNamespace(tick=lambda now=None: conn_ticks.append(now), last=0.0, _clock=lambda: 50.0)
        with mock.patch.object(Pop3Server, '_new_conn', lambda self, c: setattr(c, 'conn', fake)):
            srv._new_conn(client)
        client.conn.tick(1000.0)
        self.assertEqual(fake.last, 1000.0)                            # still sending: not idle
        client.outbuf.clear()
        with mock.patch.object(ip_servers, 'unsent_bytes', return_value=0):
            client.conn.tick(2000.0)
        self.assertEqual(fake.last, 1000.0)
        self.assertEqual(conn_ticks, [1000.0, 2000.0])


class TestManager(Base):
    def manager(self, on=True):
        cfg = {'pop3': {'on': on, 'bind': '127.0.0.1', 'port': free_port_other(self.port)}}
        store = SimpleNamespace(get_CFG_mail_srv=lambda: cfg, set_CFG_mail_srv=cfg.update, request_save=lambda: None)
        bbs = SimpleNamespace(get_userDB=lambda: None, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': ''}, _db=None)
        mgr = MailServers(bbs=bbs, cfg_store=store, security_cls=lambda name: FakeSec(), revocations=False,
                          get_security=lambda: System())
        self.addCleanup(mgr.close)
        return mgr, cfg

    def test_radio_instance_follows_switch_and_server(self):
        mgr, cfg = self.manager()
        self.assertEqual(mgr.apply('pop3'), (True, ''))
        self.assertEqual(mgr.state()['pop3']['radio'], {'state': 'listening', 'reason': '', 'port': self.port})
        self.assertIn(self.port, ip_servers.listening_ports())
        radio_srv = mgr._radio_server('pop3')
        self.assertEqual(radio_srv.cfg['bind'], '127.0.0.1')
        self.assertTrue(radio_srv.cfg['allow_plain'])
        self.assertIsNone(radio_srv.ctx.ssl)
        self.assertIs(radio_srv.ctx.locks, mgr.locks)                  # one session per call over both
        self.kernel.cfg['servers']['pop3']['on'] = False               # the routing switch off
        ip_servers.tick_all()
        self.assertEqual(mgr.state()['pop3']['radio']['state'], 'off')
        self.assertNotIn(self.port, ip_servers.listening_ports())
        self.assertFalse(radio_srv.running)
        self.kernel.cfg['servers']['pop3']['on'] = True
        ip_servers.tick_all()
        self.assertEqual(mgr.state()['pop3']['radio']['state'], 'listening')
        cfg['pop3']['on'] = False                                      # the mail server off: no radio either
        mgr.apply('pop3')
        self.assertEqual(mgr.state()['pop3']['radio']['state'], 'off')
        self.assertNotIn(self.port, ip_servers.listening_ports())

    def test_waits_for_popt0(self):
        self.kernel.dev['exists'] = False
        mgr, _cfg = self.manager()
        mgr.apply('pop3')
        self.assertEqual(mgr.state()['pop3']['radio'], {'state': 'waiting', 'reason': 'no_device', 'port': 0})
        self.kernel.dev['exists'] = True
        ip_servers.tick_all()
        self.assertEqual(mgr.state()['pop3']['radio']['state'], 'listening')

    def test_port_taken_waits(self):
        blocker = socket.socket()
        blocker.bind(('127.0.0.1', self.port))
        blocker.listen(1)
        self.addCleanup(blocker.close)
        mgr, _cfg = self.manager()
        self.assertEqual(mgr.apply('pop3'), (True, ''))                # the normal instance runs anyway
        self.assertEqual(mgr.state()['pop3']['radio']['state'], 'waiting')


def free_port_other(taken):
    taken = {taken} if isinstance(taken, int) else set(taken)
    for n in PORTS:
        port = 10093 + n
        if port in taken:
            continue
        sock = socket.socket()
        try:
            sock.bind(('127.0.0.1', port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    raise AssertionError('no free test port')


if __name__ == '__main__':
    unittest.main()
