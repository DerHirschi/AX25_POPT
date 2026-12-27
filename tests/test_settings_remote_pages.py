"""
PRIO 98 #6 (list check #9, R72): gui/settings/remote_pages.REMOTE_PAGES names every page of the settings window with
what a remote admin gets there. The test needs every page in the list and no page left over (the keys of
SettingsMain._win_tab, read from the source, no Tk), every core command and config area a page writes, and the
kind and the 'local' writes as the core's net_admin tables say them.
DEV-GUI (review of the draft): the commands are looked for in the page's modules AND every module they import below
gui/settings and gui/prp (the PRP page writes its keys through gui/prp/ui_key_proxy.py and its console through
prp_shell_section.py, MCast reloads through mcast_link.py, the web pages apply through web_apply.py) - as string
constants, docstrings left out (core_link.py names commands there as examples). cfg.set / cfg.set_many of
cfg_write.py are the way of every area, so they count as areas, not as writes.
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
_NAME = re.compile(r'[a-z_0-9]+\.[a-z_0-9]+')
HELPER_ROOTS = ('gui/settings/', 'gui/prp/')         # the modules a page's own modules import that count as the page
GENERIC = frozenset({'cfg.set', 'cfg.set_many'})     # cfg_write.py: the way of every area (Page.areas)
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


def _own_files(page) -> list:
    files = []
    for name in page.modules:
        path = os.path.join(SETTINGS, name)
        files += sorted(os.path.join(r, f) for r, _d, fs in os.walk(path) for f in fs if f.endswith('.py')) \
            if os.path.isdir(path) else [path]
    return [os.path.normpath(f) for f in files]


def _module_file(name):
    path = os.path.join(ROOT, *name.split('.'))
    for cand in (path + '.py', os.path.join(path, '__init__.py')):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return None


def _gui_imports(path) -> set:
    out = set()
    for node in ast.walk(ast.parse(_read(path))):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith('gui'):
            for alias in node.names:
                found = _module_file(f'{node.module}.{alias.name}') or _module_file(node.module)
                if found:
                    out.add(found)
        elif isinstance(node, ast.Import):
            out.update(f for f in (_module_file(a.name) for a in node.names if a.name.startswith('gui.')) if f)
    return out


def page_files(page) -> list:
    """ the page's own modules and, transitively, what they import below HELPER_ROOTS """
    roots = tuple(os.path.normpath(os.path.join(ROOT, r)) + os.sep for r in HELPER_ROOTS)
    seen = _own_files(page)
    todo = list(seen)
    while todo:
        for found in sorted(_gui_imports(todo.pop())):
            if found not in seen and found.startswith(roots):
                seen.append(found)
                todo.append(found)
    return seen


def _strings(path) -> list:
    """ the string constants of a module, docstrings left out """
    tree = ast.parse(_read(path))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body \
                and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
            docs.add(id(node.body[0].value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docs]


def _source(page) -> str:
    return '\n'.join(_read(f) for f in _own_files(page))


def scanned(page) -> tuple:
    """ (core commands, config areas) the page's modules and their helpers name - areas through the cfg_tx
        setters of the page's own modules """
    commands = {s for f in page_files(page) for s in _strings(f) if _NAME.fullmatch(s) and s in COMMANDS}
    areas = set()
    for setter in _SETTER.findall(_source(page)):
        known = WRITER_AREAS.get(setter)
        if isinstance(known, tuple):
            areas.update(a for a in known if a not in GUI_AREAS)
    return commands - GENERIC, areas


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
                # an area module that did not load leaves its commands out of COMMANDS: said here, not hidden
                self.assertEqual(sorted(w for w in page.writes if w not in COMMANDS), [])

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

    def test_converse_says_its_endpoints(self):
        """ RECHTE>GUI-6 (S1, R73): the converse page writes net endpoints (TCP server, partner addresses,
        to_radio) - its note says Notice and step-up after the switch, switching off is free """
        note = REMOTE_PAGES['converse_settings'].note
        for word in ('Netz-Endpunkte', 'Step-up', 'Ausschalten frei'):
            self.assertIn(word, note)


if __name__ == '__main__':
    unittest.main()
