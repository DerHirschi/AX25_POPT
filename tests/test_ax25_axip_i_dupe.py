"""
R43, KOORDINATION>AX25-52: AXIP I-frame duplicate filter (doc/protokolle/foreign_protocols_axip_agwpe.md
"I-frame duplicate filter", ax25/ax25_ports/axip_dupe.py, ax25Port_AXIP._axip_i_copy).
"""
import cli  # noqa: F401  (import order: circular imports in PoPT)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import axip_dupe
from ax25.ax25_ports.axip_dupe import AxipIDupeFilter, i_frame_poll
from cfg.default_config import getNew_port_cfg

PEER = ('192.0.2.7', 10093)


def raw_frame(kind='I', ns=1, nr=2, pf=False, payload=b'line 1\r', mod128=False):
    frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD2BBB'))
    ctl = frame.ctl_byte
    ctl.nr, ctl.ns, ctl.pf, ctl.cmd = nr, ns, pf, True
    if kind == 'I':
        ctl.IcByte()
        frame.pid_byte.text()
        frame.payload = payload
    elif kind == 'RR':
        ctl.RRcByte()
    else:
        ctl.UIcByte()
        frame.pid_byte.text()
        frame.payload = payload
    if mod128:
        ctl.modulo = 128
        frame.from_call.r_bits = '01'           # PE1CHL: 0x40 cleared = modulo-128 frame
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


class TestIFramePoll(unittest.TestCase):
    def test_kinds_and_p_bit(self):
        self.assertEqual(i_frame_poll(raw_frame()), (True, False))
        self.assertEqual(i_frame_poll(raw_frame(pf=True)), (True, True))
        self.assertEqual(i_frame_poll(raw_frame('RR')), (False, True))
        self.assertEqual(i_frame_poll(raw_frame('UI')), (False, True))
        self.assertEqual(i_frame_poll(b'\x00\x01'), (False, True))      # garbage

    def test_modulo_128(self):
        self.assertEqual(i_frame_poll(raw_frame(ns=1, mod128=True)), (True, False))
        self.assertEqual(i_frame_poll(raw_frame(ns=1, pf=True, mod128=True)), (True, True))


class TestFilter(unittest.TestCase):
    def setUp(self):
        self.f = AxipIDupeFilter()
        self.raw = raw_frame()

    def copy(self, t, address=PEER, raw=None, is_i=True, poll=False, window=10):
        return self.f.is_copy(address, self.raw if raw is None else raw, is_i, poll, window, t)

    def test_late_copies_dropped(self):
        self.assertFalse(self.copy(100.0))
        self.assertTrue(self.copy(100.1))
        self.assertTrue(self.copy(103.0))
        self.assertEqual(self.f.dropped, 2)

    def test_window_from_the_first_copy(self):
        self.assertFalse(self.copy(100.0))
        self.assertTrue(self.copy(109.0))
        self.assertFalse(self.copy(110.0))          # not extended by the copy at 109
        self.assertTrue(self.copy(115.0))           # 110 is the new first copy

    def test_other_address_port_or_bytes_pass(self):
        self.assertFalse(self.copy(100.0))
        self.assertFalse(self.copy(100.1, address=('192.0.2.8', 10093)))
        self.assertFalse(self.copy(100.1, address=('192.0.2.7', 10094)))
        self.assertFalse(self.copy(100.1, raw=raw_frame(ns=2)))

    def test_poll_and_other_frames_never(self):
        for is_i, poll in ((True, True), (False, False)):
            with self.subTest(is_i=is_i, poll=poll):
                f = AxipIDupeFilter()
                self.assertFalse(f.is_copy(PEER, self.raw, is_i, poll, 10, 1.0))
                self.assertFalse(f.is_copy(PEER, self.raw, is_i, poll, 10, 1.1))

    def test_off(self):
        self.assertFalse(self.copy(100.0, window=0))
        self.assertFalse(self.copy(100.1, window=0))
        self.assertEqual(len(self.f), 0)

    def test_table_limit(self):
        f = AxipIDupeFilter(max_keys=16)
        for n in range(40):
            f.is_copy(PEER, bytes([n]) * 20, True, False, 10, 100.0)
        self.assertLessEqual(len(f), 16)
        self.assertFalse(f.is_copy(PEER, bytes([0]) * 20, True, False, 10, 100.1))     # oldest gone
        self.assertTrue(f.is_copy(PEER, bytes([39]) * 20, True, False, 10, 100.1))


class TestAxipPort(unittest.TestCase):
    def port(self, **cfg):
        from ax25.ax25_ports.ax25Port_AXIP import AXIP
        port = AXIP.__new__(AXIP)
        port.port_id = 3
        port._port_cfg = dict(getNew_port_cfg(), **cfg)
        return port

    def rx(self, port, raw, t, address=PEER):
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        buf = SimpleNamespace(raw_data=raw, axip_add=address)
        with mock.patch('ax25.ax25_ports.ax25Port_AXIP.time.monotonic', return_value=t):
            return port._axip_i_copy(frame, buf)

    def test_factory_10_s_and_counter(self):
        self.assertEqual(getNew_port_cfg()['parm_axip_i_dupe_s'], axip_dupe.AXIP_I_DUPE_DEFAULT_S)
        port = self.port()
        raw = raw_frame()
        self.assertEqual([self.rx(port, raw, t) for t in (50.0, 50.1, 53.0, 61.0)], [False, True, True, False])
        self.assertEqual(port.axip_rx_counters(), dict(i_dupes=2))

    def test_mod8_wrap_copy_after_3_s_dropped(self):
        """ the case of DEV-Multicast: a copy 3 s late would be the next frame after a wrap of N(S) """
        port = self.port()
        frames = [raw_frame(ns=n % 8, nr=0, payload=b'line %d\r' % (n % 8)) for n in range(16)]
        t = 10.0
        for raw in frames[:8]:
            self.assertFalse(self.rx(port, raw, t))
            t += 0.2
        self.assertTrue(self.rx(port, frames[0], t + 1.0))     # late copy of N(S) 0 with the same bytes

    def test_port_key_and_off(self):
        port = self.port(parm_axip_i_dupe_s=0)
        raw = raw_frame()
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 1.1)], [False, False])
        port = self.port(parm_axip_i_dupe_s=2)
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 2.5, 3.5)], [False, True, False])
        port = self.port(parm_axip_i_dupe_s='kaputt')
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 9.0)], [False, True])

    def test_p_bit_and_ui_pass(self):
        port = self.port()
        for raw in (raw_frame(pf=True), raw_frame('UI'), raw_frame('RR')):
            with self.subTest(raw=raw):
                self.assertEqual([self.rx(port, raw, t) for t in (1.0, 1.1)], [False, False])

    def test_schema(self):
        from cfg import cfg_schema
        entry = cfg_schema.find('port_cfgs.0.parm_axip_i_dupe_s')
        self.assertEqual((entry['type'], entry['range']), ('int', (0, 60)))


if __name__ == '__main__':
    unittest.main()
