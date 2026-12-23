"""
Test matrix Telnet <-> PoPT security (KOORDINATION, preparation round 26): the real TelnetServer with the
REAL security engine (core.security), not a fake. Engine reports are processed with eng.pump() (no worker).

    bans          banned IP refused silently | ban during a session ends it | protocol probe bans |
                  login_fail counted per service, the own FailLock never locks beside the engine |
                  rule login_fail 'ban' locks the IP out
    whitelist     on the list: login | not on it: refused, 'not_whitelisted' reported | off: everyone
    masked IPs    no client IP on INFO (log guide rule 7): logbook login line, session error line;
                  security events (login failed, WARNING) may name it; notify (security alert): no IP in
                  the short text, the address only in the local detail, masked for external targets
    BBS proof     the login mode the server hands to the port is the one of THIS login (password/call/guest)

Example values only: calls MD..., IPs RFC 5737 (the clients themselves are 127.0.0.1).
"""
import logging
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer
from cfg.log_helpers import mask_host
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine
from tests.test_telnet_port import FakePort, FakeUserDB, Client

LOOP = '127.0.0.1'


class _MatrixCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tn_secm_')
        self.log = TelnetAccessLog(self.dir + '/tn')
        self.clients = []
        self.server = None

    def engine(self, **rules):
        cfg = getNew_security_cfg()
        cfg['protect_private'] = False          # the test clients are 127.0.0.1
        for rule, change in rules.items():
            cfg['rules'][rule].update(change)
        self.eng = SecurityEngine(cfg, self.dir + '/sec')
        self.eng.protect.replace([])
        self.sec = SecurityAPI(self.eng, None)
        return self.eng

    def start(self, with_security=True, **cfg):
        self.port = FakePort(**cfg)
        get = (lambda: self.sec) if with_security else (lambda: None)
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=get,
                                                           probe=fallback_probe))
        self.server.start()

    def client(self):
        c = Client(self.server.local_addr)
        self.clients.append(c)
        return c

    def tearDown(self):
        for c in self.clients:
            try:
                c.close()
            except OSError:
                pass
        if self.server is not None:
            self.server.stop()
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self, cond, timeout=3.0):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.02)
        return cond()

    def login_call(self, call='MD1CAL'):
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(call.encode() + b'\r\n')
        return c

    def login_password(self, password, call='MD2SAW'):
        c = self.login_call(call)
        self.assertIsNotNone(c.read_until(b'Password: '))
        c.send(password.encode() + b'\r\n')
        return c

    def retry(self, c, password='falsch1', call='MD2SAW'):
        """ After 'Login incorrect.' the dialog starts again with 'Call:'. """
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        c.send(call.encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b'Password: ', timeout=5))
        c.send(password.encode() + b'\r\n')

    def events(self, kind):
        self.eng.pump()
        return [ev for ev in self.eng._events if ev.get('kind') == kind]


class TestBans(_MatrixCase):
    def test_banned_ip_refused_silently(self):
        self.engine()
        self.eng.bans.ban(LOOP, 600, reason='test')
        self.start()
        c = self.client()
        self.assertTrue(c.closed())
        self.assertNotIn(b'Call', c.buf)                        # not a word for scanners
        self.assertEqual(len(self.server._sessions), 0)

    def test_ban_during_a_session_ends_it(self):
        self.engine()
        self.start()
        c = self.login_call()
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.eng.bans.ban(LOOP, 600, reason='test')
        c.send(b'?\r\n')                                        # next receive is checked
        self.assertTrue(c.closed())
        self.assertTrue(self.wait(lambda: 'MD1CAL' in self.port.closed))

    def test_protocol_probe_bans(self):
        self.engine()
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(c.closed())
        self.assertTrue(self.events('protocol_probe'))
        self.assertTrue(self.eng.bans.is_banned(LOOP))
        c2 = self.client()
        self.assertTrue(c2.closed())                            # the next connection is refused

    def test_login_fail_counted_faillock_never_locks_beside_the_engine(self):
        """ 'warn' (default for telnet): the engine counts, nobody locks - also not the own FailLock. """
        self.engine()
        self.start(fail_lock_count=2, max_attempts=10)
        c = self.login_password('falsch1')
        for _ in range(2):
            self.retry(c)
        self.assertTrue(self.wait(lambda: len(self.events('login_fail')) >= 3, 5))
        self.assertTrue(all(ev.get('service') == 'telnet' for ev in self.events('login_fail')))
        self.assertFalse(self.server.security.faillock.is_locked(LOOP))
        self.assertFalse(self.eng.bans.is_banned(LOOP))
        self.assertIsNotNone(self.login_call().read_until(b'MD1NOD> '))

    def test_rule_login_fail_ban_locks_the_ip_out(self):
        self.engine(login_fail={'per_service': {'telnet': {'count': 2, 'window': 600, 'mode': 'ban'}}})
        self.start(max_attempts=5)
        c = self.login_password('falsch1')
        self.retry(c)
        self.assertTrue(self.wait(lambda: (self.eng.pump() or True) and self.eng.bans.is_banned(LOOP), 5))
        self.assertIn('telnet', self.eng.bans.get(LOOP)['reason'])
        self.assertTrue(self.client().closed())

    def test_without_engine_the_own_faillock_locks(self):
        self.start(with_security=False, fail_lock_count=2, max_attempts=5)
        c = self.login_password('falsch1')
        self.retry(c)
        self.assertTrue(self.wait(lambda: self.server.security.faillock.is_locked(LOOP), 5))
        self.assertTrue(self.client().closed())


