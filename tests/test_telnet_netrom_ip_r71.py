"""
PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §6): the telnet port on the NET/ROM IP - a second listener of the
telnet server on kernel.ip. Without a TUN: the false kernel interface puts kernel.ip on 127.0.0.1 and the sender
check is patched where a radio sender is needed (127.0.0.1 itself is never a radio sender).
"""
import random
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer, MSG_RADIO_PLAIN
from core.routing.ip import ip_servers
from tests.test_telnet_port import FakePort, FakeUserDB, Client

# the listener on kernel.ip needs a number of its own (the IP-server table names it); a free one of 10093+n at
# every setUp - a fixed 10099 met other tests of parallel blocks on vps (R72 full run)
TEST_PORTS = range(910, 990)            # 11003-11082: no other test binds there (POP3/NNTP pools end at 10895)


def free_nr_port() -> int:
    start = random.randrange(len(TEST_PORTS))
    for i in range(len(TEST_PORTS)):
        port = 10093 + TEST_PORTS[(start + i) % len(TEST_PORTS)]
        sock = socket.socket()
        try:
            sock.bind(('127.0.0.1', port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    raise unittest.SkipTest('no free test port 10093+910..989')


class Base(unittest.TestCase):
    sysop = staticmethod(lambda call: False)        # a rights check that knows no sysop (None refuses over radio)

    def setUp(self):
        self.nr_port = free_nr_port()
        self.ip_cfg = dict(my_ip='10.0.0.1', my_bits=24, kernel=dict(enabled=True, dev='popt0', ip='127.0.0.1'),
                           servers={'telnet.9': {'on': True, 'port': self.nr_port}})
        ip_servers.set_provider(lambda: (self.ip_cfg, {'exists': True}))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        self.dir = tempfile.mkdtemp(prefix='popt_tn_nrip_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.log = TelnetAccessLog(self.dir)
        self.addCleanup(self.log.stop)
        self.port = FakePort()
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: None,
                                                           probe=fallback_probe),
                                   sysop_rights=self.sysop)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.clients = []
        self.addCleanup(self._close_clients)

    def _close_clients(self):
        for client in self.clients:
            try:
                client.sock.close()
            except OSError:
                pass

    def client(self, port=None):
        client = Client(('127.0.0.1', self.nr_port if port is None else port))
        self.clients.append(client)
        return client

    def wait(self, cond, timeout=3.0):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.02)
        return cond()

    def radio(self):
        """ every sender counts as one from the radio net (the allowed-nets test has its own unit tests) """
        patcher = mock.patch.object(ip_servers, 'peer_allowed', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestTelnetNetromIp(Base):
    def test_listens_on_kernel_ip_with_warning(self):
        self.radio()
        self.assertEqual(self.server._nr_listener.state, ip_servers.LISTENING)
        self.assertIn(self.nr_port, ip_servers.listening_ports())
        c = self.client()
        text = c.read_until(b'Call: ')
        self.assertIsNotNone(text)
        self.assertIn(MSG_RADIO_PLAIN.encode(), text)
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertTrue(self.server.sessions()[0].radio)

    def test_normal_listener_has_no_warning(self):
        c = self.client(self.server.local_addr[1])
        text = c.read_until(b'Call: ')
        self.assertNotIn(MSG_RADIO_PLAIN.encode(), text)

    def test_sender_outside_the_nets_refused(self):
        # real check: 127.0.0.1 is never a radio sender
        with mock.patch.object(ip_servers, 'refuse') as refuse:
            c = self.client()
            self.assertTrue(c.closed())
            self.assertTrue(self.wait(lambda: refuse.called))
        refuse.assert_called_with('telnet', '127.0.0.1', 'telnet.9')
        self.assertEqual(self.server.sessions(), [])

    def test_radio_limits(self):
        self.radio()
        first = self.client()
        self.assertIsNotNone(first.read_until(b'Call: '))
        second = self.client()      # 1 per sender
        self.assertIsNotNone(second.read_until(b'Too many connections'))
        first.sock.close()
        self.assertTrue(self.wait(lambda: not self.server.sessions()))
        third = self.client()       # the gate is free again
        self.assertIsNotNone(third.read_until(b'Call: '))

    def test_accept_error_frees_the_gate(self):
        """ SECURITY>CORE-81 KANN 1: an error after the gate (here: the login machine) leaves no place behind """
        self.radio()
        with mock.patch('ax25.ax25_ports.telnet.telnet_server.LoginMachine', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'ERROR'):
            c = self.client()
            self.assertTrue(c.closed())
        self.assertTrue(self.wait(lambda: not self.server._nr_gate._open))
        ok = self.client()
        self.assertIsNotNone(ok.read_until(b'Call: '))

    def test_switch_off_closes_the_listener(self):
        sock = self.server._nr_listener.handle
        self.assertTrue(self.wait(lambda: sock in self.server._nr_socks))     # registered by the server thread
        self.ip_cfg['servers']['telnet.9']['on'] = False
        ip_servers.tick_all()
        self.assertEqual(self.server._nr_listener.state, ip_servers.OFF)
        self.assertTrue(self.wait(lambda: sock.fileno() == -1))
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', self.nr_port), timeout=1).close()

    def test_stop_forgets_the_listener(self):
        self.server.stop()
        self.assertEqual(ip_servers.state()['listeners'], [])
        self.assertNotIn(self.nr_port, ip_servers.listening_ports())


class TestTelnetNetromIpSysop(Base):
    sysop = staticmethod(lambda call: call == 'MD1CAL')

    def test_no_sysop_over_radio(self):
        self.radio()
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'Login incorrect.'))
        self.assertFalse(self.port.sessions)

    def test_sysop_on_the_normal_listener(self):
        c = self.client(self.server.local_addr[1])
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))

