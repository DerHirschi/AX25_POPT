"""R59 (DEV-TNC, KOORDINATION>TNC-27/28): ax25.ax25_ports loads no port driver on import (PEP 562).

A submodule (port_limits, telnet.config, mesh.config ...) is importable without the drivers; AX25DeviceTAB,
the classes and is_linux/is_macos stay as package names, loaded on first access; core/port_manager gets the
same table, in the same order, at the same point of the start; unknown names raise AttributeError (so
'from ax25.ax25_ports import <submodule>' and mock.patch keep working); the frozen exe finds every driver.
Every import check runs in a fresh process (an empty temporary cwd: PoPT's logger creates data/logs there).
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PKG_DIR = os.path.join(ROOT, 'ax25', 'ax25_ports')
DRIVER_PREFIX = 'ax25.ax25_ports.ax25Port'

LINUX_TYPES = ['KISSTCP', 'KISSSER', '6PACK', 'AXIP', 'AX25KERNEL', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL',
               'AGWPE-TCP', 'TELNET', 'MESHTASTIC', 'MESHCORE', 'TNC2-EMU', 'INTERN']
CLASSES = {'KISSTCP': ('ax25Port_KISS', 'KissTCP'), 'KISSSER': ('ax25Port_KISS', 'KISSSerial'),
           '6PACK': ('ax25Port_6PACK', 'SixPackSerial'), 'AXIP': ('ax25Port_AXIP', 'AXIP'),
           'AX25KERNEL': ('ax25Port_AX25Kernel', 'AX25KernelDEV'),
           'TNC-EMU-TCP-SRV': ('ax25Port_TNC_EMU', 'TNC_EMU_TCP_SRV'),
           'TNC-EMU-TCP-CL': ('ax25Port_TNC_EMU', 'TNC_EMU_TCP_CL'),
           'AGWPE-TCP': ('ax25Port_AGWPE_TCP', 'AGWPE_TCP'), 'TELNET': ('ax25Port_Telnet', 'TelnetPort'),
           'MESHTASTIC': ('ax25Port_Meshtastic', 'MeshtasticPort'),
           'MESHCORE': ('ax25Port_MeshCore', 'MeshCorePort'), 'TNC2-EMU': ('ax25Port_TNC2EMU', 'TNC2EMUPort'),
           'INTERN': ('ax25Port_Intern', 'InternPort')}
# the order the drivers were imported in before R59 (old __init__), kept for the start
DRIVER_ORDER = ['AGWPE_TCP', 'AX25Kernel', 'AXIP', 'KISS', '6PACK', 'TNC_EMU', 'Telnet', 'Meshtastic', 'MeshCore',
                'TNC2EMU', 'Intern']


def expected_types() -> list:
    from fnc.os_fnc import is_linux, is_macos
    return [t for t in LINUX_TYPES if t != 'AX25KERNEL' or (is_linux() and not is_macos())]


def run(code: str) -> dict:
    """ code in a fresh interpreter (repo root on sys.path, empty cwd); its last stdout line is JSON """
    with tempfile.TemporaryDirectory() as cwd:
        env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        res = subprocess.run([sys.executable, '-I', '-c', f'import sys, json\nsys.path.insert(0, {ROOT!r})\n{code}'],
                             cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if res.returncode != 0 or not res.stdout.strip():
        raise AssertionError(f'rc={res.returncode}: {res.stderr.decode(errors="replace")[-800:]}')
    return json.loads(res.stdout.decode().strip().splitlines()[-1])


LOADED = 'print(json.dumps([m for m in sys.modules if m.startswith(("ax25.", "UserDB", "core.", "cli."))]))'


class TestSubmodulesWithoutDrivers(unittest.TestCase):
    def test_submodules_load_no_driver(self):
        for mod in ('ax25.ax25_ports.port_limits', 'ax25.ax25_ports.telnet.config', 'ax25.ax25_ports.mesh.config',
                    'ax25.ax25_ports.serial_opt'):
            loaded = run(f'import {mod}\n{LOADED}')
            self.assertEqual([m for m in loaded if m.startswith(DRIVER_PREFIX)], [], mod)
            self.assertEqual([m for m in loaded if m.startswith('UserDB')], [], mod)

    def test_port_types_load_no_driver(self):
        res = run('import ax25.ax25_ports as p\n'
                  'print(json.dumps([list(p.PORT_TYPES), [m for m in sys.modules if m.startswith("ax25.ax25_ports.ax25Port")]]))')
        self.assertEqual(res, [expected_types(), []])


class TestTable(unittest.TestCase):
    def test_types_order_classes_and_one_object(self):
        import importlib
        import ax25.ax25_ports as pkg
        tab = pkg.AX25DeviceTAB
        self.assertEqual(list(tab), expected_types())
        for typ in tab:
            mod, cls = CLASSES[typ]
            self.assertIs(tab[typ], getattr(importlib.import_module(f'ax25.ax25_ports.{mod}'), cls), typ)
        from ax25.ax25_ports import AX25DeviceTAB
        self.assertIs(AX25DeviceTAB, tab)
        self.assertEqual(pkg.PORT_TYPES, tuple(tab))

    def test_port_manager_same_table_same_order(self):
        # KOORDINATION>TNC-28: after its import port_manager holds every port type in the order of before, in the
        # same dict; the drivers were loaded by that import, in the old order
        res = run('import core.port_manager as pm\nimport ax25.ax25_ports as p\n'
                  'order = [m[len("ax25.ax25_ports.ax25Port_"):] for m in sys.modules '
                  'if m.startswith("ax25.ax25_ports.ax25Port_")]\n'
                  'print(json.dumps([list(pm.AX25DeviceTAB), pm.AX25DeviceTAB is p.AX25DeviceTAB, order]))')
        types, same, order = res
        self.assertEqual(types, expected_types())
        self.assertTrue(same)
        self.assertEqual([m for m in order if m in DRIVER_ORDER], DRIVER_ORDER)


class TestNames(unittest.TestCase):
    def test_old_names_and_submodules(self):
        from ax25.ax25_ports import AXIP, InternPort, TNC2EMUPort, is_linux, is_macos, ax25Port, dama_master
        from ax25.ax25_ports.ax25Port_AXIP import AXIP as axip
        self.assertIs(AXIP, axip)
        self.assertTrue(callable(is_linux) and callable(is_macos))
        self.assertEqual(ax25Port.__name__, 'ax25.ax25_ports.ax25Port')
        self.assertEqual(dama_master.__name__, 'ax25.ax25_ports.dama_master')
        self.assertTrue(InternPort and TNC2EMUPort)

    def test_unknown_name_attribute_error(self):
        import ax25.ax25_ports as pkg
        with self.assertRaises(AttributeError):
            getattr(pkg, 'NoSuchPortName')
        self.assertFalse(hasattr(pkg, 'NoSuchPortName'))
        with self.assertRaises(ImportError):
            exec('from ax25.ax25_ports import NoSuchPortName', {})
        # mock.patch: a missing name stays an error, a submodule attribute is reached through the package
        with self.assertRaises(AttributeError):
            with mock.patch('ax25.ax25_ports.NoSuchPortName', 1):
                pass
        with mock.patch('ax25.ax25_ports.port_limits.__doc__', 'x'):
            from ax25.ax25_ports import port_limits
            self.assertEqual(port_limits.__doc__, 'x')
        self.assertIn('AX25DeviceTAB', dir(pkg))


class TestSource(unittest.TestCase):
    def test_init_imports_no_driver(self):
        with open(os.path.join(PKG_DIR, '__init__.py'), encoding='utf8') as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                self.assertFalse(node.level and str(node.module or '').startswith('ax25Port'), node.module)
                self.assertFalse(str(node.module or '').startswith(DRIVER_PREFIX), node.module)
            if isinstance(node, ast.Import):
                self.assertFalse(any(a.name.startswith(DRIVER_PREFIX) for a in node.names))

    def test_drivers_take_nothing_from_the_package(self):
        # 'from ax25.ax25_ports import AX25DeviceTAB' in a driver would load every driver from inside one
        lazy = {'AX25DeviceTAB', 'PORT_TYPES'} | {cls for _mod, cls in CLASSES.values()}
        for name in sorted(os.listdir(PKG_DIR)):
            if not (name.startswith('ax25Port') and name.endswith('.py')):
                continue
            with open(os.path.join(PKG_DIR, name), encoding='utf8') as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module == 'ax25.ax25_ports' or
                                                         (node.level == 1 and not node.module)):
                    self.assertFalse({a.name for a in node.names} & lazy, f'{name}: {ast.dump(node)}')

    def test_frozen_exe_finds_every_driver(self):
        sys.path.insert(0, os.path.join(ROOT, 'tools'))
        try:
            import exe_hiddenimports
        finally:
            sys.path.remove(os.path.join(ROOT, 'tools'))
        hidden = set(exe_hiddenimports.hidden_imports(ROOT))
        drivers = {f'ax25.ax25_ports.{mod}' for mod, _cls in CLASSES.values()}
        self.assertEqual(drivers - hidden, set())


if __name__ == '__main__':
    unittest.main()
