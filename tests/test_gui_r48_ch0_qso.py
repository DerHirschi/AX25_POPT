"""R48 (DEV-Core CORE>GUI-22, CORE-53): channel 0 is no channel.
1) QSO frame: a connection whose own call has no colour tag (e.g. the uplink of a local link) wrote two ERROR lines
   on every received frame ('_update_qso_rx: no Tagname'); now the channel's last tag ('NOCALL' at first) and one
   WARNING a minute.
2) Side tab 'Connects': get_all_connections(with_null=True) held only ONE connection on channel 0; every one of
   them gets a row now (ConnectionManager.all_connections).
Calls MD<n>xxx only. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace as NS

from log_assert import assert_no_logs


class TestTagCall(unittest.TestCase):
    def test_pick(self):
        from gui.guiMain.frames.guiMain_QsoFrame import pick_tag_call
        calls = ['MD1ABC', 'MD1ABC-2']
        self.assertEqual(pick_tag_call(calls, 'MD1ABC-2', 'MD1ABC', 'NOCALL'), ('MD1ABC-2', True))
        self.assertEqual(pick_tag_call(calls, 'MD1ABC-7', 'MD1ABC', 'NOCALL'), ('MD1ABC', True))
        self.assertEqual(pick_tag_call(calls, 'MD1NOD-5', 'MD1NOD', 'MD1ABC'), ('MD1ABC', False))
        self.assertEqual(pick_tag_call(calls, 'MD1NOD-5', 'MD1NOD', ''), ('NOCALL', False))

    def test_unknown_call_one_warning_no_error(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        frame = NS(_all_tag_calls=['MD1ABC'])
        ch_var = NS(last_tag_name='NOCALL')
        conn = NS(ch_index=0)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(20):
                self.assertEqual(QsoFrame._tag_call(frame, conn, ch_var, 'MD1NOD-9', 'MD1NOD'), 'NOCALL')
        self.assertEqual(len(logs.records), 1, logs.output)
        self.assertEqual(logs.records[0].levelno, logging.WARNING)
        self.assertEqual(ch_var.last_tag_name, 'NOCALL')

    def test_known_call_quiet_and_remembered(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        frame = NS(_all_tag_calls=['MD1ABC'])
        ch_var = NS(last_tag_name='NOCALL')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(QsoFrame._tag_call(frame, NS(ch_index=3), ch_var, 'MD1ABC-1', 'MD1ABC'), 'MD1ABC')
        self.assertEqual(ch_var.last_tag_name, 'MD1ABC')


class _Conn(NS):
    pass


class TestConnectionRows(unittest.TestCase):
    def test_every_channel_0_connection(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import connection_rows
        up1, up2, user = _Conn(ch_index=0), _Conn(ch_index=0), _Conn(ch_index=2)
        ph = NS(connection_manager=NS(all_connections=lambda: [up1, user, up2]),
                get_all_connections=lambda with_null=False: {0: up1, 2: user})
        rows = connection_rows(ph)
        self.assertEqual(len(rows), 3)
        self.assertEqual([c for _k, c in rows][-1], user)              # channel 0 first, then by channel
        self.assertEqual({id(c) for _k, c in rows[:2]}, {id(up1), id(up2)})
        self.assertEqual(rows[-1][0], 2)                                # a user channel keeps its key
        self.assertEqual(len({k for k, _c in rows}), 3)                 # one tree row each

    def test_older_core_falls_back(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import connection_rows
        a, b = _Conn(ch_index=0), _Conn(ch_index=1)
        ph = NS(connection_manager=NS(), get_all_connections=lambda with_null=False: {1: b, 0: a})
        self.assertEqual(connection_rows(ph), [(0, a), (1, b)])


if __name__ == '__main__':
    unittest.main()
