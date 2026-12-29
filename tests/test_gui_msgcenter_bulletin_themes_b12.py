"""B12 (gap audit group B, PRIO 163 step 6, sketch 7; doc/protokolle/bbs_themes.md 5): in the message center the
bulletins group by theme when the box has bulletin themes. bbs.rubrics gives each row theme / theme_pos /
theme_label (the core assigns, the GUI only groups); the tree shows Own mail > Bulletins > <theme> > <rubric>, the
themes in their order, each with its rubrics by name (MAX_RUBRICS, then 'more'). A theme's text: the sysop's
label, else the factory name in the GUI language (bbs_theme_<id>), else the id. Without themes (rows without
'theme', an older core) the tree stays as before. Fit (GUI-290): the center with themes in 11 languages x 6 themes,
+10 % fonts, its minimum size and 1280x720 / 1536x810, nothing cut - also no theme row wider than the tree.
Invented rubric names, calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from unittest import mock

from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm
import test_gui_msgcenter_fit_r49 as _fit
from test_gui_msgcenter_window import FakeFacade, _Base

# the factory themes (bbs_themes.FACTORY order) with invented rubrics; DX has a label of the sysop
ROWS = [
    {'rubric': 'ALLE', 'count': 3, 'new': 1, 'theme': 'AFU', 'theme_pos': 1, 'theme_label': '',
     'theme_default': False},
    {'rubric': 'AMSAT', 'count': 2, 'new': 0, 'theme': 'SAT', 'theme_pos': 3, 'theme_label': '',
     'theme_default': False},
    {'rubric': 'TECHNIK', 'count': 4, 'new': 2, 'theme': 'TECHNIK', 'theme_pos': 2, 'theme_label': '',
     'theme_default': False},
    {'rubric': 'DXNEWS', 'count': 1, 'new': 1, 'theme': 'DX', 'theme_pos': 4, 'theme_label': 'Weite Welt',
     'theme_default': False},
    {'rubric': 'CONTEST', 'count': 2, 'new': 0, 'theme': 'DX', 'theme_pos': 4, 'theme_label': 'Weite Welt',
     'theme_default': False},
    {'rubric': 'WETTER', 'count': 5, 'new': 0, 'theme': 'WX', 'theme_pos': 7, 'theme_label': '',
     'theme_default': False},
    {'rubric': 'LOKAL', 'count': 1, 'new': 0, 'theme': 'LOKAL', 'theme_pos': 9, 'theme_label': '',
     'theme_default': False},
    {'rubric': 'XYZ', 'count': 2, 'new': 1, 'theme': 'DIVERS', 'theme_pos': 10, 'theme_label': '',
     'theme_default': True},
    {'rubric': 'NEU', 'count': 1, 'new': 0, 'theme': 'EIGEN', 'theme_pos': 11, 'theme_label': '',
     'theme_default': False},           # an own theme without a label and without a factory text: its id
]


class TestModel(unittest.TestCase):
    def test_themes_in_their_order_with_texts(self):
        themes = dm.rubric_themes(ROWS)
        self.assertEqual([t[0] for t in themes], ['AFU', 'TECHNIK', 'SAT', 'DX', 'WX', 'LOKAL', 'DIVERS', 'EIGEN'])
        by = {t[0]: t for t in themes}
        self.assertEqual(by['AFU'][1:3], ('bbs_theme_afu', ''))               # factory name, in the GUI language
        self.assertEqual(by['DX'][1:3], ('', 'Weite Welt'))                    # the sysop's label
        self.assertEqual(by['EIGEN'][1:3], ('', 'EIGEN'))                      # no text: the id
        self.assertEqual(by['DX'][3], ['DXNEWS', 'CONTEST'])

    def test_tree_groups_by_theme(self):
        tree = fm.build_tree(rubrics=dm.rubric_counts(ROWS), themes=dm.rubric_themes(ROWS))
        under = [t.id for t in tree if t.parent == 'pms_bl']
        self.assertEqual(under, ['theme:AFU', 'theme:TECHNIK', 'theme:SAT', 'theme:DX', 'theme:WX', 'theme:LOKAL',
                                 'theme:DIVERS', 'theme:EIGEN'])
        dx = [t for t in tree if t.parent == 'theme:DX']
        self.assertEqual([t.id for t in dx], ['rubric:CONTEST', 'rubric:DXNEWS'])          # by name
        node = next(t for t in tree if t.id == 'theme:DX')
        self.assertEqual((node.new, node.total, node.count), (1, 3, 1))                 # sums, new shown
        ids = [t.id for t in tree]
        self.assertLess(ids.index('theme:DX'), ids.index('rubric:CONTEST'))             # parents first

    def test_without_themes_as_before(self):
        rows = [{'rubric': r['rubric'], 'count': r['count'], 'new': r['new']} for r in ROWS]
        self.assertEqual(dm.rubric_themes(rows), [])
        tree = dm.tree_from({'folders': [], 'rubrics': rows}, True)
        self.assertEqual(sorted(t.id for t in tree if t.parent == 'pms_bl'),
                         sorted(f'rubric:{r["rubric"]}' for r in rows))
        self.assertFalse(any(t.id.startswith(fm.THEME_PREFIX) for t in tree))

    def test_rubric_without_theme_stays_under_bulletins(self):
        rows = ROWS + [{'rubric': 'OHNE', 'count': 1, 'new': 0}]
        tree = dm.tree_from({'folders': [], 'rubrics': rows}, True)
        self.assertEqual(next(t for t in tree if t.id == 'rubric:OHNE').parent, 'pms_bl')

    def test_many_rubrics_in_one_theme_get_more(self):
        rows = [{'rubric': f'R{i:02d}', 'count': 1, 'new': 0, 'theme': 'DIVERS', 'theme_pos': 1}
                for i in range(fm.MAX_RUBRICS + 4)]
        tree = dm.tree_from({'folders': [], 'rubrics': rows}, True)
        more = 'theme:DIVERS:*'
        self.assertEqual([t.id for t in tree if t.parent == more], [f'rubric:R{i:02d}' for i in range(30, 34)])
        self.assertEqual(fm.folder_of(more), 'pms_bl')
        self.assertNotIn('rubric', dm.list_args(more))

    def test_theme_lists_the_bulletins(self):
        args = dm.list_args('theme:DX')
        self.assertEqual(args['folder'], 'pms_bl')
        self.assertNotIn('rubric', args)        # no filter for several rubrics: the bulletins (as 'more')
        self.assertEqual(fm.actions_for('theme:DX', 1), fm.actions_for('pms_bl', 1))
        self.assertEqual(dm.list_args('rubric:DXNEWS')['rubric'], 'DXNEWS')


class ThemeRubrics(FakeFacade):
    def rubrics(self):
        return [dict(r) for r in ROWS]


class TestWindow(_Base):
    def setUp(self):
        super().setUp()
        self.read_cls = ThemeRubrics

    def test_theme_branches_and_texts(self):
        win = self.open()
        tree = win._tree
        self.assertEqual(tree.parent('rubric:DXNEWS'), 'theme:DX')
        self.assertFalse(tree.item('theme:DX', 'open'))
        self.assertTrue(tree.item('theme:DX', 'text').startswith('Weite Welt'))
        self.assertIn('(1)', tree.item('theme:DX', 'text'))
        self.assertTrue(tree.item('theme:AFU', 'text').startswith(win._getTabStr('bbs_theme_afu')))
        self.assertTrue(tree.item('theme:EIGEN', 'text').startswith('EIGEN'))
        win.show('rubric:CONTEST')
        self.pump(win)
        self.assertTrue(tree.item('theme:DX', 'open'))
        self.assertEqual(tree.selection(), ('rubric:CONTEST',))
        win.show('theme:WX')
        self.pump(win)
        self.assertEqual(tree.selection(), ('theme:WX',))
        win.destroy_win()


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestThemesFit(_fit.TestMessageCenterFit):
    """ the R49 fit with the theme rows: 11 languages x every theme x +10 % x minimum size / 1280x720 / 1536x810 """

    def setUp(self):
        super().setUp()
        self.read_cls = ThemeRubrics

    def each(self, check):
        """ as R49, but every theme of fit_themes.THEMES (R49's _themes looks for awthemes in a path the test hosts
            do not have, so it saw only the 4 built-in ones there) """
        import fit_themes
        import test_bbs_settings_bs3 as _bs3
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from tkinter import ttk
        style = ttk.Style(self.root)
        themes, theme0 = fit_themes.ready(style), style.theme_use()
        self.assertEqual(len(themes), len(fit_themes.THEMES), f'themes here: {themes}')
        try:
            with _bs3.wider_fonts(self.root):
                for theme in themes:
                    style.theme_use(theme)
                    for lang in sorted(LANG_IND.values()):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            check(theme, lang)
        finally:
            style.theme_use(theme0)

    def test_center_every_folder_and_the_way(self):
        from gui.gui_classes import guiCL_fit
        bad, rests = [], []

        def check(theme, lang):
            win = self.open()
            sizes = self.sizes(win)
            tree = win._tree
            for iid in ('theme:AFU', 'theme:DX', 'rubric:TECHNIK'):
                win.show(iid)
                self.pump(win)
                bad.extend(dict(r, win='center', folder=iid, theme=theme, lang=lang)
                           for r in guiCL_fit.fit_report(win, sizes=sizes))
            from gui.msgcenter.center_win import TREE_MAX
            # every theme row in full: the tree column (up to TREE_MAX) is as wide as its longest row
            need = win.tree_need()
            tree.update_idletasks()
            # the column stretches with the tree (stretch=True): what shows is the wider of the two
            width = max(int(tree.column('#0', 'width')), tree.winfo_width())
            rests.append((TREE_MAX - need, theme, lang))      # how far the longest row is from the tree's cap
            if need > width:
                bad.append({'win': 'center', 'size': 'tree', 'where': 'theme row', 'dx': need - width, 'dy': 0,
                            'theme': theme, 'lang': lang})
            win.destroy_win()
        self.each(check)
        rest = min(rests)
        print(f'FIT B12 theme tree: {len(rests)} cases, tightest tree rest {rest[0]} px ({rest[1]}, lang {rest[2]})')
        self.report(bad)

    test_address_book = test_signatures = test_compose = None


if __name__ == '__main__':
    unittest.main()
