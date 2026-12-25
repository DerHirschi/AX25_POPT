"""
R65 (DEV-GUI): ui_access.mirror_of() without a main window hands out a local CfgMirror. It must not cache: its
config may change without a new area version (a getter patched by a test), and the windows read over it since
the S2 rest (R65 A) - a cached copy gave the exit window the time limit of an earlier test.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.guiMain import ui_access


class TestLocalMirror(unittest.TestCase):

    def setUp(self):
        p = mock.patch.object(ui_access, '_LOCAL_MIRROR', [])
        p.start()
        self.addCleanup(p.stop)

    def test_a_patched_getter_is_read_again(self):
        mirror = ui_access.mirror_of(SimpleNamespace())
        self.assertIs(ui_access.mirror_of(None), mirror)                  # one local mirror
        with mock.patch.object(POPT_CFG, 'get_CFG_by_key', return_value={'disconnect_timeout': 25}):
            self.assertEqual(mirror.get_CFG_by_key('shutdown_cfg'), {'disconnect_timeout': 25})
        with mock.patch.object(POPT_CFG, 'get_CFG_by_key', return_value={'disconnect_timeout': 40}):
            self.assertEqual(mirror.get_CFG_by_key('shutdown_cfg'), {'disconnect_timeout': 40})

    def test_copies_not_shared(self):
        mirror = ui_access.mirror_of(None)
        with mock.patch.object(POPT_CFG, 'get_CFG_by_key', return_value={'a': [1]}):
            first = mirror.get_CFG_by_key('shutdown_cfg')
            first['a'].append(2)
            self.assertEqual(mirror.get_CFG_by_key('shutdown_cfg'), {'a': [1]})


if __name__ == '__main__':
    unittest.main()
