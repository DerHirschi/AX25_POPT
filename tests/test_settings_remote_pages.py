"""
PRIO 98 #6 (list check #9, R72): gui/settings/remote_pages.REMOTE_PAGES names every page of the settings window with
what a remote admin gets there. The test needs every page in the list and no page left over (the keys of
SettingsMain._win_tab, read from the source, no Tk), every core command and config area a page writes, and the
kind and the 'local' writes as the core's net_admin tables say them.
"""
import ast
import importlib
import os
import re
import unittest

from cfg.cfg_mirror import GUI_AREAS
from cfg.cfg_versions import WRITER_AREAS
from core.ui_port import COMMANDS
from core.ui_port import net_admin
from core.ui_port.areas import AREA_MODULES
from gui.settings.remote_pages import KINDS, REMOTE_PAGES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = os.path.join(ROOT, 'gui', 'settings')
MAIN = os.path.join(SETTINGS, 'guiSettingsMain.py')
_NAME = re.compile(r"""['"]([a-z_0-9]+\.[a-z_0-9]+)['"]""")
_SETTER = re.compile(r'\.(set_[A-Za-z_0-9]+)\(')


def _read(path) -> str:
    with open(path, encoding='utf-8') as f:
        return f.read()


def _load_commands():
    for module in AREA_MODULES:          # the core loads them at start; a module that cannot load here is skipped
        try:
            importlib.import_module(module)
        except Exception:               # noqa: BLE001 - the names of the others still count
            pass


def page_keys() -> set:
    """ the string keys of every dict that becomes or updates self._win_tab in SettingsMain """
    tree = ast.parse(_read(MAIN))
    keys = set()

    def _is_win_tab(node):
        return isinstance(node, ast.Attribute) and node.attr == '_win_tab'

    for node in ast.walk(tree):
        found = None
        if isinstance(node, ast.Assign) and any(_is_win_tab(t) for t in node.targets):
            found = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'update' \
                and _is_win_tab(node.func.value) and node.args:
            found = node.args[0]
        if isinstance(found, ast.Dict):
            keys.update(k.value for k in found.keys if isinstance(k, ast.Constant) and isinstance(k.value, str))
    return keys


def _source(page) -> str:
    text = []
    for name in page.modules:
        path = os.path.join(SETTINGS, name)
        files = [os.path.join(r, f) for r, _d, fs in os.walk(path) for f in fs if f.endswith('.py')] \
            if os.path.isdir(path) else [path]
        for file in sorted(files):
            text.append(_read(file))
    return '\n'.join(text)


def scanned(page) -> tuple:
    """ (core commands, config areas) the page's modules name - areas through the cfg_tx setters """
    text = _source(page)
    commands = {n for n in _NAME.findall(text) if n in COMMANDS}
    areas = set()
    for setter in _SETTER.findall(text):
        known = WRITER_AREAS.get(setter)
        if isinstance(known, tuple):
            areas.update(a for a in known if a not in GUI_AREAS)
    return commands, areas


class RemotePagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _load_commands()

    def test_every_page_listed_and_none_left_over(self):
        keys = page_keys()
        self.assertGreaterEqual(len(keys), 20)         # the parser still finds the table
        self.assertEqual(sorted(keys - set(REMOTE_PAGES)), [], 'page without an entry in remote_pages')
        self.assertEqual(sorted(set(REMOTE_PAGES) - keys), [], 'entry in remote_pages without a page')

    def test_entries_well_formed(self):
        for key, page in REMOTE_PAGES.items():
            with self.subTest(page=key):
                self.assertIn(page.kind, KINDS)
                self.assertTrue(page.modules)
                for name in page.modules:
                    self.assertTrue(os.path.exists(os.path.join(SETTINGS, name)), name)
                self.assertLessEqual(page.local, page.writes)

    def test_writes_and_areas_as_the_source_says(self):
        for key, page in REMOTE_PAGES.items():
            with self.subTest(page=key):
                commands, areas = scanned(page)
                self.assertEqual(sorted(page.writes), sorted(commands), 'writes of the page')
                self.assertEqual(sorted(areas - page.areas), [], 'areas of the page')
                text = _source(page)
                for area in page.areas - areas:     # set_CFG_by_key(<key>): the key is named in the modules
                    self.assertRegex(text, r"""['"]%s['"]""" % re.escape(area), area)
                self.assertEqual(sorted(page.areas & GUI_AREAS), [])

    def test_local_writes_as_net_admin_says(self):
        never = net_admin.CORE_ONLY | net_admin.REMOTE_SYSTEM
        for key, page in REMOTE_PAGES.items():
            with self.subTest(page=key):
                self.assertEqual(sorted(page.local), sorted(w for w in page.writes if w in never))
                self.assertEqual(sorted(page.areas & set(net_admin.CORE_ONLY_AREAS)), [])

    def test_kind_fits(self):
        for key, page in REMOTE_PAGES.items():
            with self.subTest(page=key, kind=page.kind):
                open_writes = page.writes - page.local
                if page.kind == 'gui':
                    self.assertFalse(page.writes or page.areas)
                elif page.kind in ('locked', 'read'):
                    self.assertFalse(open_writes or page.areas)
                    if page.kind == 'locked':
                        self.assertTrue(page.writes)
                else:
                    self.assertTrue(open_writes or page.areas)

    def test_restricted_areas_have_a_note(self):
        """ a page writing a file area or a network endpoint area says so in its note """
        marked = net_admin.FILE_AREAS | net_admin.NET_AREAS
        for key, page in REMOTE_PAGES.items():
            with self.subTest(page=key):
                if page.areas & marked or page.local:
                    self.assertTrue(page.note)


if __name__ == '__main__':
    unittest.main()
