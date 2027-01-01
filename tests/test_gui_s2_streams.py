"""Fern-GUI S2 order 3 (main window): the QSO window and the monitor read the streams of the UI client
(core/ui_port/streams.py, DEV-Core) instead of the connections' buffers and get_monitor_data. The rows come from
the core's own code over stand-in connections (gui_fake_client.CoreRowsClient). Tk-free; calls MD<n>xxx only."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from classes.CLbuffers import ListBuffer
from core.ui_port.streams import streams
from device_fakes import ui_frame_bytes
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.guiMain.ui_streams_tk import StreamReader
from gui_fake_client import CoreRowsClient
from log_assert import assert_no_logs


class _Conn:
    def __init__(self, ch, my_call='MD1XYZ', to_call='MD2ABC', uid='U-1', encoding=None, incoming=False):
        self.ch_index = ch
        self.my_call_str, self.to_call_str, self.uid = my_call, to_call, uid
        self.rx_tx_buf_guiData = ListBuffer()
        self.user_db_ent = SimpleNamespace(Encoding=encoding, Name='', QTH='', LOC='', Distance=0, TYP='',
                                           Software='') if encoding else None
        self.ft_obj = None
        self.is_incoming_connection = lambda: incoming


def _collector():
    """ the U8 collector without a bus: only its stream marks """
    col = TkUiCollector.__new__(TkUiCollector)
    col.qso_pending, col.mon_pending, col.streams_lost = set(), False, False
    col._gui, col._unknown, col.resyncs = SimpleNamespace(), set(), 0
    return col


def _frame_conf(text=b'mon', port=1):
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    frame = AX25Frame()
    frame.decode_ax25frame(ui_frame_bytes('MD1ABC', 'MD2XYZ', text))
    conf = dict(frame.get_frame_conf())
    conf.update(tx=False, port=port)
    return conf


class TestCollectorMarks(unittest.TestCase):
    def test_events_mark_what_to_read(self):
        col = _collector()
        col.handle('qso_new', {'ch_id': 3, 'seq': 7})
        col.handle('mon_new', {'seq': 2})
        self.assertEqual((col.qso_pending, col.mon_pending), ({3}, True))
        col.handle('qso_new', {'ch_id': None, 'seq': 1})
        self.assertTrue(col.streams_lost)

    def test_resync_reads_every_stream_again(self):
        col = _collector()
        col._call = mock.Mock()
        with self.assertLogs('PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 4})
        self.assertTrue(col.streams_lost and col.mon_pending)


class TestMonitorStream(unittest.TestCase):
    def setUp(self):
        self.client = CoreRowsClient(dict)
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=_collector())
        self.reader = StreamReader(self.gui)

    def test_first_read_switches_on_then_only_on_mon_new(self):
        st = streams(self.client.core)
        st.feed_monitor(_frame_conf())                      # off: the core keeps nothing
        self.assertEqual(self.reader.monitor_confs(), [])
        self.assertTrue(st.mon_on)
        st.feed_monitor(_frame_conf(b'eins'))
        st.feed_monitor(_frame_conf(b'zwei', port=2))
        n = len(self.client.queries)
        self.assertEqual(self.reader.monitor_confs(), [])  # no mon_new yet: no query
        self.assertEqual(len(self.client.queries), n)
        self.gui.ui_collector.handle('mon_new', {'seq': 2})
        got = self.reader.monitor_confs()
        self.assertEqual([(c['from_call_str'], c['payload'], c['port']) for c in got],
                         [('MD1ABC', b'eins', 1), ('MD1ABC', b'zwei', 2)])
        self.assertFalse(self.gui.ui_collector.mon_pending)
        self.gui.ui_collector.handle('mon_new', {'seq': 2})
        self.assertEqual(self.reader.monitor_confs(), [])  # nothing after seq 2

    def test_refused_query_tries_again(self):
        self.reader.monitor_confs()
        streams(self.client.core).feed_monitor(_frame_conf(b'x'))
        self.gui.ui_collector.mon_pending = True
        with mock.patch.object(self.client, 'query', return_value=None):
            self.assertEqual(self.reader.monitor_confs(), [])
        self.assertTrue(self.gui.ui_collector.mon_pending)
        self.assertEqual([c['payload'] for c in self.reader.monitor_confs()], [b'x'])

    def test_more_pages_and_dropped(self):
        pages = [{'seq': 2, 'entries': [{'raw': ''}], 'dropped': 0, 'more': True},
                 {'seq': 3, 'entries': [{'raw': ''}], 'dropped': 5, 'more': False}]
        # A12 (GUI-2-178): the monitor's ring losses are a monitor line (mon_lost), logged as info, no warning
        with mock.patch.object(self.client, 'query', side_effect=pages), self.assertLogs('PoPT', 'INFO'):
            self.assertEqual(self.reader.monitor_confs(), [])          # not decodable: left out
        self.assertEqual(self.reader.mon_seq, 3)
        self.assertEqual(self.reader.mon_lost, 5)

    def test_tasker_reads_the_stream(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        code = GuiTasker._monitor_task.__code__
        self.assertIn("ui_streams", code.co_consts + code.co_names)


class TestQsoStream(unittest.TestCase):
    def setUp(self):
        self.conns = {2: _Conn(2, encoding='CP437'), 3: _Conn(3, my_call='MD3XYZ-2', uid='U-3')}
        self.client = CoreRowsClient(lambda: self.conns)
        self.col = _collector()
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        self.reader = StreamReader(self.gui)

    def write(self, ch, *items):
        for item in items:
            self.conns[ch].rx_tx_buf_guiData.buffer_write(item)

    def test_first_read_takes_every_busy_channel(self):
        self.write(2, ('RX', b'hallo\r'))
        got = self.reader.qso_entries()
        self.assertEqual([(e['dir'], e['raw']) for e in got[2]], [('RX', b'hallo\r'.hex())])
        self.assertNotIn(3, got)
        self.assertTrue(self.conns[2].rx_tx_buf_guiData.is_empty)        # the core drains it now

    def test_then_only_channels_with_qso_new(self):
        self.reader.qso_entries()
        self.write(2, ('TX', b'a'))
        self.write(3, ('SYS', 'Connected'))
        streams(self.client.core).pump_qso(self.client.core)            # the core's round
        n = len(self.client.queries)
        self.assertEqual(self.reader.qso_entries(), {})                 # no qso_new: no query
        self.assertEqual(len(self.client.queries), n)
        self.col.handle('qso_new', {'ch_id': 3, 'seq': 1})
        got = self.reader.qso_entries()
        self.assertEqual(list(got), [3])
        self.assertEqual(got[3][0]['text'], 'Connected')

    def test_held_channel_stays_pending(self):
        self.reader.qso_entries()
        self.write(2, ('RX', b'x'))
        streams(self.client.core).pump_qso(self.client.core)
        self.col.handle('qso_new', {'ch_id': 2, 'seq': 1})
        self.assertEqual(self.reader.qso_entries(hold={2}), {})
        self.assertEqual(self.col.qso_pending, {2})
        self.assertEqual([e['raw'] for e in self.reader.qso_entries()[2]], [b'x'.hex()])


class TestQsoWindow(unittest.TestCase):
    """ QsoFrame.update_qso_win over the stream: the lines reach the spooler with a ConnView of their station """

    def setUp(self):
        from gui.guiMain.frames import guiMain_QsoFrame as qf
        self.qf = qf
        self.conns = {2: _Conn(2, encoding='CP437'), 5: _Conn(5, my_call='MD5XYZ-1', uid='U-5', incoming=True)}
        root = SimpleNamespace(ui_client=CoreRowsClient(lambda: self.conns), ch_status_update=mock.Mock())
        root.ui_streams = StreamReader(root)
        self.root = root
        frame = qf.QsoFrame.__new__(qf.QsoFrame)
        frame._gui_root, frame._conn_views = root, {}
        frame._popt_handler = SimpleNamespace()                         # channel 0: nothing to drain here
        self.got = []
        frame._update_qso_rx = lambda conn, data: self.got.append(('rx', conn, data))
        frame._update_qso_tx = lambda conn, data: self.got.append(('tx', conn, data))
        frame.sysMsg_to_qso_task = lambda arg: self.got.append(('sys', arg))
        frame._PRPstatus_to_qso_task = lambda data, ch, tag: self.got.append(('prp', data, ch, tag))
        self.frame = frame

    def tick(self):
        with mock.patch.object(self.qf, 'boxmail_feed') as box:
            ret = self.qf.QsoFrame.update_qso_win(self.frame)
        return ret, box

    def test_lines_with_the_station_data(self):
        from cfg.constant import TAG_QSO_PRP_STATUS_RX
        self.conns[2].rx_tx_buf_guiData.buffer_write(('RX', b'\x81ber\r'))
        self.conns[2].rx_tx_buf_guiData.buffer_write(('TX', b'ok\r'))
        self.conns[5].rx_tx_buf_guiData.buffer_write(('SYS', '*** Connected'))
        self.conns[5].rx_tx_buf_guiData.buffer_write((TAG_QSO_PRP_STATUS_RX, 'PRP'))
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            ret, box = self.tick()
        self.assertTrue(ret)
        self.root.ch_status_update.assert_called_once_with()
        kinds = [g[0] for g in self.got]
        self.assertEqual(kinds, ['rx', 'tx', 'sys', 'prp'])
        rx_view = self.got[0][1]
        self.assertEqual((rx_view.ch_index, rx_view.uid, rx_view.my_call_str, rx_view.my_call, rx_view.to_call_str,
                          rx_view.user_db_ent.Encoding, rx_view.is_incoming_conn),
                         (2, 'U-1', 'MD1XYZ', 'MD1XYZ', 'MD2ABC', 'CP437', False))
        self.assertEqual(self.got[0][2], b'\x81ber\r')                    # bytes: the window decodes them
        self.assertIs(self.got[1][1], rx_view)                            # same connection: same view (ANSI)
        self.assertEqual(self.got[2][1][:2], ('*** Connected', 5))
        self.assertIsInstance(self.got[2][1][2], float)                  # A12: the time the core gave the line
        self.assertEqual(self.got[3][1:], ('PRP', 5, TAG_QSO_PRP_STATUS_RX))
        self.assertEqual([c[0][2] for c in box.call_args_list], ['RX', 'TX'])

    def test_new_connection_new_view(self):
        self.conns[2].rx_tx_buf_guiData.buffer_write(('RX', b'a'))
        self.tick()
        first = self.got[-1][1]
        self.conns[2] = _Conn(2, uid='U-9')
        self.conns[2].rx_tx_buf_guiData.buffer_write(('RX', b'b'))
        streams(self.root.ui_client.core).pump_qso(self.root.ui_client.core)     # the core's round
        self.tick()
        self.assertEqual(self.got[-1][2], b'b')
        self.assertIsNot(self.got[-1][1], first)
        self.assertIsNone(self.got[-1][1].user_db_ent)                    # no UserDB entry: UTF-8 in the window

    def test_view_after_the_connection_is_gone(self):
        view = self.qf.ConnView(4, 'U-4')
        self.assertTrue(view.is_incoming_conn)                            # unknown: box mail leaves it out
        view.fill({'my_call': 'MD1XYZ-3', 'to_call': 'MD2ABC', 'incoming': False}, {'userdb': None})
        view.fill(None, None)                                             # gone: the last data stays
        self.assertEqual((view.my_call, view.to_call_str, view.is_incoming_conn), ('MD1XYZ', 'MD2ABC', False))

    def test_file_transfer_holds_the_channel(self):
        self.tick()
        self.conns[2].ft_obj = SimpleNamespace(dir='TX')
        self.conns[2].rx_tx_buf_guiData.buffer_write(('RX', b'held'))
        streams(self.root.ui_client.core).pump_qso(self.root.ui_client.core)
        ret, _box = self.tick()
        self.assertTrue(ret)                                              # the status line goes on
        self.assertEqual(self.got, [])
        self.conns[2].ft_obj = None
        self.tick()
        self.assertEqual([g[2] for g in self.got], [b'held'])


if __name__ == '__main__':
    unittest.main()
