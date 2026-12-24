import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings pages without the ScrollFrame host of the settings window (user 22.12., approved sketch 'Einstellungen
ohne Scrollbalken', DEV-GUI-2 inventory berichte/bestand/BESTAND_SEITEN.md): every page and inner tab fits at the
room of 1280x720 and 1536x810, also with 10 % wider fonts, with three ports, stations and beacons in the config.

The pages are read from gui/settings/guiSettingsMain.py (self._win_tab and its .update() calls), so a new page is
checked at once (GUI>GUI-2-2). A page that grows past its room fails here instead of getting a scroll bar.
Every page in all GUI languages (GUI>GUI-2-8: French was 18 px too wide on the monitor colours with DejaVu), with
+10 % also in the built-in themes clam/alt/classic (KOORDINATION>GUI-2-2).
OWN_TEST: pages with a fit test of their own (measured here in the other themes only, OWN_THEME_PENDING); PENDING: pages
still being rebuilt - the sets only shrink.
Split into PARTS modules by page (KOORDINATION>GUI-2-61): this one runs part 1, test_gui_settings_pages_fit_p2 ... _p5
the others, see fit_parts."""
import ast
import contextlib
import importlib
import os
import unittest

from fit_parts import check_parts, part
from settings_fit_base import THEMES, PageFitTest, all_langs

MAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'gui', 'settings', 'guiSettingsMain.py')
OWN_TEST = {
    'general_settings': 'test_gui_general_settings_fit',
    'port': 'test_gui_port_settings_scroll',
    'web_settings': 'test_gui_web_settings_fit',
    'stat_settings': 'test_gui_station_settings_fit',
    'converse_settings': 'test_gui_converse_settings_fit',
}
PENDING = {'notify_settings'}
# pages that do not fit yet in one of the other themes at +10 %: the set only shrinks (empty since 22.12.: beacon,
# file transfer and config transfer fixed by their owners)
THEME_PENDING = set()
# pages with a fit test of their own are measured in the other themes here, through one helper with the stand-ins
# their own tests use (KOORDINATION 22.12.); pages still too big there (GUI-2 posts) - the set only shrinks
OWN_THEME_PENDING = {
    'web_settings',         # BBS web > accounts: button row 7-41 px in clam/classic (DEV-Web, GUI-2>WEB-1)
}
PARTS = 5


def window_pages() -> dict:
    """ {settings key: (module, class name)} as guiSettingsMain builds them """
    with open(MAIN, encoding='utf-8') as file:
        tree = ast.parse(file.read())
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or '').startswith('gui.settings'):
            for alias in node.names:
                modules[alias.asname or alias.name] = node.module
    dicts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and any(
                isinstance(t, ast.Attribute) and t.attr == '_win_tab' for t in node.targets):
            dicts.append(node.value)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'update' \
                and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == '_win_tab' \
                and node.args and isinstance(node.args[0], ast.Dict):
            dicts.append(node.args[0])
    pages = {}
    for node in dicts:
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and isinstance(value, ast.Name):
                pages[key.value] = (modules[value.id], value.id)
    return pages


def checked_pages() -> dict:
    return {k: v for k, v in window_pages().items() if k not in OWN_TEST and k not in PENDING}


def page_owner(key):
    """ the settings window double of a page that needs more than a MagicMock: MCast reads mcast.state over the
    facade (R56) - the stand-in server of its own fit test; None: a MagicMock """
    if key == 'MCast':
        from test_gui_mcast_settings_fit import owner
        return owner()
    return None


def page_class(entry):
    module, cls = entry
    return getattr(importlib.import_module(module), cls)


class TestPagesFit(PageFitTest):
    PART = (0, PARTS)       # the _p<n> modules run the other parts

    def my_pages(self) -> dict:
        pages = checked_pages()
        return {k: pages[k] for k in part(sorted(pages), self.PART)}

    def test_every_page_fits(self):
        keys = list(window_pages())
        for key, entry in self.my_pages().items():
            with self.subTest(page=key):
                self.assertFits(page_class(entry), owner=page_owner(key), langs=all_langs(), tab_keys=keys)

    def test_every_page_fits_with_ten_percent_wider_fonts(self):
        keys = list(window_pages())
        for key, entry in self.my_pages().items():
            with self.subTest(page=key):
                self.assertFitsWiderFonts(page_class(entry), owner=page_owner(key), langs=all_langs(), tab_keys=keys)

    def test_every_page_fits_in_every_theme_with_ten_percent_wider_fonts(self):
        """ KOORDINATION>GUI-2-2: the built-in themes need more room than 'default' (classic: thicker borders and
        focus rings) - the worst case of fonts, every language, the other themes """
        keys = list(window_pages())
        for key, entry in self.my_pages().items():
            if key in THEME_PENDING:
                continue
            with self.subTest(page=key):
                self.assertFitsWiderFonts(page_class(entry), owner=page_owner(key), langs=all_langs(), tab_keys=keys,
                                          themes=[t for t in THEMES if t != 'default'])

    def test_own_test_pages_in_every_theme_with_ten_percent_wider_fonts(self):
        """ the OWN_TEST pages (their own tests measure 'default' only) in clam/alt/classic, every language, +10 %,
        with the stand-ins of their own tests; the station page also with a new station """
        keys = list(window_pages())
        pages = window_pages()
        for key in part(sorted(OWN_TEST), self.PART):
            if key in OWN_THEME_PENDING:
                continue
            with self.subTest(page=key), own_page_stand_ins(key):
                self.assertFitsWiderFonts(page_class(pages[key]), langs=all_langs(), tab_keys=keys,
                                          themes=[t for t in THEMES if t != 'default'],
                                          prepare=OWN_PREPARE.get(key))


def _new_station(page):
    page._new_stat_btn_cmd()


OWN_PREPARE = {'stat_settings': _new_station}


@contextlib.contextmanager
def own_page_stand_ins(key):
    """ what the own fit test of a page sets up: no TNC probe, no web account worker, a converse and a pipe
    station (their hints shown) """
    from unittest.mock import patch
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch('gui.settings.port_settings.device_model.probe_text', return_value='TNC2 (KISS)'))
        stack.enter_context(patch('web.sysop_accounts.overview',
                                  return_value={'accounts': [], 'open': [], 'running': False}))
        if key == 'stat_settings':
            from cfg.constant import CLI_TYP_CONVERSE, CLI_TYP_PIPE
            from cfg.popt_config import POPT_CFG
            stations = POPT_CFG._config['stat_cfgs']
            stack.enter_context(patch.dict(stations['MD2XYZ'], {'stat_parm_cli': CLI_TYP_CONVERSE}))
            stack.enter_context(patch.dict(stations['MD3QWE-7'], {'stat_parm_cli': CLI_TYP_PIPE}))
        yield


class TestPageList(unittest.TestCase):
    def test_all_pages_found(self):
        pages = window_pages()
        for key in ('beacon_settings', 'Digipeater', 'F-Text', 'MCast', 'RX-Echo', 'cfg_monc_tab', 'ft_settings',
                    'prp_settings', 'cfg_transfer_tab', 'GPIO', '1-Wire', 'stat_settings', 'web_settings',
                    'converse_settings', 'notify_settings', 'general_settings', 'port'):
            self.assertIn(key, pages)
        self.assertEqual(pages['1-Wire'], ('gui.settings.gui1WireSettings', 'OneWireSettings'))
        self.assertEqual(pages['cfg_transfer_tab'], ('gui.settings.cfg_transfer.tab', 'ConfigTransferTab'))

    def test_exceptions_name_real_pages(self):
        """ a renamed page must not hide in OWN_TEST, PENDING, THEME_PENDING or OWN_THEME_PENDING """
        self.assertLessEqual(OWN_THEME_PENDING, set(OWN_TEST))
        pages = window_pages()
        for key in list(OWN_TEST) + list(PENDING) + list(THEME_PENDING) + list(OWN_THEME_PENDING):
            self.assertIn(key, pages)
        here = os.path.dirname(os.path.abspath(__file__))
        for module in OWN_TEST.values():
            self.assertTrue(os.path.isfile(os.path.join(here, module + '.py')), module)

    def test_all_parts_there(self):
        check_parts(self, 'test_gui_settings_pages_fit', PARTS)


if __name__ == '__main__':
    unittest.main()