class RecSec:
    """ a security system that records every call; allow / is_banned answers set per test """
    active = True

    def __init__(self, allow=True, banned=False):
        self.calls, self._allow, self._banned = [], allow, banned

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def rec(*a, **k):
            self.calls.append((name, a, k))
            if name == 'allow':
                return self._allow
            if name == 'is_banned':
                return self._banned
            if name in ('login_wait', 'login_wait_ip'):
                return 0.0
            if name in ('call_match', 'call_state', 'report', 'audit', 'count'):
                return None
            return True
        return rec

    def is_active(self):
        return True

    def kinds(self):
        return [(a[2], k.get('via')) for n, a, k in self.calls if n == 'report']


class OldSec(RecSec):
    """ an engine before 587c3df21: accept / check_data take no report detail - the hook rebuilds the steps """

    def accept(self, service, ip, port_id=-1):
        self.calls.append(('accept', (service, ip), {'port_id': port_id}))
        return True

    def check_data(self, service, ip, data, expect='any', port_id=-1):
        self.calls.append(('check_data', (service, ip, data), {'expect': expect, 'port_id': port_id}))
        return True


class EngineSec(RecSec):
    """ Security API with detail (SECURITY>CORE-107): accept / check_data report themselves, with via;
    probe_mode 'warn' lets check_data say True for a foreign protocol (the radio listener closes anyway) """
    probe_mode = 'ban'

    def accept(self, service, ip, port_id=-1, **detail):
        self.calls.append(('accept', (service, ip), dict(detail, port_id=port_id)))
        if self._allow is False and self._banned:
            return False
        self.calls.append(('report', (service, ip, 'tcp_connect'), dict(detail)))
        if self._allow is False:
            self.calls.append(('report', (service, ip, 'not_whitelisted'), dict(detail)))
            return False
        return True

    def check_data(self, service, ip, data, expect='any', port_id=-1, **detail):
        self.calls.append(('check_data', (service, ip, data), dict(detail, expect=expect, port_id=port_id)))
        name = fallback_probe(data, expect)
        if not name:
            return True
        self.calls.append(('report', (service, ip, 'protocol_probe'), dict(detail, probe=name)))
        return self.probe_mode != 'ban'


