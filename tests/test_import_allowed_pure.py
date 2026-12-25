"""
Pure modules in the S2 ratchet's IMPORT_ALLOWED (APRS-56, KOORDINATION>TESTWACHE, R58).

IMPORT_ALLOWED (tests/test_ui_port_arch_s2.py) is IMPORT_ALLOWED_LEGACY, the reasoned exceptions of R56 that may
only shrink, joined with IMPORT_PURE. A module goes into IMPORT_PURE only when this test proves for it, transitively
over everything its import loads:

- no side effect of the import: no thread started, no logging handler added, no atexit callback, no environment
  variable changed, no file written (relative to cwd, a fresh empty directory), no error;
- no Tk: neither tkinter / _tkinter nor a module of gui/ is loaded;
- no core state: every module of the core packages the import loads is itself pure (IMPORT_PURE), a constant
  module (IMPORT_ALLOWED_SUFFIXES), a config area (cfg.<area>_cfg), a string table or a package (its __init__,
  whose own imports and effects are checked the same way) - never a legacy exception
  (cfg.popt_config, UserDB, the logger) or other core runtime; no loaded module of the repository holds an open
  file, socket, lock, thread, queue, database connection or Tk object as a global, defines a core singleton name
  (SINGLETONS, handler names, POPT_CFG, USER_DB) or rebinds a global in a function (`global`).

Each module is imported in a fresh process (tests/import_pure_probe.py). Counter-cases in this file: a module
importing tkinter, one holding a core singleton, one pulling in cfg.popt_config, one starting a thread are refused.
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import test_ui_port_arch_s2 as S2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PROBE = os.path.join(ROOT, 'tests', 'import_pure_probe.py')
TK_MODULES = ('tkinter', '_tkinter')
STATE_NAMES = frozenset(S2.SINGLETONS | S2.HANDLER_NAMES | {'POPT_CFG', 'USER_DB'})


# R60 (KOORDINATION>CONFIG-99, step 0; general, port_stat, printer, bbs pure since step 1): the prefix cfg.schema is free in the ratchet (IMPORT_ALLOWED_PREFIXES), so every
# schema module must be pure. These were not when the check came: the list only shrinks (a module that became pure
# must leave it, a new impure one fails). Owners: KOORDINATION>CONFIG-99 2./3.
KNOWN_IMPURE_SCHEMA_R60 = frozenset()    # empty since R60 (net_inventory: catalog_const); it stays empty
KNOWN_IMPURE_SCHEMA = KNOWN_IMPURE_SCHEMA_R60


def schema_modules(root: str = ROOT) -> list:
    """ cfg.schema and every module file below cfg/schema/ (read from the folder, nothing imported) """
    out = []
    for top, dirs, files in os.walk(os.path.join(root, 'cfg', 'schema')):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__')
        rel = os.path.relpath(top, root).replace(os.sep, '.')
        for name in sorted(files):
            if name.endswith('.py'):
                out.append(rel if name == '__init__.py' else f'{rel}.{name[:-3]}')
    return out


def impure_schema(root: str = ROOT, pure=None) -> dict:
    """ {schema module: its violations} of the schema modules that are not pure """
    return {m: v for m in schema_modules(root) for v in [violations(m, root, pure)] if v}


def probe(module: str, root: str = ROOT) -> dict:
    with tempfile.TemporaryDirectory() as cwd:
        env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        res = subprocess.run([sys.executable, '-I', PROBE, module, root], cwd=cwd, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if res.returncode != 0 or not res.stdout.strip():
        return {'error': f'probe rc={res.returncode}: {res.stderr.decode(errors="replace")[-400:]}'}
    return json.loads(res.stdout.decode().strip().splitlines()[-1])


def transitive_ok(module: str, pure=None) -> bool:
    """ may a module of the core packages be loaded by a pure module """
    pure = S2.IMPORT_PURE | S2.IMPORT_PURE_DEPS if pure is None else pure
    if module.split('.')[0] not in S2.CORE_PACKAGES or module in pure:
        return True
    if module in S2.IMPORT_ALLOWED_LEGACY:
        return False
    if module == 'cfg.schema' or module.startswith('cfg.schema.'):
        # R62 (KOORDINATION>CONFIG-102): the schema modules are proven one by one (test_schema_prefix_pure);
        # what they load themselves is still checked here, module by module
        return module not in KNOWN_IMPURE_SCHEMA
    last = module.rsplit('.', 1)[-1]
    if last.endswith(S2.IMPORT_ALLOWED_SUFFIXES) or module.startswith('cfg.string_tab'):
        return True
    return module.startswith('cfg.') and module.count('.') == 1 and last.endswith('_cfg')


def _source(module: str, root: str):
    base = os.path.join(root, *module.split('.'))
    for path in (base + '.py', os.path.join(base, '__init__.py')):
        if os.path.isfile(path):
            with open(path, encoding='utf-8', errors='replace') as f:
                return f.read()
    return None


def _is_package(module: str, root: str) -> bool:
    return os.path.isfile(os.path.join(root, *module.split('.'), '__init__.py'))


def static_state(module: str, root: str = ROOT) -> list:
    """ core state in the source: a singleton name defined at module level, a `global` rebinding """
    src = _source(module, root)
    if src is None:
        return []
    tree = ast.parse(src)
    out = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else [])
        out += [f'{module}:{node.lineno} defines {t.id}' for t in targets
                if isinstance(t, ast.Name) and t.id in STATE_NAMES]
    out += [f'{module}:{n.lineno} global {", ".join(n.names)}' for n in ast.walk(tree) if isinstance(n, ast.Global)]
    return out


def violations(module: str, root: str = ROOT, pure=None) -> list:
    """ why module is not pure; [] = it is """
    pure = S2.IMPORT_PURE | S2.IMPORT_PURE_DEPS if pure is None else pure
    r = probe(module, root)
    out = []
    if r.get('error'):
        return [f'import: {r["error"]}']
    mods = r.get('modules', [])
    if module not in mods:
        return [f'import: {module} not loaded by the probe']
    out += [f'loads {m}' for m in mods if m.split('.')[0] in TK_MODULES or m == 'gui' or m.startswith('gui.')]
    out += [f'loads core runtime {m}' for m in mods if not transitive_ok(m, pure | {module})
            and not _is_package(m, root)]     # a package's __init__: its own imports and effects count above
    for key, what in (('threads', 'thread'), ('env', 'environment'), ('files', 'file')):
        out += [f'{what} {v}' for v in r.get(key) or []]
    if r.get('handlers'):
        out.append(f'{r["handlers"]} logging handler(s)')
    if r.get('atexit'):
        out.append(f'{r["atexit"]} atexit callback(s)')
    for name, held in sorted((r.get('held') or {}).items()):
        out += [f'{name} holds {h}' for h in held]
    for m in mods:
        if m.split('.')[0] in S2.CORE_PACKAGES:
            out += static_state(m, root)
    return out


class TestImportAllowedPure(unittest.TestCase):

    def test_allowed_is_legacy_and_pure(self):
        self.assertEqual(S2.IMPORT_ALLOWED, S2.IMPORT_ALLOWED_LEGACY | S2.IMPORT_PURE)
        self.assertFalse(S2.IMPORT_ALLOWED_LEGACY & S2.IMPORT_PURE)
        self.assertFalse(S2.IMPORT_PURE_DEPS & (S2.IMPORT_PURE | S2.IMPORT_ALLOWED_LEGACY))

    def test_deps_free_no_gui_import(self):
        """ CONFIG-94 A: a module of IMPORT_PURE_DEPS may be loaded by a pure module, a GUI import of it counts """
        for module in sorted(S2.IMPORT_PURE_DEPS):
            with self.subTest(module):
                self.assertFalse(S2.import_allowed(module))
                self.assertEqual(S2.scan_source(f'from {module} import x\n', 'gui/x.py'), {'runtime_import': 1})
        # counter-check: the same import of an IMPORT_PURE module does not count
        self.assertEqual(S2.scan_source('from cfg.log_helpers import x\n', 'gui/x.py'), {})

    def test_pure_names_only(self):
        """ CONFIG-98: of a lazy package only the listed names are free, each package proven pure """
        self.assertFalse(set(S2.IMPORT_PURE_NAMES) & (S2.IMPORT_ALLOWED | S2.IMPORT_PURE_DEPS))
        self.assertEqual(S2.scan_source('from ax25.ax25_ports import PORT_TYPES\n', 'gui/x.py'), {})
        for src in ('from ax25.ax25_ports import AX25DeviceTAB\n', 'from ax25.ax25_ports import PORT_TYPES, KissTCP\n',
                    'from ax25.ax25_ports import ax25Port_KISS\n', 'import ax25.ax25_ports\n',
                    'import ax25.ax25_ports as p\n'):
            with self.subTest(src):
                self.assertEqual(S2.scan_source(src, 'gui/x.py'), {'runtime_import': 1})
        for module in sorted(S2.IMPORT_PURE_NAMES):
            with self.subTest(module):
                self.assertEqual(violations(module), [])

    def test_legacy_only_shrinks(self):
        # the reasoned exceptions of R56 (772ca65fe): new entries go to IMPORT_PURE and need the proof below
        r56 = {'cfg.cfg_mirror', 'cfg.log_helpers', 'cfg.logger_config', 'cfg.constant', 'cfg.default_config',
               'cfg.bundled', 'cfg.units', 'cfg.port_kind', 'cfg.settings_page', 'cfg.notify_category_tr',
               'cfg.popt_config', 'UserDB.UserDBmain', 'fnc.str_fnc', 'fnc.loc_fnc', 'fnc.ax25_fnc',
               'fnc.mon_decode', 'fnc.gui_fnc', 'ax25.ax25_ports.port_limits', 'ax25.ax25_ports.telnet.config',
               'ax25.ax25_ports.mesh.config', 'ax25.ax25_ports.tnc_emu.config', 'ax25.ax25_ports.mcast.limits',
               'core.routing.config', 'ax25.ax25_l3.eax_config'}
        self.assertEqual(sorted(S2.IMPORT_ALLOWED_LEGACY - r56), [])

    def test_schema_prefix_pure(self):
        """ R60 step 0: the free prefix cfg.schema holds only pure modules, except the shrinking list """
        self.assertIn('cfg.schema', S2.IMPORT_ALLOWED_PREFIXES)
        self.assertLessEqual(KNOWN_IMPURE_SCHEMA, KNOWN_IMPURE_SCHEMA_R60)         # only shrinks
        modules = schema_modules()
        self.assertIn('cfg.schema', modules)
        self.assertIn('cfg.schema.notify', modules)
        self.assertLessEqual(KNOWN_IMPURE_SCHEMA, set(modules), 'a listed module is gone: take it out')
        impure = impure_schema()
        for module in modules:
            with self.subTest(module):
                if module in KNOWN_IMPURE_SCHEMA:
                    self.assertIn(module, impure, f'{module} is pure now: take it out of KNOWN_IMPURE_SCHEMA')
                else:
                    self.assertEqual(impure.get(module, []), [], f'{module}: the cfg.schema prefix is free')

    def test_pure_modules_are_pure(self):
        for module in sorted(S2.IMPORT_PURE | S2.IMPORT_PURE_DEPS):
            with self.subTest(module):
                self.assertEqual(violations(module), [])


class TestPurityCheckRefuses(unittest.TestCase):
    """ counter-cases: modules written into a temporary package next to a copy of nothing but tests/ - the
    check must refuse each """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = cls.tmp.name
        os.makedirs(os.path.join(root, 'ax25aprs'))
        os.makedirs(os.path.join(root, 'cfg', 'schema'))
        files = {
            'cfg/schema/__init__.py': 'P = 1\n',
            'cfg/schema/ok_area.py': 'from cfg.schema import P\nENTRIES = ({"path": "x.y", "default": P},)\n',
            'cfg/schema/bad_area.py': 'from ax25aprs import other_runtime\nENTRIES = ()\n',
            'ax25aprs/__init__.py': '',
            'cfg/__init__.py': '',
            'cfg/popt_config.py': 'POPT_CFG = object()\n',
            'ax25aprs/ok_pure.py': 'LIMIT = 3\n\ndef check(x):\n    return x < LIMIT\n',
            'ax25aprs/ok_const.py': 'A = 1\n',
            'ax25aprs/ok_uses_const.py': 'from ax25aprs.ok_const import A\nB = A + 1\n',
            'ax25aprs/bad_tk.py': 'import tkinter\n',
            'ax25aprs/bad_tk_indirect.py': 'from ax25aprs import bad_tk\n',
            'ax25aprs/bad_singleton.py': 'READ_MARKS = {}\n',
            'ax25aprs/bad_global.py': '_N = 0\n\ndef bump():\n    global _N\n    _N += 1\n',
            'ax25aprs/bad_cfg.py': 'from cfg.popt_config import POPT_CFG\n',
            'ax25aprs/bad_thread.py': 'import threading\nthreading.Thread(target=lambda: __import__("time")'
                                      '.sleep(5), daemon=True).start()\n',
            'ax25aprs/bad_file.py': 'open("out.txt", "w").close()\n',
            'ax25aprs/bad_lock.py': 'import threading\nLOCK = threading.Lock()\n',
            'ax25aprs/bad_core.py': 'from ax25aprs import other_runtime\n',
            'ax25aprs/other_runtime.py': 'X = 1\n',
            'ax25aprs/uses_schema_ok.py': 'from cfg.schema import ok_area\n',
            'ax25aprs/uses_schema_bad.py': 'from cfg.schema import bad_area\n',
        }
        for rel, src in files.items():
            with open(os.path.join(root, rel), 'w') as f:
                f.write(src)
        cls.pure = frozenset({'ax25aprs.ok_pure', 'ax25aprs.ok_uses_const'})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _v(self, module):
        return violations(module, self.root, self.pure)

    def test_impure_schema_module_found(self):
        """ R60 step 0 counter-check: an impure schema module is found, a pure one and the package are not """
        self.assertEqual(schema_modules(self.root), ['cfg.schema', 'cfg.schema.bad_area', 'cfg.schema.ok_area'])
        found = impure_schema(self.root, self.pure)
        self.assertEqual(sorted(found), ['cfg.schema.bad_area'])
        self.assertIn('loads core runtime ax25aprs.other_runtime', found['cfg.schema.bad_area'])

    def test_schema_modules_transitive(self):
        """ R62: a module that loads proven schema modules passes; counter-check: an impure one turns it red, and a
            listed (known impure) schema module is not accepted as a dependency """
        self.assertEqual(self._v('ax25aprs.uses_schema_ok'), [])
        found = self._v('ax25aprs.uses_schema_bad')
        self.assertIn('loads core runtime ax25aprs.other_runtime', found)
        self.assertNotIn('loads core runtime cfg.schema.bad_area', found)      # the cause is named, not the area
        self.assertTrue(transitive_ok('cfg.schema.ok_area', frozenset()))
        with mock.patch(__name__ + '.KNOWN_IMPURE_SCHEMA', frozenset({'cfg.schema.ok_area'})):
            self.assertFalse(transitive_ok('cfg.schema.ok_area', frozenset()))
            self.assertIn('loads core runtime cfg.schema.ok_area', self._v('ax25aprs.uses_schema_ok'))

    def test_pure_ones_pass(self):
        self.assertEqual(self._v('ax25aprs.ok_pure'), [])
        self.assertEqual(self._v('ax25aprs.ok_uses_const'), [])

    def test_refused(self):
        expect = {'ax25aprs.bad_tk': 'loads tkinter', 'ax25aprs.bad_tk_indirect': 'loads tkinter',
                  'ax25aprs.bad_singleton': 'defines READ_MARKS', 'ax25aprs.bad_global': 'global _N',
                  'ax25aprs.bad_cfg': 'loads core runtime cfg.popt_config', 'ax25aprs.bad_thread': 'thread ',
                  'ax25aprs.bad_file': 'file out.txt', 'ax25aprs.bad_lock': 'holds LOCK',
                  'ax25aprs.bad_core': 'loads core runtime ax25aprs.other_runtime'}
        for module, part in expect.items():
            with self.subTest(module):
                found = self._v(module)
                self.assertTrue(any(part in v for v in found), found)


if __name__ == '__main__':
    unittest.main()
