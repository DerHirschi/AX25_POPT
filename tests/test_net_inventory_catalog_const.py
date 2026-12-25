import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-79 (R60): the net inventory constants live in core.net_inventory.catalog_const (pure, no
imports); core.net_inventory.catalog keeps every old name as the same object. The package __init__ loads nothing
at import (NetInventory/register_netrom at first use), so a pure submodule stays pure. """
import json
import os
import subprocess
import sys
import tempfile
import unittest

import core.net_inventory as pkg
from core.net_inventory import catalog, catalog_const, inventory

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _fresh(code: str) -> dict:
    with tempfile.TemporaryDirectory() as cwd:
        env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
        env['PYTHONPATH'] = ROOT
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        res = subprocess.run([sys.executable, '-c', code], cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=120)
    out = res.stdout.decode(errors='replace').strip().splitlines()
    if res.returncode != 0 or not out:
        raise AssertionError(f'rc={res.returncode}: {res.stderr.decode(errors="replace")[-1500:]}')
    return json.loads(out[-1])


def _public(mod) -> dict:
    return {k: v for k, v in vars(mod).items() if k.isupper() and not k.startswith('_')}


class TestSameObjects(unittest.TestCase):
    def test_every_name_same_object(self):
        const, cat = _public(catalog_const), _public(catalog)
        self.assertIn('AIS_DAY_MAX', const)
        self.assertIn('DEFAULTS', const)
        self.assertEqual(sorted(const), sorted(cat))
        for name, value in const.items():
            with self.subTest(name):
                self.assertIs(getattr(catalog, name), value)

    def test_known_values_unchanged(self):
        self.assertEqual(catalog.AIS_DAY_MAX, 10000)
        self.assertFalse(catalog.DEFAULTS['enabled'])
        self.assertEqual(catalog.SRC, frozenset(catalog.HOW))

    def test_config_reads_the_same_defaults(self):
        from cfg import net_inventory_cfg as nic
        self.assertIs(nic._CATALOG_DEFAULTS, catalog_const.DEFAULTS)
        self.assertEqual(nic._AIS_DAY_MAX, catalog_const.AIS_DAY_MAX)


class TestPackageLazy(unittest.TestCase):
    def test_old_package_names(self):
        self.assertIs(pkg.NetInventory, inventory.NetInventory)
        self.assertIs(pkg.register_netrom, inventory.register_netrom)
        from core.net_inventory import NetInventory, register_netrom
        self.assertIs(NetInventory, inventory.NetInventory)
        self.assertIs(register_netrom, inventory.register_netrom)
        with self.assertRaises(AttributeError):
            pkg.NO_SUCH_NAME  # noqa: B018

    def test_const_import_loads_only_itself(self):
        got = _fresh("import json, sys\n"
                     "import core.net_inventory.catalog_const as c\n"
                     "print(json.dumps(sorted(m for m in sys.modules if m.startswith(('core', 'cfg', 'fnc')))))\n")
        self.assertEqual(got, ['core', 'core.net_inventory', 'core.net_inventory.catalog_const'])

    def test_catalog_import_loads_no_inventory(self):
        got = _fresh("import json, sys\n"
                     "from core.net_inventory.catalog import AIS_DAY_MAX, DEFAULTS\n"
                     "print(json.dumps(sorted(m for m in sys.modules if m.startswith('core.net_inventory'))))\n")
        self.assertEqual(got, ['core.net_inventory', 'core.net_inventory.catalog',
                               'core.net_inventory.catalog_const'])

    def test_pure_by_the_proof(self):
        from tests.test_import_allowed_pure import violations
        for module in ('core.net_inventory.catalog_const', 'core.net_inventory.catalog'):
            with self.subTest(module):
                self.assertEqual(violations(module), [])


if __name__ == '__main__':
    unittest.main()
