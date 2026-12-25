"""
R47 PRIO 28 (KOORDINATION>GUI-141): review of more old windows, the small fixes.

    - APRS monitor: the text keeps the newest APRS_MON_MAX_LINES lines (grew forever)
    - APRS new message: Enter in the text is a new line, it does not send (Ctrl+Enter / Enter in To sends)
    - APRS WX: a delete job no longer drops the timer id of a running CSV export; no delete in the row menu (N5)
    - Pipe window: stored baud rate (int) is shown, not 115200; half typed port id; own call kept on port change;
      a new pipe on a connection gets the call and port of the connection
    - Converse window: the selection stays on the same row (filter/ban rows share their first cell);
      one failing refresh does not stop the refresh for good
    - Locator: typed coordinates that are no number give 0.0 instead of a ValueError
Example calls MD<n>xxx only.
"""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import test_aprs_send_result as _send_result
import test_aprs_wx_window as _wx_window


def _root_or_skip(case):
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        case.skipTest(f'no display: {ex}')
    root.withdraw()
    case.addCleanup(root.destroy)
    return root


class TestAprsMonText(unittest.TestCase):
    def test_trim_keeps_newest_lines(self):
        from gui.aprs.guiAPRS_Monitor import guiAPRSmon as mon
        root = _root_or_skip(self)
        txt = tk.Text(root)
        for n in range(1, 31):
            txt.insert(tk.END, f'line {n}\n')
        mon.trim_text_lines(txt, 10)
        lines = txt.get('1.0', 'end-1c').splitlines()
        self.assertLessEqual(len(lines), 10)
        self.assertEqual(lines[-1], 'line 30')
        mon.trim_text_lines(txt, 10)                     # nothing more to cut
        self.assertEqual(txt.get('1.0', 'end-1c').splitlines(), lines)

    def test_monitor_task_trims(self):
        import inspect
        from gui.aprs.guiAPRS_Monitor import guiAPRSmon as mon
        # R58: the texts come from aprs.mon_text, the window trims where it inserts them
        self.assertIn('trim_text_lines(self.text_widget)', inspect.getsource(mon.AISmonitor._insert_mon_text))


class TestNewMessageEnter(_send_result.TestNewMessageWindow):
    def test_enter_in_text_does_not_send(self):
        win = self._win('MD1ABC')
        self.assertEqual(win.bind('<Return>'), '', 'Enter on the whole window sends while typing the text')
        self.assertEqual(win._msg_entry.bind('<Return>'), '')
        self.assertTrue(win._msg_entry.bind('<Control-Return>'))
        self.assertEqual(win._send_on_ctrl_return(), 'break')
        self.assertEqual(len(self.sent), 1)


for _name in [n for n in dir(_send_result.TestNewMessageWindow) if n.startswith('test_')]:
    setattr(TestNewMessageEnter, _name, None)        # the inherited tests run in their own module


class TestWxR47(_wx_window.TestWXWindow):
    def test_delete_job_keeps_csv_timer(self):
        csv_id = self.win.after(600000, lambda: None)       # stands for the wait timer of a running CSV export
        self.win._wait_ids.add(csv_id)
        done = []
        # Fern-GUI S2 (3c8dfca67): the delete is a core command, its job_done reloads the list
        with mock.patch.object(self.win, 'refresh_list', side_effect=lambda force=False: done.append(1)), \
                mock.patch('gui.aprs.guiAPRS_wx_win.aprs_ui.call_then',
                           side_effect=lambda win, name, fnc, **args: fnc(True, '') or 1):
            self.win._run_delete('aprs.wx_delete_call', call='MD5WX')
            self.assertTrue(self.pump(lambda: bool(done)))
        self.assertIn(csv_id, self.win._wait_ids, 'the CSV export timer was dropped; close cannot cancel it')
        self.win.after_cancel(csv_id)

    def test_no_delete_in_row_menu(self):
        entries = self.win.tree.menu._entries
        labels = [e[1] for e in entries if e and e[0] == 'action']
        from gui.aprs.guiAPRS_wx_win import _tr
        self.assertNotIn(_tr('aprs_wx_m_delete'), labels)
        self.assertTrue(hasattr(self.win, '_delete_selected_station'))


