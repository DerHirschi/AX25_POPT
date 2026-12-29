import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 163: the dialog "Bulletin themes" (gui/bbs_gui/bbs_settings/themes_dialog.py) over the real facade functions
(tests/bbs_settings_link.DirectLink: bbs.themes_preview, bbs.themes_parse; bbs.cfg_apply answered here) - lists,
'<' / '>', drag, delete, default, factory, import, BBS off, apply and cancel; and the fit on 1280x720 in every ttk
theme and GUI language, normal and +10 % fonts, with long lists (no frame scroll, no cut widget).
"""
import copy
import os
import tempfile
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from bbs_settings_link import DirectLink
from settings_fit_base import THEMES, all_langs

from bbs import bbs_themes as bt
from tests.display_ok import display_ok

TITLE_BAR = 40
MAX_W, MAX_H = 1280, 720 - TITLE_BAR
COUNTS = {'AMSAT': 4, 'SATNEWS': 2, 'DXNEWS': 3, 'QRP': 5, 'ALL': 1, 'KEPS': 7}
DLG = 'gui.bbs_gui.bbs_settings.themes_dialog'


def _value():
    return {'themes': [{'id': 'SAT', 'label': '', 'match': ['AMSAT', 'SAT*']},
                       {'id': 'DX', 'label': 'DX und mehr', 'match': ['DX*']},
                       {'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'}


class FakeBbs:
    """ the BBS of the facade: BBS.themes_preview over the box's counts """
    def __init__(self, counts):
        self.counts = counts

    def themes_preview(self, value):
        return bt.preview(value or {}, self.counts, group_of=lambda tid: f'popt.bulletin.{tid.lower()}')


class Link(DirectLink):
    """ DirectLink; bbs.cfg_apply answers {ok} (or self.apply_answer) and keeps the cfg """
    def __init__(self, bbs):
        DirectLink.__init__(self, bbs)
        self.applied = []
        self.apply_answer = {'ok': True, 'errors': [], 'note': ''}

    def _ask(self, name, req, **args):
        if name == 'bbs.cfg_apply':
            self.asked.append((name, args))
            self.applied.append(copy.deepcopy(args['cfg']))
            req.finish(True, '', copy.deepcopy(self.apply_answer))
            return
        DirectLink._ask(self, name, req, **args)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TkBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def settle(self, dlg, n=4):
        for _ in range(n):
            dlg.update()


