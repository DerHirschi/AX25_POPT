import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 88 stage 5 (KOORDINATION>GUI-201): the window 'Received files' (gui/msgcenter/files_win.py) - no cut
widget in any built-in theme and GUI language, normal and with 10 % wider fonts, at its start and at its minimum
size (user rule: no window scroll at 1280x720 / 1536x810); a ZIP's unpacked names below it; save as takes the
chosen row and suggests only the base name; over a network the hint shows and nothing can be saved or opened;
redrawn only on a new snapshot version; closing cancels a running download. Calls invented (MD<n>xxx)."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import LANG_IND
from tests.display_ok import display_ok

LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'


class FakeModel:
    """ the AttachModel's surface, with the longest texts the window shows """

    def __init__(self, local=True):
        self.is_local = local
        self.version = (1, 1)
        self.read = 0
        self.downloads = []
        self.folder_asked = 0

    def local(self):
        return self.is_local

    def versions(self):
        return self.version

    def files(self):
        self.read += 1
        return [{'file': 'logbook_station_2026_dezember_lang.adi', 'files': [], 'size': 512000,
                 'sender': 'MD2XYZ-15', 'receiver': 'MD1ABC-15', 'time': 1766750000.0,
                 'bids': ['MD2XYZ_123456'] * 9, 'repaired': True, 'unzip': 'refused: too many entries in the ZIP'},
                {'file': 'paket.zip', 'files': ['paket_zip/readme.txt', 'paket_zip/sub/karte.png'], 'size': 2000,
                 'sender': 'MD3OPS', 'receiver': 'MD1ABC', 'time': 1766740000.0, 'bids': ['MD3OPS_1'],
                 'repaired': False, 'unzip': 'ok'}]

    def pending(self):
        return [{'name': 'KARTE.PNG', 'sender': 'MD4QRP-15', 'receiver': 'MD1ABC', 'size': 70000, 'total': 255,
                 'found': 100, 'missing': list(range(2, 255, 2)), 'first': 1766700000.0, 'expires': None}]

    def download(self, row, name, target, on_progress=None, on_done=None):
        dl = SimpleNamespace(finished=False, cancelled=False)
        dl.cancel = lambda: setattr(dl, 'cancelled', True)
        self.downloads.append((row['file'], name, target, on_progress, on_done, dl))
        return dl

    def folder(self, done):
        self.folder_asked += 1
        done('')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestReceivedFilesWin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)
        cls.theme = cls.style.theme_use()

    @classmethod
    def tearDownClass(cls):
        cls.style.theme_use(cls.theme)
        cls.root.destroy()

    def win(self, model):
        from gui.msgcenter.files_win import ReceivedFilesWin
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(bbs_files_win=None),
                                   style=None)
        win = ReceivedFilesWin(root_win, model=model)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win.update()
        return win, root_win

    # ------------------------------------------------------------------ fit
    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.msgcenter.files_win import MIN_SIZE
        rows = []
        for theme in __import__('fit_themes').ready(self.style):      # TESTWACHE-174: all 6
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang):
                    for local in (True, False):
                        win, _root = self.win(FakeModel(local))
                        try:
                            win._files.selection_set(win._files.get_children()[0])
                            win._on_select()
                            win._status.configure(text=win._getTabStr('mc_files_saving').format(
                                'logbook_station_2026_dezember_lang.adi', '500.0 kB', '512.0 kB'))
                            for size in (None, MIN_SIZE):
                                if size:
                                    win.geometry(f'{size[0]}x{size[1]}')
                                for _ in range(3):
                                    win.update()
                                rows += [(theme, lang, local, size, r) for r in guiCL_fit.overflow(win)]
                        finally:
                            win.destroy_win()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_fits_the_small_screens(self):
        from gui.msgcenter.files_win import WIN_SIZE
        for screen in ((1280, 720), (1536, 810)):
            self.assertLessEqual(WIN_SIZE[0] + 60, screen[0])
            self.assertLessEqual(WIN_SIZE[1] + 90, screen[1])     # title bar, task bar

    # ------------------------------------------------------------------ behaviour
    def test_rows_and_unpacked_below(self):
        win, root = self.win(FakeModel())
        self.assertIs(root.toplevel_manager.bbs_files_win, win)
        tops = win._files.get_children()
        self.assertEqual(len(tops), 2)
        self.assertEqual([win._files.item(i, 'text') for i in win._files.get_children(tops[1])],
                         ['readme.txt', 'karte.png'])
        self.assertEqual(win._pend.item(win._pend.get_children()[0], 'values')[1],
                         win._getTabStr('mc_files_parts').format(100, 255))

    def test_save_takes_the_row_and_suggests_the_base_name(self):
        model = FakeModel()
        win, _root = self.win(model)
        zip_iid = win._files.get_children()[1]
        sub = win._files.get_children(zip_iid)[1]
        win._files.selection_set(sub)
        win._on_select()
        self.assertIn('!disabled', win._save_btn.state() or ('!disabled',))
        with patch('gui.msgcenter.files_win.filedialog.asksaveasfilename', return_value='/tmp/x/karte.png') as ask:
            win._on_save()
        self.assertEqual(ask.call_args.kwargs['initialfile'], 'karte.png')
        file, name, target = model.downloads[0][:3]
        self.assertEqual((file, name, target), ('paket.zip', 'paket_zip/sub/karte.png', '/tmp/x/karte.png'))
        self.assertIn('disabled', win._save_btn.state())          # one download at a time
        model.downloads[0][4](True, '')
        model.downloads[0][5].finished = True
        win._on_select()
        self.assertIn(win._getTabStr('mc_files_saved').format('karte.png'), win._status.cget('text'))

    def test_choice_kept_when_a_new_file_comes_first(self):
        model = FakeModel()
        win, _root = self.win(model)
        zip_iid = win._files.get_children()[1]
        win._files.selection_set(win._files.get_children(zip_iid)[0])
        files = model.files

        def with_a_new_one():
            return [{'file': 'neu.txt', 'files': [], 'size': 1, 'sender': 'MD5NEW', 'receiver': 'MD1ABC',
                     'time': 1766760000.0, 'bids': [], 'repaired': False, 'unzip': ''}] + files()
        model.files, model.version = with_a_new_one, (2, 1)
        win.refresh()
        self.assertEqual(win.selected()[1], 'paket_zip/readme.txt')

    def test_cancelled_dialog_no_download(self):
        model = FakeModel()
        win, _root = self.win(model)
        win._files.selection_set(win._files.get_children()[0])
        with patch('gui.msgcenter.files_win.filedialog.asksaveasfilename', return_value=''):
            win._on_save()
        self.assertEqual(model.downloads, [])

    def test_remote_hint_and_nothing_to_do(self):
        model = FakeModel(local=False)
        win, _root = self.win(model)
        self.assertTrue(win._hint.winfo_ismapped())
        self.assertIn('disabled', win._folder_btn.state())
        self.assertEqual(model.read, 0)                         # the facade is local only: not even asked
        self.assertIn('disabled', win._save_btn.state())

    def test_redrawn_only_on_a_new_version(self):
        model = FakeModel()
        win, _root = self.win(model)
        read = model.read
        win.refresh()
        self.assertEqual(model.read, read)
        model.version = (2, 1)
        win.refresh()
        self.assertEqual(model.read, read + 1)

    def test_close_cancels_the_download(self):
        model = FakeModel()
        win, root = self.win(model)
        win._files.selection_set(win._files.get_children()[0])
        with patch('gui.msgcenter.files_win.filedialog.asksaveasfilename', return_value='/tmp/x/a'):
            win._on_save()
        win.destroy_win()
        self.assertTrue(model.downloads[0][5].cancelled)
        self.assertIsNone(root.toplevel_manager.bbs_files_win)

    def test_help_button(self):
        win, _root = self.win(FakeModel())
        self.assertIn('512', win._help_btn.help_text)               # data/help/<lang>/topics/attachments.txt
        self.assertTrue(win._help_btn.winfo_ismapped())

    def test_folder_not_there_says_so(self):
        model = FakeModel()
        win, _root = self.win(model)
        win._on_folder()
        self.assertEqual(model.folder_asked, 1)
        self.assertEqual(win._status.cget('text'), win._getTabStr('mc_files_no_folder'))


if __name__ == '__main__':
    unittest.main()
