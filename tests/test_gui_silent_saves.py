""" Cleanup hunt r42 (CLEANUP>GUI-9): saving must not fail without a word (no Tk window needed). """
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from gui import guiMsgBoxes as mb
from gui.settings import guiStationSettings as gs


class TestSaveFileDialog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_umlauts_and_emoji_are_written_as_utf8(self):
        path = os.path.join(self.dir, 'qso.txt')
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=path):
            self.assertIs(mb.save_file_dialog('Grüße 73 \U0001F4E1\n'), True)
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'Grüße 73 \U0001F4E1\n')

    def test_failure_is_shown(self):
        path = os.path.join(self.dir, 'missing', 'qso.txt')
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=path), \
                mock.patch.object(mb.messagebox, 'showerror') as err:
            self.assertIs(mb.save_file_dialog('x'), False)
        err.assert_called_once()

    def test_cancel(self):
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=''):
            self.assertIs(mb.save_file_dialog('x'), DeprecationWarning)


class TestStationTextFolder(unittest.TestCase):
    def test_new_station_gets_its_folder(self):
        tmp = tempfile.mkdtemp()
        try:
            fake = SimpleNamespace(_stat_call='MD1NEW')
            with mock.patch.object(gs, 'CFG_data_path', tmp + '/'), mock.patch.object(gs, 'CFG_usertxt_path', 'u/'):
                gs.StatSetTab._save_to_file(fake, 'ctext.txt', 'Hallo')
            with open(os.path.join(tmp, 'u', 'MD1NEW', 'ctext.txt')) as f:
                self.assertEqual(f.read(), 'Hallo')
            fake._stat_call = '../EVIL'                      # no safe folder name: nothing is created
            with mock.patch.object(gs, 'CFG_data_path', tmp + '/'), mock.patch.object(gs, 'CFG_usertxt_path', 'u/'):
                gs.StatSetTab._save_to_file(fake, 'ctext.txt', 'x')
            self.assertFalse(os.path.exists(os.path.join(tmp, 'EVIL')))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