for _name in [n for n in dir(_wx_window.TestWXWindow) if n.startswith('test_')]:
    setattr(TestWxR47, _name, None)


class TestPipeHelpers(unittest.TestCase):
    def test_baud_shown(self):
        from gui.settings.guiPipeToolSettings import baud_shown
        rates = ['1200', '9600', '115200']
        self.assertEqual(baud_shown(9600, rates), '9600')
        self.assertEqual(baud_shown('9600', rates), '9600')
        self.assertEqual(baud_shown(250000, rates), '250000')
        self.assertEqual(baud_shown(None, rates), '115200')

    def test_pick_own_call(self):
        from gui.settings.guiPipeToolSettings import pick_own_call
        calls = ['MD1AAA', 'MD1BBB']
        self.assertEqual(pick_own_call('MD1BBB', 'MD1AAA', calls), 'MD1BBB')    # the user's pick stays
        self.assertEqual(pick_own_call('MD9XXX', 'MD1BBB', calls), 'MD1BBB')
        self.assertEqual(pick_own_call('', '', calls), 'MD1AAA')                  # new pipe: first call
        self.assertEqual(pick_own_call('MD1CCC', '', []), 'MD1CCC')
        self.assertEqual(pick_own_call('MD1DEF', 'MD1DEF', calls), 'MD1DEF')    # stored call off the port stays
        self.assertEqual(pick_own_call('MD1BBB', 'MD1DEF', ['MD1AAA']), 'MD1DEF')

    def test_conn_defaults(self):
        from gui.settings.guiPipeToolSettings import conn_pipe_defaults
        row = {'ch_id': 3, 'my_call': 'MD1ABC-5', 'port_id': 2, 'pipe': False}      # pipe.of (Fern-S2 I)
        self.assertEqual(conn_pipe_defaults(row), {'pipe_parm_own_call': 'MD1ABC-5', 'pipe_parm_port': 2})
        self.assertEqual(conn_pipe_defaults(None), {})
        self.assertEqual(conn_pipe_defaults({'my_call': '', 'port_id': None}), {})

    def test_half_typed_port_id(self):
        from gui.settings import guiPipeToolSettings as pt
        tab = pt.PipeTab.__new__(pt.PipeTab)
        tab.port_var = SimpleNamespace(get=lambda: '-')
        tab.call_var = SimpleNamespace(get=lambda: 'MD1AAA', set=mock.Mock())
        tab._call_ent = SimpleNamespace(config=mock.Mock())
        tab._chk_port_id()                                   # no ValueError
        tab.call_var.set.assert_not_called()


class TestConverseSelection(unittest.TestCase):
    def test_rows_to_select(self):
        from gui.converse_win.window import rows_to_select
        rows = [('Word', 'foo'), ('Word', 'bar')]
        self.assertEqual(rows_to_select([('Word', 'foo')], rows), {0})
        self.assertEqual(rows_to_select([('Word', 'gone')], rows), set())    # not unique: no guess
        self.assertEqual(rows_to_select([('MD1ABC', '5')], [('MD1ABC', '7'), ('MD1XYZ', '5')]), {0})
        self.assertEqual(rows_to_select([], rows), set())

    def test_refresh_goes_on_after_error(self):
        from gui.converse_win import window as cw
        win = SimpleNamespace(_after_id=None, _closed=False, _data=None,
                              _poller=SimpleNamespace(get=lambda: {}), after=mock.Mock(return_value='a1'),
                              _refresh=None)
        win._show = mock.Mock(side_effect=KeyError('lines_rx'))
        with mock.patch.object(cw, 'logger'):
            cw.ConverseWin._refresh(win)
        self.assertEqual(win._after_id, 'a1', 'one bad snapshot stopped the refresh for good')


class TestLocatorInput(unittest.TestCase):
    def test_parse_coord(self):
        from gui.guiLocatorCalc import parse_coord
        self.assertEqual(parse_coord('52.5', 90), 52.5)
        self.assertEqual(parse_coord('-13,4', 180), -13.4)
        for bad in ('1.2.3', '--5', '1-2', '', 'abc', '95', 'nan', 'inf'):
            self.assertEqual(parse_coord(bad, 90), 0.0, bad)


if __name__ == '__main__':
    unittest.main()
