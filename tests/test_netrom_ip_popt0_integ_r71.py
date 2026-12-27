"""
PRIO 105 integration (doc/protokolle/SERVER_NETROM_IP.md §8): the real TUN popt0, the host's TCP stack and the
router rule. Runs only where popt0 exists and may be opened (test computer ws2: suite.sh with SUITE_PI=ws2), else
skipped. One popt0 per host: a file lock keeps parallel slots apart (only one test of this file at a time).

Setup on the test computer (root, once, not reboot-safe): ip tuntap add popt0 mode tun user <test user>;
ip addr add 172.16.105.1/24 dev popt0; ip link set popt0 mtu 236 up. The PoPT side is 172.16.105.2, a radio
sender 172.16.105.7.
"""
import fcntl
import os
import queue
import random
import socket
import struct
import sys
import time
import unittest
from unittest import mock

from core.routing.ip import ip_codec as c
from core.routing.ip import ip_servers
from core.routing.ip.ip_kernel import KernelTun, interface_state

DEV = 'popt0'
HOST_IP = '172.16.105.1'
POPT_IP = '172.16.105.2'
RADIO_IP = '172.16.105.7'
SERVER_PORT = 10097
OTHER_PORT = 10098          # a host server bound to all addresses (stands for sshd & co.)
LOCK = '/tmp/popt_popt0_test.lock'


def _usable() -> bool:
    if not sys.platform.startswith('linux') or not interface_state(DEV)['exists']:
        return False
    if not os.access('/dev/net/tun', os.R_OK | os.W_OK):
        return False
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((HOST_IP, 0))        # the host side address is on this computer (another popt0 setup: skip)
        return True
    except OSError:
        return False
    finally:
        probe.close()


def tcp(src, dst, sport, dport, seq, ack, flags) -> bytes:
    header = struct.pack('!HHIIBBHHH', sport, dport, seq, ack, 5 << 4, flags, 4096, 0, 0)
    pseudo = struct.pack('!IIBBH', c.ip2int(src), c.ip2int(dst), 0, c.TCP_PTCL, len(header))
    check = c.checksum(pseudo + header)
    return header[:16] + struct.pack('!H', check) + header[18:]


def datagram(src, dst, protocol, payload) -> bytes:
    return c.build_ip(c.IpHeader(src=c.ip2int(src), dst=c.ip2int(dst), ttl=30, protocol=protocol), payload)


