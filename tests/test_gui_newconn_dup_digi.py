import cli  # noqa: F401  (import order: avoids circular imports)
""" R41 3a (DEV-AX25 refuses an outgoing path with the same digi twice): the connect dialog says so clearly and stays
open; before, the refused connect came back as 'Busy. No free SSID available.'. No display needed. """
import inspect
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_mon import STR_TABLE_MON
from gui import guiNewConnWin as ncw


class TestDupDigi(unittest.TestCase):
    def setUp(self):
        self.qso = []
        self.win = ncw.NewConnWin.__new__(ncw.NewConnWin)
        self.win._main = SimpleNamespace(sysMsg_to_qso=lambda text, ch: self.qso.append((text, ch)))

    def test_same_digi_twice_refused_with_a_message(self):
        with mock.patch.object(ncw.messagebox, 'showerror') as box:
            self.assertTrue(self.win._refuse_dup_digi(['MD9DIG', 'md9dig-0'], 3))
        self.assertEqual(box.call_count, 1)
        self.assertIn('MD9DIG', box.call_args[0][1])
        self.assertEqual(self.qso[0][1], 3)
        self.assertIn('MD9DIG', self.qso[0][0])

    def test_other_ssid_is_another_station(self):
        with mock.patch.object(ncw.messagebox, 'showerror') as box:
            self.assertFalse(self.win._refuse_dup_digi(['MD9DIG', 'MD9DIG-1'], 1))
            self.assertFalse(self.win._refuse_dup_digi([], 1))
        box.assert_not_called()
        self.assertEqual(self.qso, [])

    def test_checked_before_the_connect(self):
        src = inspect.getsource(ncw.NewConnWin._process_new_conn_win)
        self.assertLess(src.index('self._refuse_dup_digi(via_calls, ch_id)'), src.index('new_outgoing_connection('))

    def test_text_in_all_languages(self):
        texts = STR_TABLE_MON['gtab_newcon_dup_digi']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertEqual(text.count('{}'), 1)


if __name__ == '__main__':
    unittest.main()