class TestThemesDialog(TkBase):
    def setUp(self):
        self.cfg = {'bl_themes': _value(), 'other_key': 1}
        self.link = Link(FakeBbs(dict(COUNTS)))
        self.saved = []
        from gui.bbs_gui.bbs_settings.themes_dialog import ThemesDialog
        self.dlg = ThemesDialog(self.root, self.link, lambda: self.cfg, on_saved=self.saved.append, lang=0)
        self.addCleanup(lambda: self.dlg.winfo_exists() and self.dlg.destroy())
        self.settle(self.dlg)

    def rows(self, tree, col=0):
        return [tree.item(i, 'values')[col] for i in tree.get_children()]

    def test_lists_from_the_preview(self):
        dlg = self.dlg
        self.assertEqual(self.link.asked[0][0], 'bbs.themes_preview')
        self.assertEqual(self.rows(dlg.themes_list, 1), ['SAT', 'DX', 'DIVERS'])
        self.assertEqual(self.rows(dlg.themes_list, 3), ['6', '3', '13'])     # KEPS: no theme, default
        self.assertIn('(D)', dlg.themes_list.item('DIVERS', 'values')[2])
        self.assertEqual(self.rows(dlg.free_list), ['ALL', 'KEPS', 'QRP'])
        self.assertIn('3', dlg._free_title.cget('text'))
        self.assertEqual(self.rows(dlg.entries_list), ['AMSAT', 'SAT*'])

    def test_assign_and_unassign(self):
        dlg = self.dlg
        dlg.themes_list.selection_set('DX')
        self.settle(dlg)
        dlg.free_list.selection_set(('QRP',))
        dlg.assign_selected()
        self.assertEqual(dlg.edit.themes[1]['match'], ['DX*', 'QRP'])
        dlg._send_preview()                     # the pause of ask_preview not waited for
        self.settle(dlg)
        self.assertEqual(self.rows(dlg.free_list), ['ALL', 'KEPS'])
        dlg.entries_list.selection_set(('QRP',))
        dlg.unassign_selected()
        self.assertEqual(dlg.edit.themes[1]['match'], ['DX*'])
        self.assertTrue(dlg.edit.changed() is False)

    def test_drop_on_a_theme_row(self):
        dlg = self.dlg
        dlg.deiconify()
        dlg.geometry('+0+0')
        self.settle(dlg, 6)
        bbox = dlg.themes_list.bbox('SAT')
        if not bbox:
            self.skipTest('row not shown')
        y_root = dlg.themes_list.winfo_rooty() + bbox[1] + 2
        dlg.drop(dlg.free_list, ('ALL',), dlg.themes_list, y_root)
        self.assertIn('ALL', dlg.edit.themes[0]['match'])
        dlg.drop(dlg.entries_list, ('ALL',), dlg.free_list)
        self.assertNotIn('ALL', dlg.edit.themes[0]['match'])

    def test_delete_default_refused_shown(self):
        dlg = self.dlg
        dlg.themes_list.selection_set('DIVERS')
        self.settle(dlg)
        dlg.delete_theme()
        self.assertEqual(dlg.edit.ids(), ['SAT', 'DX', 'DIVERS'])
        self.assertIn('Default', dlg._note.cget('text'))

    def test_new_and_fields(self):
        dlg = self.dlg
        dlg.new_theme()
        self.assertEqual(dlg.edit.ids(), ['SAT', 'DX', 'NEU', 'DIVERS'])
        dlg._id_var.set('wx')
        dlg._name_var.set('Wetter')
        dlg.take_fields()
        self.assertEqual(dlg.edit.themes[2], {'id': 'WX', 'label': 'Wetter', 'match': []})
        self.assertEqual(dlg.themes_list.selection(), ('WX',))
        dlg._pattern_var.set('wetter')
        dlg.add_pattern()
        self.assertEqual(dlg.edit.themes[2]['match'], ['WETTER'])
        dlg._pattern_var.set('*bad')
        dlg.add_pattern()
        self.assertIn('WX', dlg._note.cget('text'))
        self.assertEqual(dlg._pattern_var.get(), '*bad')

    def test_saved_id_asks(self):
        dlg = self.dlg
        dlg.themes_list.selection_set('SAT')
        self.settle(dlg)
        dlg._id_var.set('SATX')
        with mock.patch(f'{DLG}.messagebox.askyesno', return_value=False) as ask:
            dlg.take_fields()
        ask.assert_called_once()
        self.assertEqual(dlg.edit.ids()[0], 'SAT')
        dlg._id_var.set('SATX')
        with mock.patch(f'{DLG}.messagebox.askyesno', return_value=True):
            dlg.take_fields()
        self.assertEqual(dlg.edit.ids()[0], 'SATX')

    def test_move_and_default(self):
        dlg = self.dlg
        dlg.themes_list.selection_set('DX')
        self.settle(dlg)
        dlg.move_theme(-1)
        self.assertEqual(dlg.edit.ids(), ['DX', 'SAT', 'DIVERS'])
        self.assertEqual(dlg.themes_list.selection(), ('DX',))
        dlg._default_var.set('SAT')
        dlg._default_chosen()
        self.assertEqual(dlg.edit.default, 'SAT')

    def test_apply_saves_the_whole_cfg_and_updates_the_window(self):
        dlg = self.dlg
        dlg.edit.assign(0, ['QRP'])
        dlg.apply()
        self.assertEqual(len(self.link.applied), 1)
        sent = self.link.applied[0]
        self.assertEqual(sent['other_key'], 1)
        self.assertIn('QRP', sent['bl_themes']['themes'][0]['match'])
        self.assertEqual(self.cfg['bl_themes'], _value())            # the window's copy: by on_saved only
        self.assertEqual(self.saved, [sent['bl_themes']])
        self.assertFalse(dlg.winfo_exists())

    def test_apply_refused_stays_open(self):
        dlg = self.dlg
        self.link.apply_answer = {'ok': False, 'errors': [['bl_themes', 'bbs_err_themes_default', 'X']], 'note': ''}
        dlg.apply()
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(self.saved, [])
        self.assertTrue(dlg._note.cget('text').startswith('⚠'))
        self.assertIn('X', dlg._note.cget('text'))

    def test_apply_local_check_first(self):
        dlg = self.dlg
        dlg.edit.themes[0]['match'].append('*BAD')
        dlg.apply()
        self.assertEqual(self.link.applied, [])
        self.assertTrue(dlg.winfo_exists())

    def test_cancel_asks_when_changed(self):
        dlg = self.dlg
        dlg.edit.assign(0, ['QRP'])
        with mock.patch(f'{DLG}.messagebox.askyesno', return_value=False) as ask:
            dlg.cancel()
        ask.assert_called_once()
        self.assertTrue(dlg.winfo_exists())
        with mock.patch(f'{DLG}.messagebox.askyesno', return_value=True):
            dlg.cancel()
        self.assertFalse(dlg.winfo_exists())

    def test_cancel_unchanged_closes_at_once(self):
        with mock.patch(f'{DLG}.messagebox.askyesno') as ask:
            self.dlg.cancel()
        ask.assert_not_called()
        self.assertFalse(self.dlg.winfo_exists())

    def test_factory(self):
        dlg = self.dlg
        with mock.patch(f'{DLG}.messagebox.askyesno', return_value=True):
            dlg.load_factory()
        self.assertEqual(dlg.edit.ids(), list(bt.FACTORY_IDS))

    def test_import_file(self):
        dlg = self.dlg
        with tempfile.NamedTemporaryFile('wb', suffix='.SYS', delete=False) as fh:
            fh.write(b'SATELLIT AMSAT KEPS*\nDX DX*\nREST\n')
        self.addCleanup(os.unlink, fh.name)
        dlg.import_file(fh.name)
        self.settle(dlg)
        self.assertEqual(self.link.asked[-1][0], 'bbs.themes_parse')     # the preview after a pause
        self.assertIn('KEPS*', [m for t in dlg.edit.themes for m in t['match']])
        self.assertTrue(dlg.edit.changed())

    def test_import_too_big(self):
        dlg = self.dlg
        with tempfile.NamedTemporaryFile('wb', delete=False) as fh:
            fh.write(b'A' * (64 * 1024 + 1))
        self.addCleanup(os.unlink, fh.name)
        dlg.import_file(fh.name)
        self.assertNotIn('bbs.themes_parse', [a[0] for a in self.link.asked])
        self.assertIn('64', dlg._note.cget('text'))

    def test_tree(self):
        dlg = self.dlg
        dlg._tree_var.set(True)
        dlg.show_tree()
        self.settle(dlg)
        top = dlg.tree.get_children()
        self.assertEqual(len(top), 3)
        self.assertEqual(dlg.tree.item(top[0], 'values')[0], 'popt.bulletin.sat')
        dlg._tree_var.set(False)
        dlg.show_tree()
        self.settle(dlg)
        self.assertTrue(dlg.free_list.winfo_ismapped() or not dlg.winfo_ismapped())

    def test_old_answer_dropped(self):
        dlg = self.dlg
        dlg._preview_came(dlg._asked - 1, {}, ('ok', {'ok': True, 'themes': [], 'free': [{'rubric': 'OLD'}]}))
        self.assertNotIn('OLD', self.rows(dlg.free_list))


