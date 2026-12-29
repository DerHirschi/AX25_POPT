import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import socket
import tempfile
import time
import unittest
from types import SimpleNamespace

from ax25 import crc_x25
from ax25.ax25_ports.ax25Multicast import ax25Multicast
from ax25.ax25_ports.mcast import limits as mcast_limits
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from core.security import install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine

LOCAL = '127.0.0.1'
_NONE = object()


def with_crc(data: bytes) -> bytes:
    crc = crc_x25(data)
    return data + bytes.fromhex(hex(crc)[2:].zfill(4))[::-1]


RX_WAIT_S = 5.0                 # longest wait for a datagram on loopback (a loaded test host)
GARBAGE_RULE_COUNT = getNew_security_cfg()['rules']['axip_garbage']['count']
GARBAGE_RESERVE = 5


class _CountingSocket:
    """ the AXIP socket of the test, counting the datagrams recvfrom really returned """

    def __init__(self, sock):
        self._sock = sock
        self.received = 0

    def recvfrom(self, size):
        data = self._sock.recvfrom(size)
        self.received += 1
        return data

    def __getattr__(self, name):
        return getattr(self._sock, name)


class SecurityEnv(unittest.TestCase):
    """ Real engine (no worker thread: pump() by hand) installed as get_security(). """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_axip_')
        cfg = getNew_security_cfg()
        cfg['rules']['axip_garbage']['mode'] = 'ban'
        self.eng = SecurityEngine(cfg, self.dir)
        self.api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        # KOORDINATION>SECURITY-228 (R80 run 2): a test before may leave core.security._instance set on the module
        # (it wins over install) - e.g. a NullSecurity read through the lazy __getattr__ and set back. Off for this
        # test, as it was afterwards
        import core.security as security
        stale = security.__dict__.pop('_instance', _NONE)
        if stale is not _NONE:
            self.addCleanup(setattr, security, '_instance', stale)
        install(self.api)

    def tearDown(self):
        uninstall()
        shutil.rmtree(self.dir, ignore_errors=True)


class TestAxipPort(SecurityEnv):
    def setUp(self):
        super().setUp()
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.srv.bind((LOCAL, 0))
        self.srv.setblocking(False)
        self.cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.cli.bind((LOCAL, 0))
        self.cli.settimeout(0.3)
        self.port = AXIP.__new__(AXIP)          # no config, no thread: only _rx/_tx_device are used
        self.dev = _CountingSocket(self.srv)
        self.port.device = self.dev
        self.port.port_id = 3
        self.port._port_param = self.srv.getsockname()

    def tearDown(self):
        self.srv.close()
        self.cli.close()
        super().tearDown()

    def rx(self):
        """ the RxBuf of the next datagram: polls _rx until the port has really taken one from the socket (a
            dropped datagram has neither raw_data nor axip_add, so the buffer alone does not tell); no fixed wait
            that a loaded host could outrun (flaky under load, BBS R58) """
        taken = self.dev.received
        deadline = time.monotonic() + RX_WAIT_S
        while True:
            buf = self.port._rx()
            if self.dev.received > taken:
                return buf
            if time.monotonic() > deadline:
                self.fail(f'no datagram arrived within {RX_WAIT_S} s')
            time.sleep(0.005)

    def send(self, data: bytes):
        self.cli.sendto(data, self.srv.getsockname())

    def test_valid_frame_passes_and_is_counted(self):
        self.send(with_crc(b'\x96\x88\x84\x40\x40\x40\x60valid'))
        buf = self.rx()
        self.assertEqual(buf.raw_data, b'\x96\x88\x84\x40\x40\x40\x60valid')
        totals = self.eng.traffic.ip_totals(LOCAL)
        self.assertEqual(totals['rx_pkts'], 1)

    def test_localhost_is_protected(self):
        sent = GARBAGE_RULE_COUNT + GARBAGE_RESERVE
        for _ in range(sent):
            self.send(b'garbage without crc')
            self.rx()
        self.assertEqual(self.dev.received, sent)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))           # protected: alert only
        self.assertTrue(self.eng._alerts and self.eng._alerts[-1]['protected'])

    def test_garbage_bans_and_drops(self):
        self.eng.protect.replace([])                              # simulate a foreign address
        sent = GARBAGE_RULE_COUNT + GARBAGE_RESERVE              # a reserve above the threshold of the rule
        for _ in range(sent):
            self.send(b'garbage without crc')
            self.rx()
        self.assertEqual(self.dev.received, sent)                 # every one of them reached the port
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(LOCAL))
        self.send(with_crc(b'\x96\x88\x84\x40\x40\x40\x60valid'))
        buf = self.rx()                                            # waits until the port has taken it
        self.assertFalse(buf.raw_data)                             # dropped before decoding
        self.eng.tick()
        self.assertGreaterEqual(self.eng._hour['banned_hits'], 1)
        # TX to the banned IP is suppressed (decision 5)
        frame = SimpleNamespace(axip_add=self.cli.getsockname(), data_bytes=b'\x96\x88\x84\x40\x40\x40\x60tx')
        self.port._tx_device(frame)
        with self.assertRaises(socket.timeout):
            self.cli.recvfrom(800)
        self.eng.unban(LOCAL)
        self.port._tx_device(frame)
        self.cli.settimeout(RX_WAIT_S)                            # the positive check waits for its datagram
        self.assertEqual(self.cli.recvfrom(800)[0], with_crc(frame.data_bytes))

    def test_oversize(self):
        self.send(b'x' * 900)
        self.rx()
        self.eng.pump()
        self.assertEqual(self.eng._events[-1]['kind'], 'oversize')


