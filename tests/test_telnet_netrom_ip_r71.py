"""
PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §6): the telnet port on the NET/ROM IP - a second listener of the
telnet server on kernel.ip. Without a TUN: the false kernel interface puts kernel.ip on 127.0.0.1 and the sender
check is patched where a radio sender is needed (127.0.0.1 itself is never a radio sender).
"""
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

NR_PORT = 10099


class Base(unittest.TestCase):
    sysop = None

    def setUp(self):
        self.ip_cfg = dict(my_ip='10.0.0.1', my_bits=24, kernel=dict(enabled=True, dev='popt0', ip='127.0.0.1'),
                           servers={'telnet.9': {'on': True, 'port': NR_PORT}})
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

    def client(self, port=NR_PORT):
        client = Client(('127.0.0.1', port))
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
        self.assertIn(NR_PORT, ip_servers.listening_ports())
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
            socket.create_connection(('127.0.0.1', NR_PORT), timeout=1).close()

    def test_stop_forgets_the_listener(self):
        self.server.stop()
        self.assertEqual(ip_servers.state()['listeners'], [])
        self.assertNotIn(NR_PORT, ip_servers.listening_ports())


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


if __name__ == '__main__':
    unittest.main()
