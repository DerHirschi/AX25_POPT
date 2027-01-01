import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PLAN-WIZARD-48 (user 28.12.): the assistants have a menu of their own in the main window's menu bar, between
'Settings' and 'Help' - the setup center on top, then the ten assistants in groups; 'Settings' keeps all settings,
modules, port groups, rights and security. Action ids as before. The new head's underlined letter (Alt+letter)
is no other head's first letter in any language; the bar fits 1280 px in every language, also with 10 % larger
fonts."""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb

LANGS = range(11)
WIZARD_ACTIONS = ['setup_center', 'wizard_port', 'wizard_access', 'wizard_node', 'wizard_netrom', 'wizard_tnn',
                  'wizard_bbs', 'wizard_fwd', 'wizard_aprs', 'wizard_beacon', 'wizard_converse']
BAR_W = 1280
HEAD_PAD = 2 * 10 + 4       # per head: Tk's menubar padding on X11 (padx 4 each side + border), with room to spare


def menu(head):
    return dict(mb.MENUBAR)[head]


class TestModel(unittest.TestCase):
    def test_between_settings_and_help(self):
        heads = [h for h, _i in mb.MENUBAR]
        self.assertEqual(heads[heads.index('settings') + 1], mb.WIZARDS)
        self.assertEqual(heads[heads.index(mb.WIZARDS) + 1], 'help')

    def test_setup_center_on_top_then_the_ten(self):
        items = menu(mb.WIZARDS)
        self.assertEqual(items[0][1], 'setup_center')
        self.assertIs(items[1], mb.SEP)
        self.assertEqual([it[1] for it in items if it is not mb.SEP], WIZARD_ACTIONS)

    def test_settings_keeps_the_rest(self):
        self.assertEqual([it[1] for it in menu('settings') if it is not mb.SEP],
                         ['settings', 'modules', 'port_group', 'right_level_editor', 'security',
                          'cmd_log'])     # PRIO 184 rest c

    def test_label_keys_unchanged(self):
        """ the entries keep their text keys (wz_*_menu) - only their place changed """
        keys = {it[1]: it[0] for it in menu(mb.WIZARDS) if it is not mb.SEP}
        self.assertEqual(keys['setup_center'], 'wz_sc_menu')
        self.assertEqual(keys['wizard_tnn'], 'wz_tn_menu')

    def test_underlines(self):
        self.assertEqual(mb.underlines(['a', mb.WIZARDS, 'b'], ['Ansicht', 'Assistenten', 'Stationen']), [0, 3, 0])
        self.assertEqual(mb.underlines([mb.WIZARDS], ['Wizards']), [0])
        self.assertEqual(mb.underlines(['a', mb.WIZARDS], ['A', 'aa']), [0, 0])   # nothing free: letter 0

    def test_free_letter_in_every_language(self):
        heads = [h for h, _i in mb.MENUBAR]
        w = heads.index(mb.WIZARDS)
        for lang in LANGS:
            with self.subTest(lang=lang):
                texts = [mb.label(h, lambda k: get_strTab(k, lang)) for h in heads]
                self.assertNotEqual(texts[w], mb.WIZARDS)
                idx = mb.underlines(heads, texts)[w]
                letter = texts[w][idx].casefold()
                others = {t[:1].casefold() for i, t in enumerate(texts) if i != w}
                self.assertNotIn(letter, others, texts[w])

    def test_term_only(self):
        """ N131 M1: with the base module only the base's assistants are there, no separator at an end """
        from test_gui_modules_m1 import TERM
        from gui import gui_modules as gm
        bar = dict(mb.shown_menubar(lambda a: gm.is_on('menu', a, TERM)))
        items = bar[mb.WIZARDS]
        self.assertEqual([it[1] for it in items if it is not mb.SEP], ['setup_center', 'wizard_port', 'wizard_beacon'])
        self.assertIsNot(items[0], mb.SEP)
        self.assertIsNot(items[-1], mb.SEP)


class TestBar(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def _utils(self, lang):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, lang)
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=None)
        u._guiChannels = mock.MagicMock()
        return u

    def test_built_with_its_underline(self):
        u = self._utils(0)
        u.init_menubar()
        bar = u.menubar
        labels = [bar.entrycget(i, 'label') for i in range(bar.index('end') + 1)]
        i = labels.index('Assistenten')
        self.assertEqual(labels[i - 1], 'Einstellungen')
        self.assertEqual(int(bar.entrycget(i, 'underline')), 3)
        self.assertEqual(int(bar.entrycget(labels.index('Ansicht'), 'underline')), 0)
        sub = self.root.nametowidget(bar.entrycget(i, 'menu'))
        self.assertEqual(sub.entrycget(0, 'label'), get_strTab('wz_sc_menu', 0))
        self.assertEqual(sub.type(1), 'separator')

    def test_fits_1280_in_every_language_and_10_percent(self):
        size = int(tkfont.nametofont('TkMenuFont').cget('size')) or 10      # < 0: pixels, > 0: points
        for scale in (1.0, 1.1):
            font = tkfont.Font(self.root, font='TkMenuFont')
            font.configure(size=round(size * scale) or size)
            for lang in LANGS:
                with self.subTest(scale=scale, lang=lang):
                    texts = [mb.label(h, lambda k: get_strTab(k, lang)) for h, _i in mb.MENUBAR]
                    need = sum(font.measure(t) + HEAD_PAD for t in texts)
                    self.assertLessEqual(need, BAR_W, (need, texts))


if __name__ == '__main__':
    unittest.main()
