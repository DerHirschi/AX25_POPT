"""
PRIO 76 U0: channel quiet per port (ax25Port.quiet_for). PRP over UI sends only after this much silence.
Own frames heard back do not count, a port group is one channel, ports without a radio channel are always
quiet, any error counts as a foreign frame (the channel is then busy).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def _frame(call):
    return SimpleNamespace(from_call=SimpleNamespace(call_str=call))


class PortQuietTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch.object(port_mod.time, 'monotonic', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        own = mock.patch('ax25.ax25_ports.telnet.own_calls.own_station_calls', return_value={'MD1ABC', 'MD1ABC-2'})
        self.own = own.start()
        self.addCleanup(own.stop)

    def _port(self, typ='KISSSER', port_id=0):
        port = AX25Port.__new__(AX25Port)
        port.port_id = port_id
        port.portname = 'TEST'
        port.port_typ = typ
        port.port_group = None
        port.portGroup_ports = {}
        port._heard_foreign = self.clock.now
        port._quiet_own_calls = (0.0, frozenset())
        return port

    def test_never_quiet_types(self):
        """ AX25>PRP-1: a TNC2-EMU port does not see the radio channel - never "quiet", however long ago """
        from ax25.ax25_ports.tnc_emu.config import PORT_TYPE, NOT_RADIO_TYPES
        self.assertIn(PORT_TYPE, port_mod.NEVER_QUIET_PORT_TYPES)
        self.assertLessEqual(set(NOT_RADIO_TYPES) - {'TELNET'}, set(port_mod.NEVER_QUIET_PORT_TYPES))
        for typ in port_mod.NEVER_QUIET_PORT_TYPES:
            port = self._port(typ)
            self.clock.now += 3600
            self.assertEqual(port.quiet_for(), 0.0, typ)

    def test_counts_from_last_foreign_frame(self):
        port = self._port()
        self.clock.now += 12
        self.assertEqual(port.quiet_for(), 12)
        port._note_heard(_frame('MD2XYZ'))
        self.assertEqual(port.quiet_for(), 0)
        self.clock.now += 3
        self.assertEqual(port.quiet_for(), 3)

    def test_own_frames_do_not_count(self):
        port = self._port()
        self.clock.now += 20
        port._note_heard(_frame('MD1ABC'))
        port._note_heard(_frame('md1abc-2'))
        self.assertEqual(port.quiet_for(), 20)
        port._note_heard(_frame('MD1ABC-3'))          # another SSID is no station of ours
        self.assertEqual(port.quiet_for(), 0)

    def test_undecodable_counts_as_busy(self):
        port = self._port()
        self.clock.now += 20
        port._note_heard(None)
        self.assertEqual(port.quiet_for(), 0)

    def test_garbage_in_rx_buffer_marks_busy(self):
        port = self._port()
        port._set_rx_TXD = lambda: None
        port.tnc_channel = 0
        self.clock.now += 20
        with mock.patch.object(port_mod, 'get_security'):
            port._process_rx_buf(SimpleNamespace(tnc_channel=0, raw_data=b'\x01\x02', kiss_frame=b'', axip_add=()))
        self.assertEqual(port.quiet_for(), 0)

    def test_own_calls_error_counts_as_foreign(self):
        port = self._port()
        self.clock.now += 20
        self.own.side_effect = RuntimeError('cfg')
        with mock.patch.object(port_mod, 'log_throttled') as log:
            port._note_heard(_frame('MD1ABC'))
        self.assertEqual(log.call_count, 1)
        self.assertEqual(port.quiet_for(), 0)

    def test_own_calls_cached(self):
        port = self._port()
        for _ in range(5):
            port._note_heard(_frame('MD1ABC'))
        self.assertEqual(self.own.call_count, 1)
        self.clock.now += port_mod.QUIET_OWN_CALLS_S
        port._note_heard(_frame('MD1ABC'))
        self.assertEqual(self.own.call_count, 2)

    def test_ports_without_radio_channel_always_quiet(self):
        for typ in port_mod.QUIET_FREE_PORT_TYPES:
            port = self._port(typ)
            port._note_heard(_frame('MD2XYZ'))
            self.assertEqual(port.quiet_for(), float('inf'), typ)

    def test_port_group_is_one_channel(self):
        a, b = self._port(port_id=0), self._port(port_id=1)
        a.port_group = b.port_group = object()
        a.portGroup_ports = b.portGroup_ports = {0: a, 1: b}
        self.clock.now += 30
        b._note_heard(_frame('MD2XYZ'))
        self.clock.now += 5
        self.assertEqual(a.quiet_for(), 5)
        self.assertEqual(b.quiet_for(), 5)


if __name__ == '__main__':
    unittest.main()
