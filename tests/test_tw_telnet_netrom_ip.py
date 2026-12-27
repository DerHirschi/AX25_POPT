"""
Testwache R71 PRIO 105 (KOORDINATION): blind tests of telnet over the NET/ROM IP against
doc/protokolle/SERVER_NETROM_IP.md 5a/6a, against feature/core-r71-netrom-ip-servers 682db7e6f: the first line
is the plain-text warning; a sysop login over radio is refused like a wrong password (also case / spaces / SSID,
a broken rights check: refused); senders only from the allowed nets (loopback never, also when listed), access
log reasons netrom_ip and limit_radio; every security report of the radio listener carries via='netrom_ip'.
Harness of DEV-Core's test (kernel.ip on 127.0.0.1). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import time
import unittest
from unittest import mock

from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer, MSG_RADIO_PLAIN
from core.routing.ip import ip_servers
from tests import test_telnet_netrom_ip_r71 as base
from tests.test_telnet_netrom_ip_r71 import NR_PORT
from tests.test_telnet_port import FakeUserDB

SPEC_WARNING = ('*** Over radio: password and text go in plain text, readable by anyone. No sysop login.')


class RecSec:
    """ a security system that lets everything in and records every call """
    active = True

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def rec(*a, **k):
            self.calls.append((name, a, k))
            if name in ('login_wait', 'login_wait_ip'):
                return 0.0
            if name in ('call_match', 'call_state', 'report', 'audit', 'count'):
                return None
            return True
        return rec

    def is_active(self):
        return True

    def reports(self):
        return [(a, k) for n, a, k in self.calls if n == 'report']


class Tn(base.Base):
    def log_reasons(self):
        time.sleep(0.1)
        return repr(self.log.recent(100))           # the reasons of the access log entries

    def login(self, call, password=None, radio=True):
        c = self.client() if radio else self.client(self.server.local_addr[1])
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(call.encode() + b'\r\n')
        if password is not None:
            self.assertIsNotNone(c.read_until(b'assword'))
            c.send(password.encode() + b'\r\n')
        time.sleep(0.4)
        out = c.read_until(b'\x00', timeout=0.6)
        return (out or b'') + c.buf


class Warning(Tn):
    def test_first_line_is_the_warning(self):
        self.radio()
        c = self.client()
        text = c.read_until(b'Call: ')
        self.assertIsNotNone(text)
        lines = [ln for ln in text.replace(b'\r', b'').split(b'\n') if ln.strip(b' \xff\xfb\xfc\xfd\xfe\x01\x03')]
        self.assertIn(SPEC_WARNING.encode(), lines[0], text[:200])
        self.assertEqual(MSG_RADIO_PLAIN, SPEC_WARNING)


class Sysop(Tn):
    sysop = staticmethod(lambda call: str(call).strip().upper().split('-')[0] in ('MD1CAL', 'MD2SAW'))

    def setUp(self):
        super().setUp()
        self.radio()
        self.server._nr_gate = ip_servers.ConnGate(max_conn=50, max_per_ip=50, per_min=1000)    # not under test

    def form_refused(self, call):
        """ one form per test: three refused logins lock the sender (own FailLock), as for a wrong password """
        out = self.login(call)
        self.assertNotIn(b'MD1NOD> ', out)
        self.assertIn('radio_sysop', self.log_reasons())

    def test_call(self):
        self.form_refused('MD1CAL')

    def test_lower_case(self):
        self.form_refused('md1cal')

    def test_spaces(self):
        self.form_refused(' MD1CAL ')

    def test_ssid(self):
        self.form_refused('MD1CAL-7')

    def test_with_password_same_answer_as_a_wrong_one(self):
        wrong = self.login('MD2SAW', 'falsch1')
        for c in self.clients:
            c.sock.close()
        self.wait(lambda: not self.server.sessions())
        right = self.login('MD2SAW', 'geheim1')
        self.assertNotIn(b'MD1NOD> ', right)
        tail = lambda b: b.rsplit(b'assword', 1)[-1].strip(b': \r\n*')
        self.assertEqual(tail(right)[:40], tail(wrong)[:40])


class SysopCheckBroken(Tn):
    sysop = staticmethod(lambda call: 1 / 0)

    def test_fail_closed(self):
        self.radio()
        self.assertNotIn(b'MD1NOD> ', self.login('MD1CAL'))


class Senders(Tn):
    def test_loopback_never_even_when_listed(self):
        self.ip_cfg['allowed_nets'] = ['127.0.0.0/8']
        c = self.client()
        self.assertTrue(c.closed())
        self.assertEqual(c.buf, b'', 'closed without a word')
        self.assertEqual(self.server.sessions(), [])
        self.assertIn('netrom_ip', self.log_reasons())

    def test_limit_radio_logged(self):
        self.radio()
        first = self.client()
        self.assertIsNotNone(first.read_until(b'Call: '))
        second = self.client()
        self.assertIsNotNone(second.read_until(b'Too many connections'))
        self.assertIn('limit_radio', self.log_reasons())


class Via(base.Base):
    """ spec 5a: every security report of a second listener carries via='netrom_ip' """

    def setUp(self):
        self.sec = RecSec()
        real = TelnetSecurity.__init__

        def init(this, port_id, cfg, clock=time.time, get_security=None, probe=None):
            real(this, port_id, cfg, clock=clock, get_security=lambda: self.sec, probe=fallback_probe)
        patcher = mock.patch.object(TelnetSecurity, '__init__', init)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.radio()

    def radio_calls(self):
        time.sleep(0.3)
        return [(n, a, k) for n, a, k in self.sec.calls
                if n in ('report', 'accept') and '127.0.0.1' in a]

    def test_reports_of_the_radio_listener(self):
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'MD2SAW\r\n')
        self.assertIsNotNone(c.read_until(b'assword'))
        c.send(b'falsch1\r\n')
        time.sleep(0.5)
        calls = self.radio_calls()
        self.assertTrue(calls, self.sec.calls)
        for n, a, k in calls:
            with self.subTest(call=(n, a[:3])):
                self.assertEqual(k.get('via'), 'netrom_ip')

    def test_normal_listener_without_via(self):
        c = self.client(self.server.local_addr[1])
        self.assertIsNotNone(c.read_until(b'Call: '))
        for n, a, k in self.radio_calls():
            self.assertNotEqual(k.get('via'), 'netrom_ip')



if __name__ == '__main__':
    unittest.main()
