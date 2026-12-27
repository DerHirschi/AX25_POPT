"""
R73 L1 (SKIZZE_L1_FS_PRIVAT_GUI of DEV-FileTransfer, §5): the private files in the FT manager's tab "File area".
The real window against the real facade (ft.uploads, ft.private, ft.private_release, ft.private_discard of
ax25/ax25_ft/ft_ui_port.py) on temporary quarantine and private folders - no PoPT start.
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import share_private as sp
from ax25.ax25_ft import share_upload as su
from cfg.string_tab_ft import STR_TABLE_FT
from gui.ft import ft_private_view as view
from gui.ft import guiFT_Manager as mgr

try:
    from tests.ft_facade_fake import Facade
    from tests.log_assert import assert_no_logs
    from tests.test_ft_pacsat_gui import aw_themes, squeezed
except ImportError:
    from ft_facade_fake import Facade
    from log_assert import assert_no_logs
    from test_ft_pacsat_gui import aw_themes, squeezed

KEYS = [k for k in STR_TABLE_FT if k.startswith(('ft_priv_', 'ft_btn_priv_')) or k in (
    'ft_rsn_priv_off', 'ft_rsn_bad_target', 'ft_rsn_name_taken', 'ft_rsn_no_file', 'ft_rsn_no_priv_dir')]


def write(path, data=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


class ViewTest(unittest.TestCase):
    def test_buttons(self):
        self.assertEqual(view.buttons('quar', True, True), {'release': True, 'delete': True})
        self.assertEqual(view.buttons('quar', False, True), {'release': False, 'delete': False})
        self.assertEqual(view.buttons('quar', True, False), {'release': False, 'delete': True})
        self.assertEqual(view.buttons('priv', True, True), {'release': False, 'delete': True})

    def test_ssid_and_iid(self):
        self.assertEqual([view.ssid_base(t) for t in ('md2xyz-7', 'MD2XYZ', 'MD2XYZ-', '')], ['MD2XYZ', '', '', ''])
        self.assertEqual(view.split_iid('MD2XYZ/a/b.txt'), ('MD2XYZ', 'a/b.txt'))

    def test_reasons(self):
        get = lambda key: f'<{key}>'
        for text, key in (('Private files are not enabled', 'ft_rsn_priv_off'), ('Bad target call',
                          'ft_rsn_bad_target'), ('target: call: a station call', 'ft_rsn_bad_target'),
                          ('Name taken', 'ft_rsn_name_taken'), ('No such file', 'ft_rsn_no_file'),
                          ('No such upload', 'ft_rsn_upl_changed')):
            self.assertEqual(view.reason(text, get), f'<{key}>', text)
        self.assertEqual(view.reason('something new', get), 'something new')

    def test_every_text_in_eleven_languages(self):
        self.assertEqual(len(KEYS), 21)
        for key in KEYS:
            texts = STR_TABLE_FT[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(str(t).strip() for t in texts), key)
            self.assertEqual({str(t).count('{}') for t in texts}, {texts[0].count('{}')}, key)


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.tk.destroy)
        self.tk.withdraw()
        base = tempfile.mkdtemp(prefix='ft_privgui_')
        self.addCleanup(shutil.rmtree, base, True)
        self.qroot, self.proot = os.path.join(base, 'q'), os.path.join(base, 'p')
        self.cfg = {'share_enabled': True, 'share_upload_enabled': True, 'share_private_enabled': True}
        for p in (mock.patch.object(su, 'UPLOAD_ROOT', self.qroot), mock.patch.object(sp, 'PRIVATE_ROOT', self.proot),
                  mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', side_effect=lambda: dict(self.cfg)),
                  mock.patch('ax25.ax25_ft.ft_ui_port._audit', lambda *a: self.audit.append(a))):
            p.start()
            self.addCleanup(p.stop)
        self.audit = []
        write(os.path.join(self.qroot, 'MD2ABC', 'hello.txt'), b'hi there')
        write(os.path.join(self.proot, 'MD3XYZ', 'own.bin'), b'1234')
        self.facade = Facade().__enter__()
        self.addCleanup(self.facade.__exit__)
        tm = SimpleNamespace(open_window=lambda *a: None, settings_win=None, FileSend_win=None)
        tm.open_settings_window = lambda key: None
        self.main = SimpleNamespace(main_win=self.tk, toplevel_manager=tm, style=None, get_conn=lambda: None,
                                    channel_index=1)

    def manager(self):
        win = mgr.FileTransferManager(self.main)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win._tabs.select(win._page_share)
        win._refresh_share()
        return win

    def rows(self, win):
        return {iid: tuple(win._tree_share.item(iid, 'values')[:2]) for iid in win._tree_share.get_children()}

    def enabled(self, btn) -> bool:
        return not btn.instate(['disabled'])

    def test_release_button_needs_a_choice_and_private_on(self):
        win = self.manager()
        self.assertEqual(self.rows(win), {'MD2ABC/hello.txt': ('MD2ABC', 'hello.txt')})
        self.assertFalse(self.enabled(win._rel_btn))                    # nothing chosen
        win._tree_share.selection_set('MD2ABC/hello.txt')
        win.update()
        self.assertTrue(self.enabled(win._rel_btn))
        self.cfg['share_private_enabled'] = False                       # switched off: the button goes off
        win._refresh_share()
        self.assertFalse(self.enabled(win._rel_btn))
        self.assertTrue(self.enabled(win._del_btn))

    def test_dialog_releases_with_the_ssid_the_core_cuts(self):
        win = self.manager()
        win._tree_share.selection_set('MD2ABC/hello.txt')
        win.update()
        with assert_no_logs(self):
            win._rel_btn.invoke()
        dlg = [w for w in win.winfo_children() if isinstance(w, mgr.ReleaseDialog)][0]
        self.assertEqual(dlg.target.get(), 'MD2ABC')                    # the uploader at first
        self.assertEqual(dlg._ssid.cget('text'), '')
        dlg.target.set('md2xyz-7')
        self.assertIn('MD2XYZ', dlg._ssid.cget('text'))                # the SSID warning of the help
        dlg.target.set('')
        self.assertFalse(self.enabled(dlg.ok_btn))
        dlg.target.set('md2xyz-7')
        dlg.ok_btn.invoke()
        self.assertEqual(self.facade.calls[-1][:3],
                         ('ft.private_release', {'call': 'MD2ABC', 'name': 'hello.txt', 'target': 'md2xyz-7'}, True))
        self.assertTrue(os.path.isfile(os.path.join(self.proot, 'MD2XYZ', 'hello.txt')))
        self.assertEqual(self.rows(win), {})                            # out of the quarantine
        self.assertIn('MD2XYZ', win._upl_state.cget('text'))
        self.assertEqual(len(self.audit), 1)

    def test_release_refused_says_why(self):
        win = self.manager()
        win.release_to('MD2ABC', 'hello.txt', '../x')
        self.assertFalse(self.facade.calls[-1][2])
        self.assertIn(win._getTabStr('ft_rsn_bad_target'), win._upl_state.cget('text'))
        self.cfg['share_private_enabled'] = False
        win.release_to('MD2ABC', 'hello.txt', 'MD2XYZ')
        self.assertIn(win._getTabStr('ft_rsn_priv_off'), win._upl_state.cget('text'))
        self.assertTrue(os.path.isfile(os.path.join(self.qroot, 'MD2ABC', 'hello.txt')))

    def test_private_view_lists_and_deletes_with_a_question(self):
        win = self.manager()
        win._share_view.set('priv')
        win._share_view_changed()
        self.assertEqual(self.rows(win), {'MD3XYZ/own.bin': ('MD3XYZ', 'own.bin')})
        self.assertEqual(win._del_btn.cget('text'), win._getTabStr('ft_btn_priv_del'))
        self.assertEqual(win._upl_state.cget('text').strip(' ●○◐✕✓'), win._getTabStr('ft_priv_on').strip())
        win._tree_share.selection_set('MD3XYZ/own.bin')
        win.update()
        self.assertFalse(self.enabled(win._rel_btn))
        asked = []
        with mock.patch.object(mgr.messagebox, 'askyesno', lambda *a, **kw: asked.append(a) or False):
            win._del_btn.invoke()                                       # "no": stays
        self.assertEqual((len(asked), [c for c in self.facade.calls if c[0].startswith('ft.private')]), (1, []))
        self.assertIn('own.bin', asked[0][1])
        with mock.patch.object(mgr.messagebox, 'askyesno', lambda *a, **kw: True):
            win._del_btn.invoke()
        self.assertEqual(self.facade.calls[-1][:3], ('ft.private_discard', {'target': 'MD3XYZ', 'name': 'own.bin'},
                                                     True))
        self.assertFalse(os.path.exists(os.path.join(self.proot, 'MD3XYZ', 'own.bin')))
        self.assertEqual(self.rows(win), {})
        win._share_view.set('quar')                                     # back: the quarantine and its button
        win._share_view_changed()
        self.assertEqual(win._del_btn.cget('text'), win._getTabStr('ft_btn_upl_del'))
        self.assertEqual(list(self.rows(win)), ['MD2ABC/hello.txt'])

    def test_private_off_shows_the_line_and_an_empty_list(self):
        self.cfg['share_private_enabled'] = False
        win = self.manager()
        win._share_view.set('priv')
        win._share_view_changed()
        self.assertIn(win._getTabStr('ft_priv_off'), win._upl_state.cget('text'))
        self.assertEqual(self.rows(win), {})                            # SKIZZE_L1 §3: the list stays empty

    def test_refused_query_shows_the_reason_not_off(self):
        """ FILETRANSFER>L1 SOLL: ok False (role, net, timeout) is never "off" """
        win = self.manager()
        refused = "needs role 'admin'"
        with mock.patch.object(mgr.ui_access, 'core_query_then',
                               lambda owner, query, done, **a: done(False, refused, None) or 1):
            win._share_view.set('priv')
            win._share_view_changed()
        text = win._upl_state.cget('text')
        self.assertIn(refused, text)                                    # unknown to ft_fmt: shown as it came
        self.assertNotIn(win._getTabStr('ft_priv_off'), text)
        self.assertEqual(self.rows(win), {})
        self.assertFalse(self.enabled(win._rel_btn))
        with mock.patch.object(mgr.ui_access, 'core_query_then',
                               lambda owner, query, done, **a: done(False, 'Timeout', None) or 1):
            win._refresh_share()
        self.assertIn(win._getTabStr('ft_rsn_timeout'), win._upl_state.cget('text'))   # known: translated
        win._refresh_share()                                            # answered (False): "off" only now
        self.cfg['share_private_enabled'] = False
        win._refresh_share()
        self.assertIn(win._getTabStr('ft_priv_off'), win._upl_state.cget('text'))

    def test_fit_every_theme_and_language(self):
        """ 1120x640 (the size the manager opens with) and the guide's sizes, fonts +10 %, every theme, 11 languages,
            both views and the dialog: nothing cut, no scroll """
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit as fit
        self.tk.deiconify()
        fit.scale_fonts(self.tk, 1.1)
        style = ttk.Style(self.tk)
        themes = [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()] + aw_themes(style)
        old = POPT_CFG.get_guiCFG_language()
        self.addCleanup(POPT_CFG.set_guiCFG_language, old)
        runs = [(t, old) for t in themes] + [('clam' if 'clam' in themes else themes[0], lang) for lang in range(11)]
        sizes = fit.SIZES + ((1120, 640),)
        for theme, lang in runs:
            with self.subTest(theme=theme, lang=lang):
                style.theme_use(theme)
                POPT_CFG.set_guiCFG_language(lang)
                win = self.manager()
                for v in view.VIEWS:
                    win._share_view.set(v)
                    win._share_view_changed()
                    fit.settle(win)
                    rows = [r for r in fit.fit_report(win, sizes) if 'NOT MAPPED' in r['where']
                            or win._getTabStr('ft_tab_share') in r['tab']]
                    self.assertEqual(rows, [], (theme, lang, v))
                    for width, height in sizes:
                        win.geometry(f'{width}x{height}')
                        fit.settle(win)
                        self.assertEqual(squeezed(win._page_share), [], (theme, lang, v, width, height))
                        for btn in (win._del_btn, win._rel_btn):
                            right = btn.winfo_rootx() + btn.winfo_width()
                            self.assertLessEqual(right, win._page_share.winfo_rootx()
                                                 + win._page_share.winfo_width() + 1, (theme, lang, v, width))
                        self.assertGreaterEqual(win._tree_share.winfo_height(), 45, (theme, lang, v, width))
                dlg = mgr.ReleaseDialog(win, 'MD2ABC', 'a_long_file_name_of_the_upload.txt')
                dlg.target.set('MD2XYZ-15')
                fit.settle(dlg)
                for child in dlg.winfo_children()[0].winfo_children():
                    self.assertGreaterEqual(child.winfo_width(), child.winfo_reqwidth() - 1, (theme, lang, child))
                self.assertLessEqual(dlg.winfo_width(), 700, (theme, lang))
                dlg.destroy()
                win.destroy_win()


if __name__ == '__main__':
    unittest.main()
