"""
PRIO 113 (R75): the converse detection at the connection and in the channels snapshot - the RX/TX hooks of
AX25Conn and the NET/ROM L4 session (_send_gui_QSO_rx/_tx -> cli/conv_detect.conv_tap) and the field 'conv' of
core/ui_port/queries._conn_row. Counter check: red on aa54c7a6c (no hooks, no field). Calls MD<n>X...
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import CLI_TYP_CONVERSE
from cli import conv_detect as cd
from cli.conv_detect_const import CONV_DETECTED, CONV_HERE, CONV_OFF
from test_conv_detect_p113 import ENTER_1, conn


class Hooks(unittest.TestCase):
    """ the RX/TX hooks of AX25Conn and the NET/ROM L4 session, and the channels snapshot field (counter check:
        red on aa54c7a6c, the hooks and the field are missing there) """

    def _qso_obj(self, **kw):
        c, events = conn(ft_obj=None, pipe=None, app_bind=None, **kw)
        c.rx_tx_buf_guiData = SimpleNamespace(buffer_write=lambda item: None)
        return c, events

    def test_ax25_hooks(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        c, events = self._qso_obj()
        AX25Conn._send_gui_QSO_tx(c, b'conv\r')
        AX25Conn._send_gui_QSO_rx(c, b'<MD5XAE>: hello\r')
        self.assertEqual(cd.conv_state(c), CONV_DETECTED)
        self.assertEqual(len(events), 1)

    def test_l4_hooks(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session as L4Session
        c, _ = self._qso_obj()
        L4Session._send_gui_QSO_rx(c, ENTER_1)
        self.assertEqual(cd.conv_state(c), CONV_DETECTED)
        L4Session._send_gui_QSO_tx(c, b'/q\r')

    def test_channels_row(self):
        from core.ui_port.queries import _conn_row
        c, _ = conn()
        self.assertEqual(_conn_row(1, c)['conv'], CONV_OFF)
        cd.conv_tap(c, 'RX', ENTER_1, 1000.0)
        self.assertEqual(_conn_row(1, c)['conv'], CONV_DETECTED)
        c.cli_type = CLI_TYP_CONVERSE
        self.assertEqual(_conn_row(1, c)['conv'], CONV_HERE)


if __name__ == '__main__':
    unittest.main()