class TestHooks(SecurityEnv):
    def test_call_block_report(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 2
        frame = SimpleNamespace(axip_add=('198.51.100.9', 10093), from_call=SimpleNamespace(call='MD2XYZ'))
        port._report_call_blocked(frame, 2)
        self.eng.pump()
        ev = self.eng._events[-1]
        self.assertEqual((ev['service'], ev['kind'], ev['ip'], ev['detail']['call'], ev['detail']['action']),
                         ('ax25', 'call_blocked', '198.51.100.9', 'MD2XYZ', 'reject'))

    def test_mcast_ip_change(self):
        mcast = ax25Multicast.__new__(ax25Multicast)
        mcast._mcast_member_add_list = {'MD2XYZ': ('198.51.100.9', 10093)}
        # set in __init__ since 1d67eb34 (one report per call and IP in 10 minutes)
        mcast._ip_change_limit = mcast_limits.WelcomeLimiter(interval=mcast_limits.REPORT_INTERVAL, max_per_min=20)
        mcast._report_ip_change('MD2XYZ', ('203.0.113.7', 10093))
        mcast._report_ip_change('MD2XYZ', ('198.51.100.9', 10093))     # same IP: nothing
        self.eng.pump()
        kinds = [(e['kind'], e['ip']) for e in self.eng._events]
        self.assertEqual(kinds, [('ip_change', '203.0.113.7')])
        mcast._mcast_member_add_list = {'MD2XYZ': ('198.51.100.9', 10093)}
        mcast._report_ip_change('MD2XYZ', ('203.0.113.7', 10093))     # same change again: once in 10 min
        self.eng.pump()
        self.assertEqual(len([e for e in self.eng._events if e['kind'] == 'ip_change']), 1)


class TestRegistration(SecurityEnv):
    """ AXIP.init() registers its services: the system schema draws a line even without events. """
    def port(self, mcast_server, multicast=True):
        port = AXIP.__new__(AXIP)
        port.port_id = 3
        port._loop_is_running = True
        port._port_param = (LOCAL, 0)
        port._port_cfg = {'parm_axip_Multicast': multicast}
        port._popt_handler = SimpleNamespace(get_mcast_server=lambda: mcast_server)
        port.init()
        self.addCleanup(port.device.close)
        return port

    def services(self):
        return sorted((k[0], k[1]) for k in self.eng._services)

    def test_axip_only(self):
        self.port(None, multicast=False)
        self.assertEqual(self.services(), [('axip', 3)])

    def test_multicast_port_registers_mcast(self):
        server = SimpleNamespace(set_mcast_port=lambda _port: None)
        port = self.port(server)
        self.assertEqual(self.services(), [('axip', 3), ('mcast', -1)])
        self.assertEqual(self.eng._services[('mcast', -1)]['proto'], 'udp')
        self.assertEqual(self.eng._services[('mcast', -1)]['local'], tuple(port._port_param))

    def test_second_multicast_port_does_not(self):
        from ax25.ax25Error import MCastInitError

        def refuse(_port):
            raise MCastInitError

        self.port(SimpleNamespace(set_mcast_port=refuse))
        self.assertEqual(self.services(), [('axip', 3)])


if __name__ == '__main__':
    unittest.main()
