"""
B1 (R37, decision DEV-Koordination): a UI frame without an address of its own (STATUS/MAIL beacon, ...) on an AXIP
port goes to the AXIP addresses of the routing links of that port, like TNN sends broadcasts over AXIP to its routes.
No link: one WARNING per port and destination, nothing sent. A multicast port and a frame with an address stay as
before. The port part runs over a real AXIP port object (send_UI_frame -> _unProto_buf -> _tx_device -> UDP on
127.0.0.1), the engine part over RoutingEngine.ui_axip_targets.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.ax25Port_AXIP import AXIP
from classes.CLbuffers import ListBuffer
from core.routing.engine import RoutingEngine


def _udp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('127.0.0.1', 0))
    sock.settimeout(2)
    return sock


class _Engine:
    def __init__(self, targets, enabled=True):
        self.enabled = enabled
        self.targets = targets
        self.asked = []

    def ui_axip_targets(self, port_id):
        self.asked.append(port_id)
        return list(self.targets)


def _port(engine, mh_addr=('', 0)):
    port = AXIP.__new__(AXIP)
    port.port_id = 4
    port.port_typ = 'AXIP'
    port._logTag = 'Port 4: '
    port._mh = SimpleNamespace(get_AXIP_fm_DB_MH=lambda call_str, param_fail=0: mh_addr)
    port._unProto_buf = ListBuffer()
    port._popt_handler = SimpleNamespace(get_routing_engine=lambda: engine)
    port.device = _udp()
    return port


def _flush(port):
    frames = []
    while not port._unProto_buf.is_empty:
        frame = port._unProto_buf.buffer_read
        frames.append(frame)
        port._tx_device(frame, multicast=False)
    return frames


class TestAxipUiToRoutingLinks(unittest.TestCase):
    def setUp(self):
        self.rx = [_udp(), _udp()]
        self.addr = [s.getsockname() for s in self.rx]

    def tearDown(self):
        for sock in self.rx:
            sock.close()

    def test_beacon_goes_to_every_link_address(self):
        engine = _Engine(self.addr)
        port = _port(engine)
        try:
            self.assertTrue(port.send_UI_frame(own_call='MD5NOD', add_str='STATUS', text=b'Links:  0\r', pid=0xF0))
            frames = _flush(port)
        finally:
            port.device.close()
        self.assertEqual(engine.asked, [4])
        self.assertEqual(sorted(f.axip_add for f in frames), sorted(self.addr))
        for sock in self.rx:
            data = sock.recv(2048)
            self.assertIn(b'Links:  0\r', data)

    def test_no_link_warns_once_and_sends_nothing(self):
        port = _port(_Engine([]))
        try:
            with self.assertLogs('PoPT', level=logging.WARNING) as logs:
                self.assertFalse(port.send_UI_frame(own_call='MD5BOX', add_str='MAIL', text=b'x'))
                self.assertFalse(port.send_UI_frame(own_call='MD5BOX', add_str='MAIL', text=b'x'))
                self.assertFalse(port.send_UI_frame(own_call='MD5NOD', add_str='STATUS', text=b'x'))
        finally:
            port.device.close()
        warnings = [r.getMessage() for r in logs.records if r.levelno == logging.WARNING]
        self.assertEqual(len(warnings), 2)
        self.assertTrue(port._unProto_buf.is_empty)

    def test_routing_off_counts_as_no_link(self):
        port = _port(_Engine(self.addr, enabled=False))
        try:
            with self.assertLogs('PoPT', level=logging.WARNING):
                self.assertFalse(port.send_UI_frame(own_call='MD5NOD', add_str='STATUS', text=b'x'))
        finally:
            port.device.close()

    def test_known_address_unchanged(self):
        engine = _Engine(self.addr)
        port = _port(engine, mh_addr=self.addr[1])
        try:
            self.assertTrue(port.send_UI_frame(own_call='MD5NOD', add_str='MD1AAA', text=b'x'))
            frames = _flush(port)
        finally:
            port.device.close()
        self.assertEqual([f.axip_add for f in frames], [self.addr[1]])
        self.assertEqual(engine.asked, [])

    def test_multicast_port_unchanged(self):
        engine = _Engine(self.addr)
        port = _port(engine)
        port._mcast_server = object()
        try:
            self.assertTrue(port.send_UI_frame(own_call='MD5NOD', add_str='STATUS', text=b'x'))
        finally:
            port.device.close()
        frame = port._unProto_buf.buffer_read
        self.assertEqual(tuple(frame.axip_add), ('', 0))
        self.assertEqual(engine.asked, [])


class TestEngineTargets(unittest.TestCase):
    @staticmethod
    def _peer(call, port_id, axip=('', 0), enabled=True, internal=False):
        return SimpleNamespace(call=call, port_id=port_id, axip=axip, enabled=enabled, internal=internal, digis=[])

    def test_links_of_the_port_once_each(self):
        peers = [self._peer('MD1AAA', 2, ('192.0.2.1', 10093)),
                 self._peer('MD1BBB', 2, ('192.0.2.1', 10093)),            # same address: once
                 self._peer('MD1CCC', 2),                                    # learned address (MH)
                 self._peer('MD1DDD', 3, ('192.0.2.4', 10093)),            # other port
                 self._peer('MD1EEE', 2, ('192.0.2.5', 10093), enabled=False),
                 self._peer('MD1FFF', 2, ('192.0.2.6', 10093), internal=True),
                 self._peer('MD1GGG', 2)]                                    # no address at all
        learned = {'MD1CCC': ('192.0.2.3', 10094)}
        fake = SimpleNamespace(enabled=True, db=SimpleNamespace(peers=peers, lock=threading.RLock()),
                               links=SimpleNamespace(resolve_axip=lambda p: p.axip if p.axip[0]
                                                     else learned.get(p.call, ('', 0))))
        self.assertEqual(RoutingEngine.ui_axip_targets(fake, 2), [('192.0.2.1', 10093), ('192.0.2.3', 10094)])
        fake.enabled = False
        self.assertEqual(RoutingEngine.ui_axip_targets(fake, 2), [])

    def test_busy_lock_gives_no_targets(self):
        """Port thread: a held routing lock must not block sending; [] (busy) instead of waiting forever."""
        lock = threading.Lock()
        peers = [self._peer('MD1AAA', 2, ('192.0.2.1', 10093))]
        fake = SimpleNamespace(enabled=True, db=SimpleNamespace(peers=peers, lock=lock),
                               links=SimpleNamespace(resolve_axip=lambda p: p.axip))
        held, release = threading.Event(), threading.Event()
        holder = threading.Thread(target=lambda: (lock.acquire(), held.set(), release.wait(), lock.release()))
        holder.start()
        held.wait(2)
        try:
            with mock.patch('core.routing.engine.PORT_WAIT', 0.05), self.assertLogs('PoPT', level='WARNING'):
                self.assertEqual(RoutingEngine.ui_axip_targets(fake, 2), [])
        finally:
            release.set()
            holder.join(2)


if __name__ == '__main__':
    unittest.main()
