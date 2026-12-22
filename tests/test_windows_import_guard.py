"""
KOORDINATION>AX25-49 (DEV-Cleanup CLEANUP>KOORDINATION-60 P1): since 5646f074 PoPT did not start on Windows,
ax25Port_AX25Kernel imported fcntl at module level and ax25/ax25_ports/__init__ and cfg/schema/ax25 import it.
1. With the Linux-only modules blocked (sys.modules[name] = None, as on Windows) the core and the schema import.
2. Guard: no module outside tests imports a Linux-only module at module level outside a branch (try/if), except
   the Linux-only GPIO backends in LINUX_ONLY_MODULES, and those only lazily (never at module level elsewhere).
"""
import ast
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSIX_ONLY = ('fcntl', 'termios', 'pty', 'tty', 'grp', 'pwd', 'resource', 'crypt', 'spwd', 'nis', 'syslog')
SKIP_DIRS = {'tests', 'tools', '.git', 'data', 'venv', '.venv', '__pycache__', 'doc', 'build', 'dist'}
# modules that run on Linux only and are imported only inside a function (poptGPIO/gpio_backend.select_backend)
LINUX_ONLY_MODULES = {'poptGPIO/gpio_ioctl.py': 'poptGPIO.gpio_ioctl', 'poptGPIO/gpio_gpiod.py': 'poptGPIO.gpio_gpiod'}


def _sources():
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith('.py'):
                path = os.path.join(root, name)
                yield os.path.relpath(path, ROOT).replace(os.sep, '/'), path


def _top_imports(tree):
    """ (lineno, module) of the imports at module level, outside try/if/def """
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                yield node.lineno, a.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.lineno, node.module


class TestWindowsImport(unittest.TestCase):
    def test_core_and_schema_import_without_linux_only_modules(self):
        code = ('import sys\n'
                f'for m in {POSIX_ONLY!r}:\n'
                '    sys.modules[m] = None\n'
                "sys.path.insert(0, '.')\n"
                'import cli\n'
                'import cfg.cfg_schema, cfg.schema.ax25\n'
                'import ax25.ax25_ports\n'
                'import core.popt_core\n'
                "print('IMPORT-OK')\n")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True,
                             timeout=120)
        self.assertIn('IMPORT-OK', res.stdout, res.stderr[-3000:])


class TestNoLinuxOnlyImportAtModuleLevel(unittest.TestCase):
    def test_guard(self):
        found = []
        for rel, path in _sources():
            with open(path, encoding='utf-8') as f:
                try:
                    tree = ast.parse(f.read(), filename=rel)
                except SyntaxError:
                    continue
            for lineno, module in _top_imports(tree):
                top = module.split('.')[0]
                if top in POSIX_ONLY and rel not in LINUX_ONLY_MODULES:
                    found.append(f'{rel}:{lineno} import {module}')
                if module in LINUX_ONLY_MODULES.values() and rel not in LINUX_ONLY_MODULES:
                    found.append(f'{rel}:{lineno} imports the Linux-only {module} at module level')
        self.assertEqual(found, [], 'import it inside a function or in try/except ImportError')

    def test_the_linux_only_list_is_current(self):
        for rel in LINUX_ONLY_MODULES:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), f'{rel} gone: remove it from LINUX_ONLY_MODULES')


if __name__ == '__main__':
    unittest.main()
