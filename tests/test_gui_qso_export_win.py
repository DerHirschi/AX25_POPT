import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G8b: QSO export dialog - options, selection, file content, registration in the toplevel manager."""
import os
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_QsoExportWin as qw
from cfg.string_tab import STR_TABLE
from gui_fake_client import FakeUiClient


class _Root:
    def __init__(self, tk_root, text, channels=None):
        self.main_win = tk_root
        self.toplevel_manager = SimpleNamespace(qso_export_win=None)
        self.channel_index = 1
        self.qso_txt = tk.Text(tk_root)
        self.qso_txt.insert('1.0', text)
        self.ui_client = FakeUiClient(channels or {})        # Fern-GUI S2: the channel row from the core


class TestQsoExportWin(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.root = _Root(self.tk, 'Grüße\n' + 'x' * 100 + '\nend\n',
                          {1: {'my_call': 'MD1XYZ', 'to_call': 'MD2ABC'}})

    def tearDown(self):
        self.tk.destroy()

    def test_whole_text_with_header(self):
        win = qw.QsoExportWin(self.root)
        self.assertIs(self.root.toplevel_manager.qso_export_win, win)
        self.assertFalse(win._sel_var.get())                         # no selection: whole text
        data = win.build_bytes().decode('cp437').split('\r\n')
        self.assertTrue(data[0].startswith('PoPT QSO  '))
        self.assertIn('MD1XYZ > MD2ABC', data[0])
        self.assertEqual(len(data[0]), 80)
        self.assertEqual(data[2:6], ['Grüße', 'x' * 80, 'x' * 20, 'end'])

    def test_selection_ascii_no_header(self):
        self.root.qso_txt.tag_add(tk.SEL, '1.0', '1.end')
        win = qw.QsoExportWin(self.root)
        self.assertTrue(win._sel_var.get())
        win._header_var.set(False)
        win._codec_var.set('ascii')
        self.assertEqual(win.build_bytes(), b'Gruesse\r\n')

    def test_save_writes_file_and_closes(self):
        win = qw.QsoExportWin(self.root)
        win._lines_var.set('abc')                                    # invalid: default page length
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'qso.txt')
            with mock.patch.object(qw.filedialog, 'asksaveasfilename', return_value=path):
                win._save()
            with open(path, 'rb') as f:
                self.assertEqual(f.read()[:8], b'PoPT QSO')
        self.assertIsNone(self.root.toplevel_manager.qso_export_win)

    def test_cancel_in_file_dialog_keeps_window(self):
        win = qw.QsoExportWin(self.root)
        with mock.patch.object(qw.filedialog, 'asksaveasfilename', return_value=''):
            win._save()
        self.assertIs(self.root.toplevel_manager.qso_export_win, win)

    def test_strings(self):
        for key in ('qexp_menu', 'qexp_title', 'qexp_codec', 'qexp_lines', 'qexp_lines_hint', 'qexp_header',
                    'qexp_selection', 'qexp_ok', 'qexp_cancel', 'qexp_page', 'qexp_channel', 'qexp_error'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        self.assertIn('{}', STR_TABLE['qexp_error'][3])


if __name__ == '__main__':
    unittest.main()
