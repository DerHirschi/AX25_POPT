""" core/ui_port/areas.py: area modules are loaded once, a broken one is logged and left out (KOORDINATION>CORE-66) """
import sys
import types
import unittest

from core.ui_port import areas


class TestAreaLoader(unittest.TestCase):
    def tearDown(self):
        for name in ('zz_ok_area', 'zz_bad_area'):
            sys.modules.pop(name, None)
            areas._loaded.pop(name, None)

    def test_loaded_once(self):
        sys.modules['zz_ok_area'] = types.ModuleType('zz_ok_area')
        self.assertEqual(areas.load(['zz_ok_area']), {'zz_ok_area': ''})
        self.assertEqual(areas.load(['zz_ok_area']), {})

    def test_broken_module_is_logged_not_raised(self):
        with self.assertLogs(level='ERROR') as log:
            got = areas.load(['zz_bad_area'])
        self.assertIn('ModuleNotFoundError', got['zz_bad_area'])
        self.assertIn('zz_bad_area', log.output[0])

    def test_area_modules_import(self):
        self.assertEqual({m: e for m, e in areas.load().items() if e}, {})
