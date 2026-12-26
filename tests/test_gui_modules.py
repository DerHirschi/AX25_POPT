"""
M0 of the GUI modules (N131, gui/gui_modules.py): table, profiles, is_on, factory value 'all', and the completeness
check over all GUI parts: every menu action, open_window key, SETTINGS_WINDOWS key, side page and assistant has
exactly one module. A new part without one makes this red (sketch 3, 'Testbarkeit').
"""
import ast
import os
import sys
import unittest

import gui.gui_modules as gm
from cfg.constant import LANG_IND
from cfg.string_tab_modules import STR_TABLE_MODULES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return ast.parse(f.read())


def menu_actions():
    import gui.guiMain.menubar_model as mm
    return {it[1] for _menu, items in mm.MENUBAR for it in items if isinstance(it, tuple)}


def window_keys():
    """ the keys of ToplevelManager.open_window's table and SETTINGS_WINDOWS, read from the source (no Tk) """
    tree = _src('gui/guiMain/guiMain_ToplevelManager.py')
    win, sett = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'SETTINGS_WINDOWS':
            sett = {k.value for k in node.value.keys}
        if isinstance(node, ast.FunctionDef) and node.name == 'open_window':
            for d in ast.walk(node):
                if isinstance(d, ast.Dict) and len(d.keys) > 5:
                    win |= {k.value for k in d.keys}
    return win, sett


def assistant_ids():
    tree = _src('gui/wizard/center_app.py')
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'ASSISTANTS':
            return {e.elts[0].value for e in node.value.elts}
    return set()


def alarm_icons():
    tree = _src('gui/guiMain/frames/guiMain_AlarmFrame.py')
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'STATUS_FRM_CFG':
            for k, v in zip(node.value.keys, node.value.values):
                if getattr(k, 'value', '') == 'icon_cfg':
                    return {key.value for key in v.keys}
    return set()


class TestCompleteness(unittest.TestCase):
    def check(self, kind, keys, extra_ok=()):
        table = gm.OWNER[kind]
        self.assertTrue(keys, kind)
        missing = sorted(k for k in keys if k not in table)
        self.assertEqual(missing, [], f'{kind}: GUI parts without a module (add them to gui/gui_modules.OWNER)')
        stale = sorted(set(table) - set(keys) - set(extra_ok))
        self.assertEqual(stale, [], f'{kind}: modules for parts that are gone')

    def test_menu(self):
        self.check('menu', menu_actions(), extra_ok=('modules',))      # 'Module …' comes with M3

    def test_windows(self):
        win, sett = window_keys()
        self.check('window', win)
        self.check('settings', sett)

    def test_settings_pages(self):
        from gui.settings import settings_nav
        self.check('page', {key for _group, pages in settings_nav.GROUPS for key in pages})

    def test_settings_pages_term(self):
        """ profile 'term' keeps the pages a terminal needs; the add-on pages go """
        cfg = gm.make_cfg(gm.PROFILES['term'])
        off = gm.off_keys('page', cfg)
        for key in ('general_settings', 'stat_settings', 'port', 'beacon_settings', 'F-Text', 'cfg_transfer_tab'):
            self.assertNotIn(key, off)
        for key in ('prp_settings', 'Digipeater', 'web_settings', 'ft_settings', 'GPIO'):
            self.assertIn(key, off)
        self.assertEqual(gm.off_keys('page', gm.make_cfg(gm.PROFILES['all'])), frozenset())

    def test_side_pages(self):
        from gui.guiMain.frames import side_pages
        self.check('side', set(side_pages.PAGES))

    def test_assistants(self):
        self.check('wizard', assistant_ids(), extra_ok=('modules',))

    def test_alarm_icons(self):
        self.check('alarm', alarm_icons())

    def test_every_owner_is_a_module(self):
        for kind, table in gm.OWNER.items():
            for key, mod in table.items():
                self.assertIn(mod, gm.MODULE_IDS, (kind, key))

    def test_counter_check_a_new_part_is_red(self):
        """ counter-check: a window key nobody mapped is found """
        saved = gm.OWNER['window'].pop('planner')
        try:
            with self.assertRaises(AssertionError):
                self.check('window', window_keys()[0])
        finally:
            gm.OWNER['window']['planner'] = saved


