"""
S1 U4 (CORE>AX25-35, base feature/core-r42-ui-port 771753d8): ax25Port and ax25Connection call no method of the Tk
window any more, they publish UI events (core/ui_port): 'port_block_hit' for the block warning (from the RX thread),
'livepath' and 'channel_changed' after a call change by a node's line. The Tk adapter calls the old window methods.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.ax25Port import AX25Port
from core.ui_port.events import UiEvents
from ui_tk_fakes import tk_subscribe
from test_ax25_fwd_connect_r42 import _Base


def recorder():
    got = []
    return got, SimpleNamespace(publish=lambda kind, **f: got.append((kind, f)))


class TestPortBlockHit(unittest.TestCase):
    def test_publishes_port_block_hit_and_no_window_call(self):
        got, events = recorder()
        gui = mock.Mock()
        port = SimpleNamespace(port_id=3, _popt_handler=SimpleNamespace(ui_events=events, get_gui=lambda: gui))
        AX25Port._ui_block_hit(port)
        self.assertEqual(got, [('port_block_hit', {'port_id': 3})])
        gui.set_port_block_warning.assert_not_called()

    def test_without_events_nothing_happens(self):
        AX25Port._ui_block_hit(SimpleNamespace(port_id=1, _popt_handler=SimpleNamespace()))
        AX25Port._ui_block_hit(SimpleNamespace(port_id=1))

    def test_tk_collector_calls_the_old_window_method(self):
        bus, gui = UiEvents(), mock.Mock()
        tk_subscribe(bus, gui, name='tk')
        AX25Port._ui_block_hit(SimpleNamespace(port_id=2, _popt_handler=SimpleNamespace(ui_events=bus)))
        bus.drain_owned()
        gui.set_port_block_warning.assert_called_once_with()


class TestSwitchEvents(_Base):
    def setUp(self):
        super().setUp()
        self.got, events = recorder()
        self.gui = mock.Mock()
        self.conn._popt_handler = SimpleNamespace(ui_events=events, get_gui=lambda: self.gui,
                                                  get_sound_modul=lambda: mock.Mock())
        self.conn.ch_index = 4
        self.conn.port_id = 1

    def test_livepath_and_channel_changed(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        # NETZ_LAGEBILD 4.1 (R70): the old fields plus my_call and the typed onward hop (never proven)
        self.assertEqual(self.got, [('livepath', {'node': 'MD4XXX', 'ch_id': 4, 'port_id': 1, 'path': [],
                                                  'my_call': str(self.conn.my_call_str),
                                                  'hops': [['MD4XXX', 'uncertain', False, '']]}),
                                    ('channel_changed', {'what': 'channel'})])
        self.gui.add_LivePath_plot.assert_not_called()
        self.gui.on_channel_status_change.assert_not_called()

    def test_tk_collector_calls_the_old_window_methods(self):
        bus, gui = UiEvents(), mock.Mock()
        tk_subscribe(bus, gui, name='tk')
        self.conn._popt_handler.ui_events = bus
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        bus.drain_owned()
        gui.add_LivePath_plot.assert_called_once_with(node='MD4XXX', ch_id=4, port_id=1, path=[])
        gui.on_channel_status_change.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
