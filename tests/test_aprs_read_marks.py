"""R58 (KOORDINATION>APRS-56 c): the read marks of the APRS messages live in the core
(ax25aprs/aprs_read_marks.READ_MARKS); the message window and the side tab read them with aprs.read_marks and
set one with aprs.read_mark (gui/aprs/aprs_read_marks.CoreReadMarks). Calls MD<n>xxx only."""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25aprs import aprs_read_marks
from ax25aprs.aprs_msg_side import ReadMarks


class TestPlain(unittest.TestCase):
    def test_roundtrip(self):
        marks = ReadMarks(since=100.0)
        marks.mark(('MD9OWN', 'MD1AAA'), 500.0)
        back = ReadMarks.from_plain(marks.to_plain())
        self.assertEqual((back.since, back.until(('MD9OWN', 'MD1AAA'))), (100.0, 500.0))
        self.assertEqual(back.until(('MD9OWN', 'MD2BBB')), 100.0)

    def test_broken_entries_left_out(self):
        back = ReadMarks.from_plain({'since': 'x', 'until': [['MD9OWN'], ['MD9OWN', 'MD1AAA', 'y'],
                                                             ['MD9OWN', 'MD2BBB', 7.0]]})
        self.assertEqual((back.since, back.until(('MD9OWN', 'MD2BBB'))), (0.0, 7.0))
        self.assertEqual(ReadMarks.from_plain(None).since, 0.0)


class TestFacade(unittest.TestCase):
    def setUp(self):
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.core_marks = ReadMarks(since=50.0)
        patch = mock.patch.object(aprs_read_marks, 'READ_MARKS', self.core_marks)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = AprsUiClient(aprs_core(object()))
        self.gui = aprs_gui(self.client)
        self.win = SimpleNamespace(_root_win=self.gui)

    def test_registered(self):
        from core.ui_port import COMMANDS, QUERIES
        self.assertEqual((QUERIES['aprs.read_marks'].role, QUERIES['aprs.read_marks'].local_only),
                         ('operator', True))
        self.assertEqual((COMMANDS['aprs.read_mark'].role, COMMANDS['aprs.read_mark'].local_only),
                         ('operator', True))

    def test_window_and_tab_share_the_core_marks(self):
        from gui.aprs.aprs_read_marks import CoreReadMarks
        window, tab = CoreReadMarks(self.win), CoreReadMarks(self.win)
        window.refresh()
        self.assertTrue(window.is_new(('MD9OWN', 'MD1AAA'), 60.0))
        window.mark(('MD9OWN', 'MD1AAA'), 70.0)
        self.assertEqual(self.client.calls[-1], ('aprs.read_mark', {'own': 'MD9OWN', 'peer': 'MD1AAA', 'ts': 70.0}))
        self.assertEqual(self.core_marks.until(('MD9OWN', 'MD1AAA')), 70.0)
        self.assertFalse(tab.refresh().is_new(('MD9OWN', 'MD1AAA'), 60.0))
        self.assertTrue(tab.is_new(('MD9OWN', 'MD1AAA'), 80.0))

    def test_own_mark_counts_before_the_core_has_it(self):
        from gui.aprs.aprs_read_marks import CoreReadMarks
        self.client.run_commands = False
        marks = CoreReadMarks(self.win)
        marks.mark(('MD9OWN', 'MD1AAA'), 70.0)
        self.assertEqual(marks.refresh().until(('MD9OWN', 'MD1AAA')), 70.0)
        self.assertEqual(self.core_marks.until(('MD9OWN', 'MD1AAA')), 50.0)

    def test_without_core_nothing_breaks(self):
        from gui.aprs.aprs_read_marks import CoreReadMarks
        marks = CoreReadMarks(SimpleNamespace(), clock=lambda: 1000.0)
        self.assertIs(marks.refresh(), marks)
        self.assertFalse(marks.is_new(('MD9OWN', 'MD1AAA'), 900.0))
        marks.mark(('MD9OWN', 'MD1AAA'))
        self.assertEqual(marks.until(('MD9OWN', 'MD1AAA')), 1000.0)

    def test_mark_needs_both_calls(self):
        from core.ui_port import COMMANDS
        with self.assertRaises(ValueError):
            COMMANDS['aprs.read_mark'].fnc(None, own='', peer='MD1AAA', ts=0.0)

    def test_mark_now(self):
        from core.ui_port import COMMANDS
        with mock.patch('ax25aprs.aprs_msg_side.time.time', return_value=900.0):
            COMMANDS['aprs.read_mark'].fnc(None, own='MD9OWN', peer='MD1AAA', ts=0.0)
        self.assertEqual(self.core_marks.until(('MD9OWN', 'MD1AAA')), 900.0)


if __name__ == '__main__':
    unittest.main()
