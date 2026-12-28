"""
P151 (TESTWACHE>KOORDINATION-251, berichte/P151_KANAL_THREADS.md): data of one channel must not reach another.
- Fund 1: the twin repair keeps the connection that came first on the channel (time_start), whatever its port or
  kind, and logs both uids and start times (tests/test_tw_chan_twin_p151 of the Testwache: red -> green).
- Fund 3: chan.send / chan.disconnect take the uid the GUI meant; another connection on the channel by now is
  refused with the reason and one WARNING - never sent to, never ended. Without uid as before.
- Fund 2: a QSO line carries the channel it was written on; pump_qso files it there after a move (WARNING).
- Fund 4: conn_gen tells two connection objects of one uid apart (reconnect); channels snapshot, QSO entries and
  chan.send / chan.disconnect carry it.
- Fund 5: "*** Disconnected" carries uid and gen; WARNING when the channel holds another connection already.
Harness of test_ui_port_s2_order3 / test_core_ch0_twins_r48; calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest
from datetime import datetime, timedelta

from test_core_ch0_twins_r48 import _Conn, _manager
from test_ui_port_s2_order3 import TestMainWindowCommands

from core.ui_port.commands import CONN_CHANGED

T0 = datetime(2026, 12, 28, 8, 0)


def conn(ch, minutes, uid, port_id=None):
    c = _Conn(ch)
    c.time_start = T0 + timedelta(minutes=minutes) if minutes is not None else None
    c.uid = uid
    if port_id is not None:
        c.port_id = port_id
    return c


class TwinRepair(unittest.TestCase):
    def test_older_keeps_its_channel_and_both_are_logged(self):
        old, new = conn(3, 0, 'MD2AAA:MD1XYZ', 2), conn(3, 30, 'MD3BBB:MD1XYZ', 1)
        cm, _p = _manager({1: {'new': new}, 2: {'old': old}})
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(cm.repair_channel_twins(), 1)
        self.assertEqual(old.ch_index, 3)
        self.assertNotEqual(new.ch_index, 3)
        line = logs.output[0]
        self.assertIn('moved MD3BBB:MD1XYZ since 08:30:00', line)
        self.assertIn('kept MD2AAA:MD1XYZ since 08:00:00', line)
        self.assertIn('MD3BBB:MD1XYZ on Port 1', line)

    def test_three_on_one_channel(self):
        a, b, c = conn(4, 20, 'A'), conn(4, 0, 'B'), conn(4, 10, 'C')
        cm, _p = _manager({1: {'a': a}, 2: {'b': b}}, l4={'L4-1': c})
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(cm.repair_channel_twins(), 2)
        self.assertEqual(b.ch_index, 4)
        self.assertEqual(len({a.ch_index, b.ch_index, c.ch_index}), 3)

    def test_without_start_time_counts_as_newest(self):
        old, unknown = conn(5, 0, 'OLD'), conn(5, None, 'NEW')
        cm, _p = _manager({1: {'u': unknown}, 2: {'o': old}})
        with self.assertLogs('PoPT', 'WARNING') as logs:
            cm.repair_channel_twins()
        self.assertEqual(old.ch_index, 5)
        self.assertIn('NEW since ?', logs.output[0])


class ChanUid(TestMainWindowCommands):
    def setUp(self):
        from cfg.log_helpers import _THROTTLE
        _THROTTLE.reset()               # the refusal line is throttled per command and channel
        super().setUp()
        self.conn.uid = 'MD2ABC:MD1XYZ'

    def test_send_with_the_right_uid(self):
        self.ok(self.client, 'chan.send', ch_id=3, text='hallo', uid='MD2ABC:MD1XYZ')
        self.assertEqual(len(self.conn.sent), 1)
        self.ok(self.client, 'chan.send', ch_id=3, text='ohne uid')      # without uid: as before
        self.assertEqual(len(self.conn.sent), 2)

    def test_send_to_another_connection_refused(self):
        with self.assertLogs('PoPT', 'WARNING') as logs:
            error = self.failed(self.client, 'chan.send', ch_id=3, text='fuer A', uid='MD5OLD:MD1XYZ')
        self.assertIn(CONN_CHANGED, error)
        self.assertEqual(self.conn.sent, [])
        self.assertTrue(any('chan.send for channel 3 refused' in line and 'MD5OLD:MD1XYZ' in line
                            for line in logs.output))

    def test_disconnect_of_another_connection_refused(self):
        self.conn.conn_disco = lambda: self.fail('the newer connection was ended')
        with self.assertLogs('PoPT', 'WARNING'):
            error = self.failed(self.client, 'chan.disconnect', ch_id=3, uid='MD5OLD:MD1XYZ')
        self.assertIn(CONN_CHANGED, error)

    def test_disconnect_with_the_right_uid(self):
        ended = []
        self.conn.conn_disco = lambda: ended.append(1)
        self.ok(self.client, 'chan.disconnect', ch_id=3, uid='MD2ABC:MD1XYZ')
        self.assertEqual(ended, [1])


    def test_gen_of_a_reconnect_refused(self):
        from core.ui_port.conn_gen import gen
        mine = gen(self.conn)
        self.ok(self.client, 'chan.send', ch_id=3, text='x', uid='MD2ABC:MD1XYZ', gen=mine)
        with self.assertLogs('PoPT', 'WARNING'):
            error = self.failed(self.client, 'chan.send', ch_id=3, text='y', uid='MD2ABC:MD1XYZ', gen=mine + 1000)
        self.assertIn(CONN_CHANGED, error)
        self.assertEqual(len(self.conn.sent), 1)


class _Buf:
    def __init__(self, items=()):
        self.items = list(items)

    @property
    def is_empty(self):
        return not self.items

    def buffer_read_all(self):
        out, self.items = self.items, []
        return out


class Pump(unittest.TestCase):
    def stream(self, conns):
        from types import SimpleNamespace
        from core.ui_port.streams import Streams
        core = SimpleNamespace(get_all_connections=lambda: dict(conns))
        st = Streams()
        st.qso_on = True
        return core, st

    def lines(self, st, ch):
        return [e.get('text') for e in st.qso_ring(ch).read(0)['entries']]

    def test_lines_stay_on_the_channel_they_were_written_on(self):
        c = conn(11, 0, 'MD2AAA:MD1XYZ')
        c.rx_tx_buf_guiData = _Buf([('SYS', 'on 1', 1), ('SYS', 'on 1 too', 1), ('SYS', 'on 11', 11),
                                    ('SYS', 'old form')])
        core, st = self.stream({11: c})
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(st.pump_qso(core), 4)
        self.assertEqual(self.lines(st, 1), ['on 1', 'on 1 too'])
        self.assertEqual(self.lines(st, 11), ['on 11', 'old form'])
        self.assertTrue(any('written on channel 1' in line for line in logs.output))

    def test_entries_carry_the_gen(self):
        from core.ui_port.conn_gen import gen
        a, b = conn(2, 0, 'MD2AAA:MD1XYZ'), conn(2, 5, 'MD2AAA:MD1XYZ')     # a reconnect: same uid
        self.assertNotEqual(gen(a), gen(b))
        self.assertEqual(gen(a), gen(a))
        a.rx_tx_buf_guiData = _Buf([('RX', b'x', 2)])
        core, st = self.stream({2: a})
        st.pump_qso(core)
        self.assertEqual(st.qso_ring(2).read(0)['entries'][0]['gen'], gen(a))
        self.assertEqual(gen(None), 0)


class Disconnected(unittest.TestCase):
    def test_sysmsg_with_uid_and_warning(self):
        from unittest import mock
        from core.ui_port.conn_gen import gen
        old, new = conn(3, 0, 'MD2AAA:MD1XYZ', 1), conn(3, 5, 'MD3BBB:MD1XYZ', 1)
        old.to_call_str, old.my_call_str = 'MD2AAA', 'MD1XYZ'
        cm, _p = _manager({1: {'new': new}})
        events = mock.Mock()
        cm._popt_handler.ui_events = events
        cm._ch_pending = {}
        cm._ch_lock = __import__('threading').RLock()
        cm._gui = lambda: None
        cm.update_conn_history = lambda *a, **k: None
        with mock.patch('core.connection_manager.forget_path'), self.assertLogs('PoPT', 'WARNING') as logs:
            try:
                cm.end_connection(old)
            except Exception:       # noqa: BLE001  the rest of end_connection needs more of the core
                pass
        sys_calls = [c for c in events.publish.call_args_list if c[0][0] == 'sysmsg']
        self.assertTrue(sys_calls)
        self.assertEqual((sys_calls[0][1]['uid'], sys_calls[0][1]['gen']), ('MD2AAA:MD1XYZ', gen(old)))
        self.assertTrue(any('holds MD3BBB:MD1XYZ already' in line for line in logs.output))


del TestMainWindowCommands      # not run twice

if __name__ == '__main__':
    unittest.main()
