"""R53 (KOORDINATION, user wish: PoPT as a one-file exe): shipped read-only files (data/help, data/image, popt.png,
favicon.ico, gui/popt_logo_128.png) were read relative to the working folder; a one-file exe has them in
sys._MEIPASS - help, images, logo and icon were missing. cfg/bundled resolves: working folder, _MEIPASS, source.

  * TestResolve: the order, simulated one-file start (empty exe folder, files only in a fake _MEIPASS)
  * TestReaders: logo, help store and icon constants take the bundle when the exe folder has nothing
  * TestGuard: no program file reads one of these files around cfg.bundled (AST scan of every string literal)
"""
import ast
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from cfg import bundled as bd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def touch(base, rel, data=b'x'):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path) or base, exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)
    return path


class _OneFile(unittest.TestCase):
    """ cwd = an empty exe folder, sys._MEIPASS = a fake bundle, source folder hidden """

    def setUp(self):
        self.exe = tempfile.mkdtemp()
        self.mei = tempfile.mkdtemp()
        self.addCleanup(self._clean)
        old = os.getcwd()
        os.chdir(self.exe)
        self.addCleanup(os.chdir, old)
        for p in (mock.patch.object(sys, '_MEIPASS', self.mei, create=True),
                  mock.patch.object(bd, 'SOURCE_DIR', os.path.join(self.exe, 'no_source'))):
            p.start()
            self.addCleanup(p.stop)

    def _clean(self):
        import shutil
        shutil.rmtree(self.exe, ignore_errors=True)
        shutil.rmtree(self.mei, ignore_errors=True)


class TestResolve(_OneFile):
    def test_bundle_when_exe_folder_has_nothing(self):
        want = touch(self.mei, 'popt.png')
        self.assertEqual(bd.bundled('popt.png'), want)
        os.makedirs(os.path.join(self.mei, 'data', 'help', 'de'))
        self.assertEqual(bd.bundled_dir('data/help/'), os.path.join(self.mei, 'data/help') + '/')

    def test_own_file_in_exe_folder_wins(self):
        touch(self.mei, 'favicon.ico')
        touch(self.exe, 'favicon.ico')
        self.assertEqual(bd.bundled('favicon.ico'), 'favicon.ico')          # relative, as before

    def test_source_folder_last(self):
        src = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, src, True)
        want = touch(src, 'gui/popt_logo_128.png')
        with mock.patch.object(bd, 'SOURCE_DIR', src):
            self.assertEqual(bd.bundled('gui/popt_logo_128.png'), want)
            touch(self.mei, 'gui/popt_logo_128.png')
            self.assertEqual(bd.bundled('gui/popt_logo_128.png'), os.path.join(self.mei, 'gui/popt_logo_128.png'))

    def test_nothing_found_keeps_the_relative_path(self):
        self.assertEqual(bd.bundled('popt.png'), 'popt.png')
        self.assertEqual(bd.bundled_dir('data/image/gui_png'), 'data/image/gui_png')

    def test_script_start_without_meipass(self):
        with mock.patch.object(sys, '_MEIPASS', None):
            self.assertEqual(bd.bundled('popt.png'), 'popt.png')


class TestReaders(_OneFile):
    def test_logo_from_the_bundle(self):
        from gui import popt_logo as lg
        small = touch(self.mei, lg.LOGO_SMALL)
        full = touch(self.mei, lg.LOGO_FULL)
        self.assertEqual(lg.logo_file(64), small)
        self.assertEqual(lg.logo_file(256), full)

    def test_help_store_and_icon_constants_resolve_through_bundled(self):
        os.makedirs(os.path.join(self.mei, 'data', 'help', 'en'))
        for rel in ('data/image/APRS_icons', 'data/image/gui_png/conn_hist'):
            os.makedirs(os.path.join(self.mei, rel))
        import importlib
        from cfg import constant
        from cli.cli_help import help_store
        try:
            importlib.reload(constant)
            importlib.reload(help_store)
            self.assertEqual(help_store.SHIPPED_BASE, os.path.join(self.mei, 'data/help') + '/')
            self.assertEqual(constant.CFG_aprs_icon_path, os.path.join(self.mei, 'data/image/APRS_icons'))
            self.assertEqual(constant.CFG_gui_icon_path, os.path.join(self.mei, 'data/image/gui_png'))
            self.assertEqual(constant.CFG_gui_conn_hist_path, os.path.join(self.mei, 'data/image/gui_png/conn_hist'))
        finally:
            os.chdir(ROOT)
            with mock.patch.object(sys, '_MEIPASS', None):
                importlib.reload(constant)
                importlib.reload(help_store)


# every string literal naming a shipped file must sit inside bundled(...)/bundled_dir(...), or be a name the
# module itself passes through them (listed with the reason)
SHIPPED = ('data/help', 'data/image', 'gui_png', 'APRS_icons', 'popt.png', 'favicon.ico', 'popt_logo_128')
ALLOWED = {
    'cfg/bundled.py': 'the resolver itself',
    'tools/exe_hiddenimports.py': 'build script: source files of the bundle',
    'gui/popt_logo.py': 'LOGO_SMALL/LOGO_FULL, logo_file() reads them through bundled()',
}
PATH_RE = re.compile(r'^[\w./\\-]+$')         # a path: no spaces
SKIP_DIRS = {'tests', 'doc', 'doc-other', 'data', 'venv', '.venv', 'build', 'dist', '__pycache__', '.git'}


def _literals(tree):
    """ (node, inside a bundled call) for every str constant that is not a docstring """
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, 'value', None), ast.Constant):
                docs.add(id(first.value))
    out = []

    def visit(node, inside):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, 'attr', '')
            inside = inside or name in ('bundled', 'bundled_dir')
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            out.append((node, inside))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)
    visit(tree, False)
    return out


class TestGuard(unittest.TestCase):
    def test_no_reader_around_bundled(self):
        bad = []
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
                if rel in ALLOWED:
                    continue
                with open(path, encoding='utf-8') as f:
                    src = f.read()
                if not any(s in src for s in SHIPPED):
                    continue
                for node, inside in _literals(ast.parse(src)):
                    text = node.value
                    if inside or not any(s in text for s in SHIPPED) or not PATH_RE.match(text):
                        continue                    # texts with spaces: log lines and messages, not paths
                    bad.append(f'{rel}:{node.lineno}: {text!r}')
        self.assertEqual(bad, [], 'read shipped files through cfg.bundled.bundled()/bundled_dir()')

    def test_guard_sees_a_bare_path(self):
        tree = ast.parse("img = get_image('popt.png')\nok = get_image(bundled('popt.png'))\n")
        found = [(n.value, inside) for n, inside in _literals(tree) if 'popt.png' in n.value]
        self.assertEqual(found, [('popt.png', False), ('popt.png', True)])


if __name__ == '__main__':
    unittest.main()