class TestBbsOff(TkBase):
    def test_offline_preview_no_counts(self):
        from gui.bbs_gui.bbs_settings.themes_dialog import ThemesDialog
        link = Link(None)
        dlg = ThemesDialog(self.root, link, lambda: {'bl_themes': _value()}, lang=0)
        self.addCleanup(dlg.destroy)
        self.settle(dlg)
        self.assertTrue(dlg._off)
        self.assertEqual([dlg.themes_list.item(i, 'values')[3] for i in dlg.themes_list.get_children()],
                         ['0', '0', '0'])
        self.assertIn('BBS', dlg._free_title.cget('text'))

    def test_no_themes_yet(self):
        from gui.bbs_gui.bbs_settings.themes_dialog import ThemesDialog
        link = Link(FakeBbs(dict(COUNTS)))
        dlg = ThemesDialog(self.root, link, lambda: {}, lang=0)
        self.addCleanup(dlg.destroy)
        self.settle(dlg)
        self.assertEqual(dlg.themes_list.get_children(), ())
        self.assertEqual(len(dlg.free_list.get_children()), len(COUNTS))
        dlg.new_theme()
        self.assertEqual(dlg.edit.default, 'NEU')


class TestGeneralButton(TkBase):
    def test_button_opens_one_dialog_and_saves_into_the_window(self):
        from types import SimpleNamespace
        from gui.bbs_gui.bbs_settings import guiBBS_General_Settings as gs
        cfg = {'bl_themes': _value()}
        cfg0 = copy.deepcopy(cfg)
        tab = ttk.Frame(self.root)                  # the page's own methods on a plain frame (no whole window)
        self.addCleanup(tab.destroy)
        tab._link = Link(FakeBbs(dict(COUNTS)))
        tab._root_win = SimpleNamespace(get_root_pms_cfg=lambda: cfg, _pms_cfg0=cfg0)
        tab._themes_saved = lambda value: gs.BBSGeneralSettings._themes_saved(tab, value)
        dlg = gs.BBSGeneralSettings.open_themes(tab)
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        self.assertIs(gs.BBSGeneralSettings.open_themes(tab), dlg)      # a second click lifts it
        dlg.edit.assign(0, ['QRP'])
        dlg.apply()
        self.assertIn('QRP', cfg['bl_themes']['themes'][0]['match'])
        self.assertEqual(cfg0['bl_themes'], cfg['bl_themes'])           # no 'unsaved changes' question after it


