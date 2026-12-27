"""
Testwache PRIO 105 integration (KOORDINATION): servers over the NET/ROM IP with a REAL TUN popt0 (test computer
ws2, prepared by its admin: popt0 owned by the test user, host side 172.16.105.1/24). Own group, one instance at a
time (file lock), skipped where popt0 is missing. PoPT's IpService attaches popt0 itself (KernelTun); the
NET/ROM side is captured (netrom.send), nothing goes on air or into a LAN: every datagram sent goes to kernel.ip.
Never touches ip_forward or any host setting.

- a server switched on (SecondListener on kernel.ip:port): a TCP SYN from NET/ROM gets the host's SYN-ACK back
  through popt0 to NET/ROM
- the host's ssh port and another port: ICMP 3/13 to the sender, nothing written to popt0
- the server switched off (another one on): its port also 3/13; all off: no listener, the host answers RST
Env: POPT_TW_POPT0_IP (default 172.16.105.1), POPT_TW_POPT0_DEV (popt0).
"""
import cli  # noqa: F401
import fcntl
import os
import socket
import struct
import time
import unittest
from unittest import mock

DEV = os.environ.get('POPT_FUNK_POPT0_DEV', os.environ.get('POPT_TW_POPT0_DEV', 'popt0'))
HOST_IP = os.environ.get('POPT_FUNK_POPT0_IP', os.environ.get('POPT_TW_POPT0_IP', '172.16.105.1'))
PEER_IP = HOST_IP.rsplit('.', 1)[0] + '.77'         # the radio station behind NET/ROM, inside popt0's /24
MY_IP = HOST_IP.rsplit('.', 1)[0] + '.2'
PORT = 10105
OTHER = 10106
LOCK = '/tmp/popt_tw_popt0.lock'


def _usable():
    if not os.path.exists(f'/sys/class/net/{DEV}') or not os.access('/dev/net/tun', os.R_OK | os.W_OK):
        return False
    try:
        s = socket.socket()
        s.bind((HOST_IP, 0))
        s.close()
        return True
    except OSError:
        return False


USABLE = _usable()