class TestProfiles(unittest.TestCase):
    def test_factory_value_is_all(self):
        for broken in (None, {}, 'x', {'profile': 'nope'}, {'profile': 3, 'on': 'x'}):
            self.assertEqual(gm.modules_on(broken), frozenset(gm.MODULE_IDS), broken)
        self.assertEqual(gm.DEFAULT_CFG['profile'], 'all')

    def test_term_profile(self):
        cfg = {'profile': 'term', 'on': []}
        self.assertTrue(gm.is_on('menu', 'new_conn', cfg))
        self.assertTrue(gm.is_on('menu', 'mh', cfg))                  # 8.2: MH and user DB stay in Terminal
        self.assertTrue(gm.is_on('menu', 'user_db', cfg))
        self.assertFalse(gm.is_on('menu', 'aprs_monitor', cfg))
        self.assertFalse(gm.is_on('window', 'planner', cfg))
        self.assertEqual(gm.off_keys('side', cfg), {'tracer', 'aprs', 'routing', 'schema', 'bbs', 'boxmail',
                                                    'prp', 'plot'})
        self.assertTrue(gm.is_on('alarm', 'bell', cfg))
        self.assertFalse(gm.is_on('alarm', 'new_mail', cfg))

    def test_term_mail_and_sysop(self):
        self.assertEqual(gm.off_keys('side', {'profile': 'term_mail'}),
                         {'tracer', 'aprs', 'routing', 'schema', 'prp', 'plot'})
        self.assertEqual(gm.off_keys('side', {'profile': 'sysop'}), {'tracer', 'aprs'})

    def test_term_is_mandatory_and_unknown_parts_stay(self):
        cfg = {'profile': 'custom', 'on': ['aprs']}
        self.assertEqual(gm.modules_on(cfg), {'term', 'aprs'})
        self.assertTrue(gm.is_on('menu', 'no_such_action', {'profile': 'term'}))      # fail open

    def test_custom_and_profile_of(self):
        self.assertEqual(gm.profile_of({'term', 'bbs', 'ft'}), 'term_mail')
        self.assertEqual(gm.profile_of(set()), 'term')
        self.assertEqual(gm.make_cfg({'bbs', 'ft'}), {'profile': 'term_mail', 'on': []})
        self.assertEqual(gm.make_cfg({'aprs'}), {'profile': 'custom', 'on': ['term', 'aprs']})
        self.assertEqual(gm.make_cfg(gm.MODULE_IDS), {'profile': 'all', 'on': []})

    def test_pure(self):
        """ Tk-free and without imports at all (the GUI and tests read it before any window) """
        tree = _src('gui/gui_modules.py')
        self.assertEqual([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))], [])
        self.assertNotIn('tkinter', sys.modules.get('gui.gui_modules').__dict__)


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        need = [m[1] for m in gm.MODULES] + [m[1] + '_help' for m in gm.MODULES]
        need += ['prof_' + p for p in gm.PROFILE_ORDER] + ['prof_' + p + '_help' for p in gm.PROFILE_ORDER]
        need += ['prof_custom', 'mod_menu', 'mod_hidden_title', 'mod_hidden_text', 'mod_show']
        for key in need:
            row = STR_TABLE_MODULES.get(key)
            self.assertIsNotNone(row, key)
            self.assertEqual(len(row), len(LANG_IND), key)
            self.assertTrue(all(isinstance(t, str) and t for t in row), key)
        for row in (STR_TABLE_MODULES['mod_hidden_text']):
            self.assertEqual(row.count('{}'), 1)

    def test_in_the_string_table(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('mod_show', LANG_IND['DE']), 'Modul einblenden')
        self.assertEqual(get_strTab('prof_all', LANG_IND['UA']), 'Усе')



class TestSetupCenterTiles(unittest.TestCase):
    """ M2: the setup center shows the tiles of the modules shown """

    def test_all_and_term(self):
        from gui.wizard import center_app as ca
        self.assertIs(ca.shown_assistants(None), ca.ASSISTANTS)
        self.assertIs(ca.shown_assistants({'profile': 'all'}), ca.ASSISTANTS)
        self.assertEqual([a[0] for a in ca.shown_assistants({'profile': 'term'})], ['port', 'beacon'])
        self.assertEqual([a[0] for a in ca.shown_assistants({'profile': 'term_mail'})], ['port', 'beacon', 'bbs'])


if __name__ == '__main__':
    unittest.main()