@unittest.skipUnless(_usable(), f'needs the TUN popt0 with {HOST_IP} (test computer ws2, SUITE_PI=ws2)')
class Popt0Test(unittest.TestCase):

    def setUp(self):
        self._lock = open(LOCK, 'w')
        deadline = time.monotonic() + 120
        while True:
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    self.skipTest('popt0 busy (another slot)')
                time.sleep(1)
        self.addCleanup(self._lock.close)
        from core.routing.ip.ip_service import IpService
        from core.routing.ip.ip_tables import KERNEL, NETROM
        from core.routing.routing_db import RoutingDB
        cfg = dict(my_ip=POPT_IP, my_bits=24, kernel=dict(enabled=True, dev=DEV, ip=HOST_IP, bits=32),
                   servers={'pop3': {'on': True, 'port': SERVER_PORT}}, allowed_nets=[])
        ip_servers.set_provider(lambda: (cfg, interface_state(DEV)))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False          # the test opens the TUN itself
        svc = IpService(engine)
        svc.load_config({'ip': cfg})
        svc.my_ip, svc.my_bits = c.ip2int(POPT_IP), 24
        svc.cfg['kernel']['enabled'] = True
        svc.routes.add(c.ip2int(HOST_IP), 32, 0, KERNEL)
        svc.routes.add(c.ip2int(RADIO_IP), 32, 0, NETROM)     # the way back to the radio sender
        svc.netrom = mock.Mock()            # what goes back to radio
        self.rx = queue.Queue()
        svc.kernel = KernelTun(self.rx.put, DEV)
        if not svc.kernel.start():
            self.skipTest(f'popt0 not opened: {svc.kernel.error}')
        self.addCleanup(svc.kernel.stop)
        self.svc = svc
        # the PoPT server: its second listener on kernel.ip only
        self.servers = []
        self.sport = random.randrange(40000, 60000, 4)      # fresh source ports: no state of an earlier run

        def open_fn(addr, port):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((addr, port))
            sock.listen(2)
            sock.settimeout(3)
            self.servers.append(sock)
            return sock
        self.listener = ip_servers.SecondListener('pop3', open_fn, lambda s: s.close())
        self.assertEqual(self.listener.start(), ip_servers.LISTENING)
        time.sleep(0.2)
        self._drain()

    def _drain(self):
        while not self.rx.empty():
            self.rx.get_nowait()

    def from_radio(self, data: bytes):
        from core.routing.ip.ip_tables import NETROM
        self.svc.router.input(data, NETROM, 'MD7RAD')

    def wait_tcp(self, sport, timeout=3.0, flags=0):
        """ the next TCP segment from the host to the radio sender's port sport (with all `flags`), or None """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data = self.rx.get(timeout=0.2)
            except queue.Empty:
                continue
            header, payload = c.parse_ip(data)
            if header.protocol == c.TCP_PTCL and (payload[2] << 8 | payload[3]) == sport \
                    and payload[13] & flags == flags:
                return header, payload
        return None

    def test_server_port_answers_and_peer_is_radio(self):
        self.from_radio(datagram(RADIO_IP, HOST_IP, c.TCP_PTCL, tcp(RADIO_IP, HOST_IP, self.sport, SERVER_PORT,
                                                                    1000, 0, 0x02)))
        got = self.wait_tcp(self.sport, flags=0x12)
        self.assertIsNotNone(got, 'no SYN-ACK from the host stack')
        header, payload = got
        self.assertEqual(c.int2ip(header.src), HOST_IP)
        self.assertEqual(payload[13] & 0x12, 0x12)
        server_seq = struct.unpack('!I', payload[4:8])[0]
        self.from_radio(datagram(RADIO_IP, HOST_IP, c.TCP_PTCL, tcp(RADIO_IP, HOST_IP, self.sport, SERVER_PORT,
                                                                    1001, server_seq + 1, 0x10)))
        conn, peer = self.servers[0].accept()
        conn.close()
        self.assertEqual(peer[0], RADIO_IP)             # the real sender, no NAT
        self.assertTrue(ip_servers.peer_allowed(peer[0]))
        self.assertFalse(ip_servers.peer_allowed('127.0.0.1'))

    def test_other_host_port_stays_shut(self):
        """ SECURITY-454 MUSS 1: a host server on 0.0.0.0 is not reachable from radio """
        other = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(('0.0.0.0', OTHER_PORT))
        other.listen(1)
        self.addCleanup(other.close)
        self.from_radio(datagram(RADIO_IP, HOST_IP, c.TCP_PTCL, tcp(RADIO_IP, HOST_IP, self.sport + 1, OTHER_PORT,
                                                                    2000, 0, 0x02)))
        self.assertIsNone(self.wait_tcp(self.sport + 1, timeout=1.5), 'the host answered on a shut port')
        self.assertEqual(self.svc.drops[-1][1], 'kernel_port_shut')
        self.assertTrue(self.svc.netrom.send.called)     # ICMP 3/13 back to radio

    def test_listener_down_port_shut(self):
        self.listener.stop()
        self.from_radio(datagram(RADIO_IP, HOST_IP, c.TCP_PTCL, tcp(RADIO_IP, HOST_IP, self.sport + 2, SERVER_PORT,
                                                                    3000, 0, 0x02)))
        self.assertIsNone(self.wait_tcp(self.sport + 2, timeout=1.5))
        self.assertEqual(self.svc.drops[-1][1], 'kernel_port_shut')

    def test_ping_host_side(self):
        self.from_radio(datagram(RADIO_IP, HOST_IP, c.ICMP_PTCL, c.build_echo(c.ICMP_ECHO, 7, 1, b'popt')))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                header, payload = c.parse_ip(self.rx.get(timeout=0.2))
            except queue.Empty:
                continue
            if header.protocol == c.ICMP_PTCL and payload[0] == c.ICMP_ECHO_REPLY:
                return
        self.fail('no echo reply from the host side')


if __name__ == '__main__':
    unittest.main()
