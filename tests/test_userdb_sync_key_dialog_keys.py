"""R65 GUI-2 (bug hunt 155): keyboard of the key dialogs of the sync window (gui/UserDB/guiUserDBsync.py): Esc
closes both, Enter closes the dialog that shows a new key, and neither puts the key into the clipboard or the X
selection on its own. Stand-ins from tests/test_userdb_sync_window.py; calls MD<n>xxx."""
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from unittest import mock

from tests.test_userdb_sync_window import FakePort, FakeRoot, KEY, frozen, _all


class KeyDialogKeysTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('1280x720')
        self.fake = FakeRoot(self.root)

    def open(self, port):
        from gui.UserDB.guiUserDBsync import open_sync_window
        win = open_sync_window(self.fake, 'MD2BBB', port=port)
        self.addCleanup(win.destroy_win)
        self.root.update()
        return win

    def entry(self, dlg):
        return [w for w in _all(dlg) if isinstance(w, tk.ttk.Entry)][0]

    def key(self, widget, seq):
        widget.focus_force()
        self.root.update()
        widget.event_generate(seq)
        self.root.update()

    def show_key(self, win, port):
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._btn['key_new'].invoke()
            port.answer(result=frozen({'key': KEY}))
            self.root.update()
        self.assertIsNotNone(win._key_dialog)
        return win._key_dialog

    def test_esc_closes_key_entry_without_sending(self):
        port = FakePort()
        win = self.open(port)
        win._btn['key_set'].invoke()
        self.root.update()
        entry = self.entry(win._key_dialog)
        entry.insert(0, KEY)
        self.key(entry, '<Escape>')
        self.assertIsNone(win._key_dialog)
        self.assertFalse([c for c in port.calls if c[0] == 'udbsync.key_set'])

    def test_shown_key_enter_and_esc_close(self):
        for seq in ('<Return>', '<KP_Enter>', '<Escape>'):
            port = FakePort(key_set=False)
            win = self.open(port)
            dlg = self.show_key(win, port)
            self.key(self.entry(dlg), seq)
            self.assertIsNone(win._key_dialog, seq)
            self.assertFalse(dlg.winfo_exists(), seq)
            win.destroy_win()                               # the next round opens a new window with its port
            self.root.update()

    def test_shown_key_not_in_clipboard_or_selection(self):
        self.root.clipboard_clear()
        self.root.clipboard_append('MD3XXX')
        port = FakePort(key_set=False)
        win = self.open(port)
        dlg = self.show_key(win, port)
        entry = self.entry(dlg)
        self.assertTrue(entry.selection_present())          # selected for an explicit copy
        self.assertEqual(str(entry.cget('exportselection')), '0')
        self.assertEqual(self.root.clipboard_get(), 'MD3XXX')
        try:
            primary = self.root.selection_get(selection='PRIMARY')
        except tk.TclError:
            primary = ''
        self.assertNotIn(KEY, primary)
        self.key(entry, '<Return>')
        self.assertEqual(self.root.clipboard_get(), 'MD3XXX')

    def test_key_entry_selection_not_exported(self):
        port = FakePort()
        win = self.open(port)
        win._btn['key_set'].invoke()
        self.root.update()
        self.assertEqual(str(self.entry(win._key_dialog).cget('exportselection')), '0')


if __name__ == '__main__':
    unittest.main()