class TestWhitelist(_MatrixCase):
    def whitelist(self, *nets):
        cfg = getNew_security_cfg()
        cfg['protect_private'] = False
        cfg['whitelist'] = {'telnet': {'enabled': True, 'nets': [{'net': n, 'note': ''} for n in nets]}}
        self.eng = SecurityEngine(cfg, self.dir + '/sec')
        self.eng.protect.replace([])
        self.sec = SecurityAPI(self.eng, None)

    def test_on_the_list_logs_in(self):
        self.whitelist('127.0.0.1/32', '192.0.2.0/24')
        self.start()
        self.assertIsNotNone(self.login_call().read_until(b'MD1NOD> '))

    def test_not_on_the_list_refused_and_reported(self):
        self.whitelist('192.0.2.0/24')
        self.start()
        c = self.client()
        self.assertTrue(c.closed())
        self.assertNotIn(b'Call', c.buf)
        self.assertEqual(len(self.events('not_whitelisted')), 1)
        self.assertFalse(self.eng.bans.is_banned(LOOP))          # refused, not banned

    def test_other_service_list_does_not_apply(self):
        cfg = getNew_security_cfg()
        cfg['protect_private'] = False
        cfg['whitelist'] = {'tnc_emu': {'enabled': True, 'nets': [{'net': '192.0.2.0/24', 'note': ''}]}}
        self.eng = SecurityEngine(cfg, self.dir + '/sec')
        self.sec = SecurityAPI(self.eng, None)
        self.start()
        self.assertIsNotNone(self.login_call().read_until(b'MD1NOD> '))


class TestMaskedIPs(_MatrixCase):
    def test_no_ip_on_info(self):
        """ log guide rule 7: the logbook login line shows the masked host, not the address. """
        self.engine()
        self.start()
        with self.assertLogs(level=logging.INFO) as logs:
            self.assertIsNotNone(self.login_call().read_until(b'MD1NOD> '))
            self.wait(lambda: any('logged in' in line for line in logs.output))
        info = [line for line in logs.output if line.startswith('INFO')]
        self.assertTrue(any('logged in' in line for line in info), logs.output)
        self.assertFalse([line for line in info if LOOP in line], info)
        self.assertTrue(any(mask_host(LOOP) in line for line in info if 'logged in' in line))

    def test_login_failed_is_a_security_event(self):
        """ WARNING 'login failed' may name the IP (security event, rule 7 exception). """
        self.engine()
        self.start(max_attempts=5)
        with self.assertLogs('Logbook', level=logging.WARNING) as logs:
            c = self.login_password('falsch1')
            c.read_until(b'Password: ', timeout=5)
        self.assertTrue(any('login failed' in line and LOOP in line for line in logs.output), logs.output)

    def test_session_error_line_masked(self):
        self.engine()
        self.start()
        with patch.object(self.server.security, 'check_first', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', level=logging.ERROR) as logs:
            c = self.client()
            c.read_until(b'Call: ')
            c.send(b'MD1CAL\r\n')
            self.assertTrue(c.closed())
        lines = [line for line in logs.output if 'session error' in line]
        self.assertTrue(lines, logs.output)
        self.assertFalse([line for line in lines if LOOP in line], lines)

    def test_notify_ip_only_in_the_detail(self):
        """ core/notify hub: the security message itself has no IP; the local detail (log target) has the
        address, the detail for external targets (Telegram ...) only the masked host (review R25 SOLL-1).
        (Automatic bans reach notify only once the engine offers add_action_callback; the alert path is the
        one wired today.) """
        from core.notify.hub import NotifyHub
        self.engine(login_fail={'per_service': {'telnet': {'count': 2, 'window': 600, 'mode': 'warn'}}})
        published = []
        hub = NotifyHub.__new__(NotifyHub)
        hub._lang = lambda: 'en'

        def publish(category, text, detail='', key='', detail_ext=None):
            published.append((text, detail, detail if detail_ext is None else detail_ext))
            return True
        hub.publish = publish
        self.eng.add_alert_callback(hub.on_security_alert)
        self.start(max_attempts=5)
        c = self.login_password('falsch1')
        self.retry(c)
        self.assertTrue(self.wait(lambda: (self.eng.pump() or True) and bool(published), 5))
        for text, _detail, external in published:
            self.assertNotIn(LOOP, text)
            self.assertNotIn(LOOP, external)
            self.assertIn(mask_host(LOOP), external)
        self.assertTrue(any(LOOP in detail for _text, detail, _ext in published), published)


class TestBbsProof(_MatrixCase):
    """ The mode the server hands to the port (TelnetPort sets conn.telnet_login_mode from it, cliBOX proves
    the call for the first BBS password with it): the mode of THIS login, also with security on. """

    def test_modes_through_the_real_login(self):
        self.engine()
        self.start()
        self.assertIsNotNone(self.login_password('geheim1').read_until(b'MD1NOD> ', timeout=5))
        self.assertIsNotNone(self.login_call('MD1CAL').read_until(b'MD1NOD> '))
        self.assertTrue(self.wait(lambda: len(self.port.sessions) == 2))
        modes = {s.call: s.mode for s in self.port.sessions}
        self.assertEqual(modes, {'MD2SAW': 'password', 'MD1CAL': 'call'})
        # T8 (R43, SECURITY>TELNET-20): only the password login reports login_ok, the call login proves nothing
        self.assertEqual(len(self.events('login_ok')), 1)

    def test_failed_password_gives_no_session(self):
        self.engine()
        self.start(max_attempts=1)
        c = self.login_password('falsch1')
        self.assertTrue(c.closed(timeout=5))
        self.assertEqual(self.port.sessions, [])


if __name__ == '__main__':
    unittest.main()