class TestThemesDialogFits(TkBase):
    def misfits(self) -> list:
        from fnc.str_fnc import get_strTab
        from gui.bbs_gui.bbs_settings.themes_dialog import ThemesDialog
        from gui.gui_classes import guiCL_fit
        counts = {f'RUB{n:03d}X': n + 1 for n in range(60)}          # longer than the lists: they scroll
        counts.update(COUNTS)
        value = {'themes': [{'id': f'THEMA{n}', 'label': 'W' * bt.LABEL_MAX, 'match': ['AMSAT', 'SAT*']}
                            for n in range(20)] + [{'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'}
        rows = []
        for lang in all_langs():
            dlg = ThemesDialog(self.root, Link(FakeBbs(counts)), lambda: {'bl_themes': value}, lang=lang)
            try:
                self.settle(dlg)
                dlg._say(get_strTab('bbs_th_err_del_default', lang) + ' ' +
                         get_strTab('bbs_th_id_ask', lang))
                for tree in (False, True):
                    dlg._tree_var.set(tree)
                    dlg.show_tree()
                    dlg.update()
                    w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                    if w > MAX_W or h > MAX_H:
                        rows.append((lang, tree, 'size', w, h))
                    dlg.geometry(f'{min(w, MAX_W)}x{min(h, MAX_H)}+0+0')
                    dlg.update()
                    rows += [(lang, tree, row) for row in guiCL_fit.overflow(dlg)]
                    rows += [(lang, tree, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(dlg)]
            finally:
                dlg.destroy()
        return rows

    def check(self, theme):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        if theme not in style.theme_names():
            self.skipTest(f'theme {theme} missing')
        theme0 = style.theme_use()
        style.theme_use(theme)
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            self.assertEqual(self.misfits(), [], 'normal fonts')
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [], '10 % wider fonts')
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(theme0)


def _theme_test(theme):
    def test(self):
        self.check(theme)
    test.__doc__ = f'themes dialog, theme {theme}, every language, normal and +10 % fonts, lists and tree'
    return test


for _theme in THEMES:
    setattr(TestThemesDialogFits, f'test_fits_{_theme}', _theme_test(_theme))


if __name__ == '__main__':
    unittest.main()