class TestRadioReportsVia(Base):
    """ SERVER_NETROM_IP.md §5a / §8: every security report of the radio listener carries via='netrom_ip',
    the normal listener none - here with an engine without report detail (the hook's own steps) """
    SEC = OldSec

    def setUp(self):
        self.sec = self.SEC()
        real = TelnetSecurity.__init__

        def init(this, port_id, cfg, clock=time.time, get_security=None, probe=None):
            real(this, port_id, cfg, clock=clock, get_security=lambda: self.sec, probe=fallback_probe)
        patcher = mock.patch.object(TelnetSecurity, '__init__', init)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.radio()

    def login(self, port, password):
        c = self.client(port)
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'MD2SAW\r\n')
        self.assertIsNotNone(c.read_until(b'assword'))
        c.send(password + b'\r\n')
        return c

    def test_radio_reports_carry_via(self):
        c = self.login(self.nr_port, b'falsch1')
        self.assertTrue(self.wait(lambda: ('login_fail', 'netrom_ip') in self.sec.kinds()), self.sec.kinds())
        c.sock.close()                  # one radio session per sender (ConnGate)
        self.assertTrue(self.wait(lambda: not self.server._nr_gate._open))
        c = self.login(self.nr_port, b'geheim1')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertTrue(self.wait(lambda: ('login_ok', 'netrom_ip') in self.sec.kinds()), self.sec.kinds())
        kinds = self.sec.kinds()
        self.assertIn(('tcp_connect', 'netrom_ip'), kinds)
        self.assertEqual([k for k in kinds if k[1] != 'netrom_ip'], [])
        self.check_accept_way()

    def check_accept_way(self):
        self.assertNotIn('accept', [n for n, _a, _k in self.sec.calls])     # accept() takes no via

    def test_protocol_probe_over_radio(self):
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(self.wait(lambda: any(k[0] == 'protocol_probe' for k in self.sec.kinds())))
        self.assertIn(('protocol_probe', 'netrom_ip'), self.sec.kinds())
        self.assertTrue(c.closed())

    def test_ban_and_whitelist_over_radio(self):
        self.sec._allow, self.sec._banned = False, True
        self.assertTrue(self.client().closed())
        self.assertEqual(self.sec.kinds(), [])                  # a ban: closed without a report, like accept()
        self.sec._banned = False
        self.assertTrue(self.client().closed())
        self.assertTrue(self.wait(lambda: len(self.sec.kinds()) == 2))
        self.assertEqual(self.sec.kinds(), [('tcp_connect', 'netrom_ip'), ('not_whitelisted', 'netrom_ip')])

    def test_normal_listener_without_via(self):
        c = self.login(self.server.local_addr[1], b'falsch1')
        self.assertTrue(self.wait(lambda: any(k[0] == 'login_fail' for k in self.sec.kinds())))
        self.assertEqual([k for k in self.sec.kinds() if k[1] is not None], [])
        self.assertIn('accept', [n for n, _a, _k in self.sec.calls])
        c.sock.close()


class TestRadioReportsViaEngine(TestRadioReportsVia):
    """ the same with the Security API with detail (SECURITY>CORE-107): accept / check_data carry via themselves;
    the hook reports nothing twice, a foreign protocol over radio still closes in mode warn """
    SEC = EngineSec

    def check_accept_way(self):
        accepts = [k for n, _a, k in self.sec.calls if n == 'accept']
        self.assertTrue(accepts)
        self.assertTrue(all(k.get('via') == 'netrom_ip' for k in accepts), accepts)
        self.assertNotIn('is_banned', [n for n, _a, _k in self.sec.calls])     # no own steps of admit

    def test_probe_closes_in_mode_warn(self):
        self.sec.probe_mode = 'warn'
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(self.wait(lambda: c.closed()))
        probes = [k for k in self.sec.kinds() if k[0] == 'protocol_probe']
        self.assertEqual(probes, [('protocol_probe', 'netrom_ip')])            # one report, the engine's

    def test_takes_detail(self):
        from ax25.ax25_ports.telnet.security_hook import takes_detail
        self.assertTrue(takes_detail(EngineSec().accept))
        self.assertFalse(takes_detail(OldSec().accept))
        self.assertTrue(takes_detail(lambda service, ip, port_id=-1, via='': True))
        self.assertFalse(takes_detail(None))
        self.assertFalse(takes_detail(42))


if __name__ == '__main__':
    unittest.main()
