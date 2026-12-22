""" Gap audit R42 P5 (KOORDINATION>WEB-14): the web pages are found in an executable build too, and a listener
without its pages says so instead of answering 404 for every page. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import sys
import tempfile
import unittest
from unittest import mock

from web import static_files
from web.server import WebListener
from tests.test_web_server import FakeSec, LOCAL, make_hook


def _pages(root: str, area: str = 'bbs') -> str:
    folder = os.path.join(root, 'web', 'static', area)
    os.makedirs(folder)
    with open(os.path.join(folder, 'index.html'), 'w', encoding='utf-8') as f:
        f.write('<!doctype html><title>t</title>')
    return os.path.join(root, 'web', 'static')


class TestStaticRoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        # the module file of a bundle without real files next to it (no web/static there)
        self.module_file = os.path.join(self.tmp, 'bundle', 'web', 'static_files.pyc')
        self.exe = os.path.join(self.tmp, 'PoPT', 'PoPT.exe')
        os.makedirs(os.path.dirname(self.exe))

    def frozen_windows(self, meipass=None):
        """ a frozen start on Windows, simulated: sys.frozen, sys._MEIPASS, sys.executable, no fcntl """
        patches = [mock.patch.object(sys, 'frozen', True, create=True),
                   mock.patch.object(sys, 'executable', self.exe),
                   mock.patch.object(sys, 'platform', 'win32'),
                   mock.patch.dict(sys.modules, {'fcntl': None})]
        if meipass is not None:
            patches.append(mock.patch.object(sys, '_MEIPASS', meipass, create=True))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_source_tree_has_the_pages(self):
        root = static_files.find_static_root()
        self.assertEqual(root, os.path.join(os.path.dirname(os.path.abspath(static_files.__file__)), 'static'))
        for area in ('bbs', 'sys'):
            self.assertIn('/index.html', static_files.load_area(area, root), area)

    def test_counter_check_module_folder_only_finds_nothing(self):
        """ Gegenprobe: the old way (only next to the module) has no pages in such a bundle """
        root = static_files.find_static_root(self.module_file)
        self.assertEqual(root, os.path.join(self.tmp, 'bundle', 'web', 'static'))
        self.assertEqual(static_files.load_area('bbs', root), {})

    def test_frozen_meipass(self):
        meipass = os.path.join(self.tmp, 'meipass')
        want = _pages(meipass)
        self.frozen_windows(meipass)
        self.assertEqual(static_files.find_static_root(self.module_file), want)
        self.assertIn('/', static_files.load_area('bbs', want))

    def test_frozen_next_to_the_exe(self):
        want = _pages(os.path.dirname(self.exe), 'sys')
        self.frozen_windows()
        self.assertEqual(static_files.find_static_root(self.module_file), want)

    def test_not_frozen_never_looks_next_to_the_interpreter(self):
        _pages(os.path.dirname(self.exe))
        with mock.patch.object(sys, 'executable', self.exe):
            self.assertNotIn(os.path.join(os.path.dirname(self.exe), 'web', 'static'),
                             static_files.static_roots(self.module_file))


class TestListenerWithoutPages(unittest.TestCase):
    def test_not_started_and_said(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL},
                               security=make_hook('bbs', FakeSec()), static_root=tmp.name)
        listener.cfg['port'] = 0
        with self.assertLogs('PoPT', level='ERROR') as logs:
            problem = listener.start()
        self.addCleanup(listener.stop)
        self.assertIn('web pages missing', problem)
        self.assertIsNone(listener.server)
        self.assertIn('web pages missing', '\n'.join(logs.output))

    def test_with_pages_starts(self):
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', FakeSec()))
        listener.cfg['port'] = 0
        self.assertEqual(listener.start(), '')
        self.addCleanup(listener.stop)


if __name__ == '__main__':
    unittest.main()