def csum(data: bytes) -> int:
    if len(data) % 2:
        data += b'\x00'
    s = sum(struct.unpack('!%dH' % (len(data) // 2), data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def tcp(src, dst, sport, dport, seq, ack=0, flags=0x02):
    hdr = struct.pack('!HHIIBBHHH', sport, dport, seq, ack, 5 << 4, flags, 4096, 0, 0)
    pseudo = socket.inet_aton(src) + socket.inet_aton(dst) + struct.pack('!BBH', 0, 6, len(hdr))
    return hdr[:16] + struct.pack('!H', csum(pseudo + hdr)) + hdr[18:]


@unittest.skipUnless(USABLE, f'no usable TUN {DEV} with {HOST_IP} here (ws2 only)')
class Popt0(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._lock = open(LOCK, 'w')
        fcntl.flock(cls._lock, fcntl.LOCK_EX)           # one instance at a time on this computer

    @classmethod
    def tearDownClass(cls):
        fcntl.flock(cls._lock, fcntl.LOCK_UN)
        cls._lock.close()

    def setUp(self):
        from core.routing.ip import ip_codec as c, ip_servers
        from core.routing.ip.ip_service import IpService
        from core.routing.ip.ip_tables import NETROM
        from core.routing.routing_db import RoutingDB
        self.c, self.ip_servers = c, ip_servers
        self.posted = []
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = True
        engine.post = lambda kind, data: self.posted.append(data) if kind == 'ip_kernel_rx' else None
        self.cfg = dict(my_ip=MY_IP, my_bits=24, kernel=dict(enabled=True, dev=DEV, ip=HOST_IP, bits=32),
                        servers={'pop3': {'on': True, 'port': PORT}, 'smtp': {'on': False, 'port': OTHER}},
                        allowed_nets=[])
        svc = IpService(engine)
        svc.load_config({'ip': self.cfg})
        svc.my_ip, svc.my_bits = c.ip2int(MY_IP), 24
        svc._setup_kernel()
        self.assertIsNotNone(svc.kernel)
        self.assertTrue(svc.kernel.active, svc.kernel.error)
        self.addCleanup(svc.stop)
        self.peer_route = lambda: svc.routes.add(c.ip2int(PEER_IP), 32, 0, NETROM)
        self.peer_route()
        svc.allow_icmp_error = lambda: True     # the ICMP rate limit is not under test here
        self.netrom = []
        svc.netrom = mock.Mock()
        svc.netrom.send.side_effect = lambda gw, dg: self.netrom.append(dg) or True
        self.svc = svc
        ip_servers.set_provider(lambda: (self.cfg, dict(exists=True, operstate='unknown')))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        self.listener = None

    def listen(self):
        def open_fn(addr, port):
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((addr, port))
            s.listen(1)
            return s
        self.listener = self.ip_servers.SecondListener('pop3', open_fn, lambda s: s.close())
        self.addCleanup(self.listener.stop, True)
        return self.listener.start()

    def syn(self, dport, sport=40000):
        c = self.c
        seg = tcp(PEER_IP, HOST_IP, sport, dport, 1000)
        dg = c.build_ip(c.IpHeader(src=c.ip2int(PEER_IP), dst=c.ip2int(HOST_IP), ttl=20, protocol=6, ident=sport),
                        seg)
        tx0 = self.svc.kernel.frames_tx
        self.svc.router.input(dg, 'NETROM', 'MD2RAD')
        return self.svc.kernel.frames_tx - tx0

    def pump(self, until, wait=2.0):
        """ datagrams the host wrote into popt0 go through the router, as the core's routing queue does """
        end = time.monotonic() + wait
        while time.monotonic() < end:
            while self.posted:
                self.svc.kernel_rx(self.posted.pop(0))
            for dg in self.netrom:
                if until(dg):
                    return dg
            time.sleep(0.02)
        return None

    def parse(self, dg):
        h, p = self.c.parse_ip(dg)
        return h, p

    def tcp_from(self, sport, flags_mask):
        def pred(dg):
            h, p = self.parse(dg)
            return (h.protocol == 6 and self.c.int2ip(h.src) == HOST_IP and
                    struct.unpack('!H', p[:2])[0] == sport and p[13] & flags_mask == flags_mask)
        return pred

    def icmp_admin(self, dg):
        h, p = self.parse(dg)
        return h.protocol == 1 and p[0] == 3 and p[1] == 13 and self.c.int2ip(h.dst) == PEER_IP

    def rst(self, sport, dport, seq):
        c = self.c
        seg = tcp(PEER_IP, HOST_IP, sport, dport, seq, flags=0x04)
        self.svc.router.input(c.build_ip(c.IpHeader(src=c.ip2int(PEER_IP), dst=c.ip2int(HOST_IP), ttl=20,
                                                    protocol=6), seg), 'NETROM', 'MD2RAD')

    # ------------------------------------------------------------------------------------------------ cases
    def test_server_on_answers_through_popt0(self):
        self.assertEqual(self.listen(), 'listening')
        self.assertEqual(self.syn(PORT, 40001), 1, 'the SYN went into popt0')
        got = self.pump(self.tcp_from(PORT, 0x12))
        self.assertIsNotNone(got, 'no SYN-ACK of the host came back to NET/ROM')
        self.rst(40001, PORT, 1001)

    def test_ssh_and_other_port_refused(self):
        self.listen()
        for port in (22, OTHER, 10107):
            with self.subTest(port=port):
                self.netrom.clear()
                self.assertEqual(self.syn(port, 40100 + port % 100), 0, 'written into popt0')
                self.assertIsNotNone(self.pump(self.icmp_admin, 0.5), 'no ICMP 3/13 to the sender')
                self.assertIsNone(self.pump(self.tcp_from(port, 0x02), 0.5), 'the host answered')

    def test_switched_off_server_refused(self):
        self.cfg['servers']['pop3']['on'] = False
        self.cfg['servers']['smtp']['on'] = True
        self.svc.load_config({'ip': self.cfg})
        self.peer_route()
        self.listen()
        self.assertEqual(self.listener.snapshot().get('state'), 'off')
        self.assertEqual(self.syn(PORT, 40201), 0)
        self.assertIsNotNone(self.pump(self.icmp_admin, 0.5))

    def test_all_off_no_listener(self):
        """ no server on: KERNELIF as before (TNN), but nothing listens for PoPT - the host answers RST """
        for entry in self.cfg['servers'].values():
            entry['on'] = False
        self.svc.load_config({'ip': self.cfg})
        self.peer_route()
        self.assertEqual(self.listen(), 'off')
        self.syn(PORT, 40301)
        self.assertIsNone(self.pump(self.tcp_from(PORT, 0x12), 1.0), 'a SYN-ACK without a server')

    def test_sender_check_on_the_real_socket(self):
        self.assertTrue(self.ip_servers.peer_allowed(PEER_IP))
        self.assertFalse(self.ip_servers.peer_allowed('127.0.0.1'))
        self.assertFalse(self.ip_servers.peer_allowed(HOST_IP.rsplit('.', 2)[0] + '.200.1'))

    def test_ip_forward_untouched(self):
        path = '/proc/sys/net/ipv4/ip_forward'
        before = open(path).read() if os.path.exists(path) else None
        self.listen()
        self.syn(PORT, 40401)
        self.pump(lambda dg: False, 0.3)
        self.rst(40401, PORT, 1001)
        self.assertEqual(open(path).read() if os.path.exists(path) else None, before)


if __name__ == '__main__':
    unittest.main()
