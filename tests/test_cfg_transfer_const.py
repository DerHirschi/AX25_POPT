import cli  # noqa: F401
"""
R60: cfg/cfg_transfer_const.py - the names the settings page takes from the config export/import - is pure at import
and the very same objects as in cfg/cfg_transfer.py; the page no longer imports cfg/cfg_transfer.
"""
import ast
import os
import unittest

from cfg import cfg_transfer, cfg_transfer_const
from tests.test_import_allowed_pure import ROOT, violations
from tests import test_ui_port_arch_s2 as S2

NAMES = ('MODE_MERGE', 'MODE_REPLACE', 'MODES', 'SECTIONS')


class TestTransferConst(unittest.TestCase):
    def test_same_objects(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertIs(getattr(cfg_transfer, name), getattr(cfg_transfer_const, name))
        self.assertEqual(list(cfg_transfer.SECTIONS)[:2], ['stations', 'ports'])

    def test_pure(self):
        self.assertTrue(S2.import_allowed('cfg.cfg_transfer_const'))
        self.assertEqual(violations('cfg.cfg_transfer_const'), [])
        self.assertNotEqual(violations('cfg.cfg_transfer'), [])         # counter-check: the full module is not

    def test_page_imports_only_the_constants(self):
        for name in ('model.py', 'tab.py'):
            path = os.path.join(ROOT, 'gui', 'settings', 'cfg_transfer', name)
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read())
            mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
            froms = {(n.module, a.name) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
            with self.subTest(name):
                self.assertNotIn('cfg.cfg_transfer', mods)
                self.assertNotIn(('cfg', 'cfg_transfer'), froms)


if __name__ == '__main__':
    unittest.main()
