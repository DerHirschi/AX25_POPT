import cli  # noqa: F401  (import order: avoids circular imports)
"""Bug hunt R48 final (Testwache, H48F-GUI-1): channel 0 is no channel (CORE-53) - but its QSO buffer must not grow.

Many sessions stay on channel 0 for their whole life: the uplink of a local link (core/routing/local_link.py
connect_incoming: never inserted), NET/ROM L4 sessions of a node user ('C <node>', cli_l4_connect), the L2 -> L4
bridge (l2_uplink_to_l4), L4 downlinks. They write every byte they pass into rx_tx_buf_guiData (L4 send_data with
gui_echo=True, receive_netrom_data -> _send_gui_QSO_rx). With a GUI attached only QsoFrame.update_qso_win reads that
buffer, and it reads get_all_connections() - channels > 0. Without a GUI popt_core.qso_drain_task drains every
connection. Up to e4c297b34 a second channel-0 session was moved onto a user channel (and drained there, with the
ERROR flood); since then none of them is ever drained: the buffer grows with the transit traffic until the session
ends. Tk-free; calls MD<n>xxx only.
Fern-GUI S2 (GUI>KOORDINATION-301): the window reads the QSO stream; with the stream on the core drains channel 0
into the QSO store itself, with a window too (qso_drain_task) - the window no longer touches channel 0.
"""
import unittest
from types import SimpleNamespace as NS

from classes.CLbuffers import ListBuffer
from core.connection_manager import ConnectionManager
from tests.log_assert import assert_no_logs


class _Session:
    def __init__(self, ch, call):
        self.ch_index = ch
        self.my_call_str = call
        self.rx_tx_buf_guiData = ListBuffer()


def _manager(ports, l4):
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._popt_handler = NS(port_manager=NS(ax25_ports={pid: NS(connections=dict(c)) for pid, c in ports.items()}))
    cm.l4_sessions = dict(l4)
    cm._gui = lambda: None
    return cm


class TestChannel0QsoBuffer(unittest.TestCase):
    def setUp(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        self.user = _Session(2, 'MD1ABC')                       # a user QSO on channel 2
        self.uplink = _Session(0, 'MD2USR')                     # local link uplink of a node user, channel 0
        self.l4 = _Session(0, 'MD3USR')                         # 'C <node>' over NET/ROM, channel 0
        self.cm = _manager({0: {'u': self.user}}, {'LL-1': self.uplink, 'L4-1': self.l4})
        self.shown = []

        def spool_entries(ch_id, entries):
            self.shown.append((ch_id, [(e['dir'], bytes.fromhex(e['raw'])) for e in entries]))

        # Fern-GUI S2: the user channels come from the QSO stream of the core (its own code over these sessions);
        # channel 0 the window still drains itself
        from gui_fake_client import CoreRowsClient
        from gui.guiMain.ui_streams_tk import StreamReader
        root = NS(ch_status_update=lambda: None, ui_client=CoreRowsClient(self.cm.get_all_connections))
        root.ui_streams = StreamReader(root)
        self.frame = NS(spool_entries=spool_entries, _gui_root=root)
        from core.popt_core import PoPTCore
        from core.qso_store import QsoStore
        from core.ui_port.streams import streams
        self.store = QsoStore()
        core = NS(_gui=object(), ui_streams=streams(root.ui_client.core), _qso_store=self.store,
                  port_manager=self.cm._popt_handler.port_manager, connection_manager=self.cm)
        stub = root.ui_client.core

        def core_round():
            # the core tasker: ui_task pumps the user channels into the stream, qso_drain_task takes channel 0
            core.ui_streams.pump_qso(stub)
            return PoPTCore.qso_drain_task(core)
        self.core_round = core_round

        def tick():
            self.core_round()
            QsoFrame.update_qso_win(self.frame)
            self.core_round()
        self.tick = tick

    def test_channel_0_buffers_do_not_grow_with_a_gui(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            for n in range(50):                                 # 50 GUI ticks of transit traffic
                for s in (self.uplink, self.l4):
                    s.rx_tx_buf_guiData.buffer_write(('RX', b'transit data %d\r' % n))
                    s.rx_tx_buf_guiData.buffer_write(('TX', b'transit echo %d\r' % n))
                self.tick()
        for s in (self.uplink, self.l4):
            self.assertTrue(s.rx_tx_buf_guiData.is_empty, f'{s.my_call_str}: '
                            f'{len(s.rx_tx_buf_guiData._buffer)} entries left on channel 0')
        self.assertEqual((self.uplink.ch_index, self.l4.ch_index), (0, 0))   # still no channel (CORE-53)

    def test_counter_check_user_channel_still_shown(self):
        self.user.rx_tx_buf_guiData.buffer_write(('RX', b'hello\r'))
        self.tick()
        self.assertIn((2, [('RX', b'hello\r')]), self.shown)
        self.assertNotIn(0, [ch for ch, _d in self.shown])     # channel 0 never goes to the QSO window


    def test_window_leaves_channel_0_to_the_core(self):
        self.uplink.rx_tx_buf_guiData.buffer_write(('RX', b'transit\r'))
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        QsoFrame.update_qso_win(self.frame)                     # the window alone
        self.assertFalse(self.uplink.rx_tx_buf_guiData.is_empty)
        self.core_round()
        self.assertTrue(self.uplink.rx_tx_buf_guiData.is_empty)

    def test_r49_into_the_qso_store_as_without_gui(self):
        """ R49 (KOORDINATION): with a GUI the channel-0 data go into the bounded QSO store, as
        popt_core.qso_drain_task does without a GUI - the same with and without GUI; user channels untouched.
        S2: the core does it (the stream is on after the window's first read) """
        self.tick()                                             # the window's first read switches the stream on
        store = self.store
        self.uplink.uid, self.l4.uid = 'LL-1', 'L4-1'
        self.uplink.rx_tx_buf_guiData.buffer_write(('RX', b'transit\r'))
        self.l4.rx_tx_buf_guiData.buffer_write(('TX', b'echo\r'))
        self.user.rx_tx_buf_guiData.buffer_write(('RX', b'hello\r'))
        self.tick()
        self.assertTrue(self.uplink.rx_tx_buf_guiData.is_empty)
        self.assertEqual([e[1:] for e in store.get_qso('LL-1')], [('RX', b'transit\r')])
        self.assertEqual([e[1:] for e in store.get_qso('L4-1')], [('TX', b'echo\r')])
        self.assertNotIn('U-2', store.get_uids())                       # channel 2: the QSO window shows it
        self.assertIn((2, [('RX', b'hello\r')]), self.shown)


if __name__ == '__main__':
    unittest.main()
