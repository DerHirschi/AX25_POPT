"""
Guard for the executable build (tools/exe_hiddenimports.py, doc/exe/exe_bau.md): every module PoPT imports by
name at run time must be in the hidden imports, and the shipped auto-py-to-exe template must be up to date.

A new dynamic import (importlib.import_module, __import__, pkgutil, spec_from_file_location) in a file not
listed in DYNAMIC_SITES fails test_no_unknown_dynamic_import_site: check that the script finds its targets,
add a resolver below and the file to DYNAMIC_SITES.
"""
import ast
import os
import sys
import unittest


def _root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _root()
if os.path.join(ROOT, 'tools') not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, 'tools'))

import exe_hiddenimports as exe  # noqa: E402

# files with a dynamic import -> where its module names come from (checked in test_targets_covered)
DYNAMIC_SITES = {
    'ax25/ax25_ports/__init__.py': '_PORT_TYPES, _IMPORT_ORDER (lazy port drivers, R59)',
    'cfg/cfg_schema.py': 'cfg.schema areas (pkgutil)',
    'cfg/cfg_transfer.py': 'IMPORT_WEAKER_MODES normalizers',
    'cli/__init__.py': '_FRONTENDS',
    'core/db_nightjob.py': 'constant names',
    'core/statistics/hub.py': 'DEFAULT_PROVIDERS',
    'core/ui_port/areas.py': 'AREA_MODULES',
    'core/wizard/wizard_ui_port.py': 'APPLY (_apply_of module names)',
    'games/registry.py': '_GAME_MODULES',
    'gui/guiMain/guiMain_QsoExportWin.py': 'constant names',
    'gui/guiRightLevelEditor.py': 'CLI_DECL_MODULES',
    'gui/prp/admin/section_mask.py': 'AREAS',
}

_HIDDEN = None


def hidden() -> set:
    global _HIDDEN
    if _HIDDEN is None:
        _HIDDEN = set(exe.hidden_imports())
    return _HIDDEN


def _dynamic_calls(tree):
    """ (call node, kind) of dynamic imports in a module """
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fnc = node.func
        name = fnc.attr if isinstance(fnc, ast.Attribute) else getattr(fnc, 'id', '')
        if name in ('import_module', '__import__', 'iter_modules', 'spec_from_file_location', 'walk_packages'):
            yield node, name


class TestDynamicImportsCovered(unittest.TestCase):

    def test_no_unknown_dynamic_import_site(self):
        sites = set()
        for rel in exe.program_files():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            if any(True for _ in _dynamic_calls(tree)):
                sites.add(rel.replace(os.sep, '/'))
        self.assertEqual(sites - set(DYNAMIC_SITES), set(), 'new dynamic import: see the module docstring')
        self.assertEqual(set(DYNAMIC_SITES) - sites, set(), 'listed site without a dynamic import any more')

    def test_constant_names_covered(self):
        """ import_module('<constant>') anywhere: the constant is a hidden import """
        missing = []
        for rel in exe.program_files():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            for node, kind in _dynamic_calls(tree):
                if kind == 'import_module' and node.args and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str):
                    if node.args[0].value not in hidden():
                        missing.append((rel, node.args[0].value))
        self.assertEqual(missing, [])

    def _assert_in(self, names, where):
        missing = sorted(set(names) - hidden())
        self.assertEqual(missing, [], where)
        self.assertTrue(names, where)

    def test_port_drivers(self):
        import ax25.ax25_ports as ports
        mods = [m for _typ, m, _cls in ports._PORT_TYPES] + list(ports._IMPORT_ORDER)
        self._assert_in(mods, 'ax25/ax25_ports/__init__.py drivers')

    def test_cli_frontends(self):
        import cli
        self._assert_in(cli._FRONTENDS.values(), 'cli/__init__.py _FRONTENDS')

    def test_games(self):
        from games import registry
        self._assert_in([m for m, _cls in registry._GAME_MODULES], 'games/registry.py')

    def test_cfg_schema_areas(self):
        from cfg import cfg_schema
        self._assert_in(['cfg.schema.' + a for a in cfg_schema.AREAS], 'cfg.schema areas')

    def test_statistics_providers(self):
        from core.statistics import hub
        self._assert_in([p.split(':', 1)[0] for p in hub.DEFAULT_PROVIDERS], 'statistics DEFAULT_PROVIDERS')

    def test_ui_port_area_modules(self):
        from core.ui_port import areas
        self._assert_in(list(areas.AREA_MODULES), 'core/ui_port/areas.py AREA_MODULES')

    def test_wizard_apply_modules(self):
        import re
        src = open(os.path.join(ROOT, 'core', 'wizard', 'wizard_ui_port.py'), encoding='utf-8').read()
        mods = ['core.wizard.' + m for m in re.findall(r"_apply_of\('([a-z_]+)'", src)]
        self.assertTrue(mods)
        self._assert_in(mods, 'core/wizard/wizard_ui_port.py APPLY')

    def test_cfg_transfer_normalizers(self):
        from cfg import cfg_transfer
        mods = [norm.rpartition('.')[0] for _path, _order, norm in cfg_transfer.IMPORT_WEAKER_MODES.values()]
        self._assert_in(mods, 'cfg_transfer IMPORT_WEAKER_MODES')

    def test_gui_tables(self):
        from gui import guiRightLevelEditor
        from gui.prp.admin import section_mask
        self._assert_in(guiRightLevelEditor.CLI_DECL_MODULES, 'guiRightLevelEditor CLI_DECL_MODULES')
        self._assert_in([v[0] for v in section_mask.AREAS.values()], 'section_mask AREAS')


class TestScript(unittest.TestCase):

    def test_hidden_imports_are_modules_of_popt(self):
        mods = exe.program_modules()
        self.assertEqual(sorted(hidden() - mods - set(exe.EXTRA_HIDDEN)), [])
        self.assertNotIn('PoPT', hidden())
        self.assertFalse([m for m in hidden() if m.startswith('tests')])

    def test_datas_exist_and_cover_the_run_time_files(self):
        found = dict(exe.datas())
        for src in ('data/help', 'data/image', 'data/sound', 'web/static', 'cfg/sysprofile'):
            self.assertIn(src, found)
            self.assertTrue(os.path.isdir(os.path.join(ROOT, src)), src)

    def test_template_up_to_date(self):
        with open(os.path.join(ROOT, exe.TEMPLATE), encoding='utf-8') as f:
            current = f.read()
        self.assertEqual(current, exe.template_text(),
                         'doc/exe/popt_auto_py_to_exe.json is out of date: python tools/exe_hiddenimports.py --write')

    def test_template_shape(self):
        cfg = exe.auto_py_to_exe_config(sep=';')
        opts = cfg['pyinstallerOptions']
        values = {}
        for opt in opts:
            values.setdefault(opt['optionDest'], []).append(opt['value'])
        self.assertEqual(values['filenames'], ['PoPT.py'])
        self.assertEqual(values['onefile'], [False])           # one folder (data next to the exe, LGPL)
        self.assertEqual(values['contents_directory'], ['.'])
        self.assertIn('web/static;web/static', values['datas'])
        self.assertEqual(sorted(values['hiddenimports']), sorted(hidden()))
        self.assertFalse([v for v in values['datas'] if os.path.isabs(v.split(';')[0])])

    def test_pyinstaller_args(self):
        args = exe.pyinstaller_args()
        self.assertEqual(args[0], 'PoPT.py')
        self.assertIn('--onedir', args)
        self.assertEqual(args.count('--hidden-import'), len(hidden()))

    def test_check_mode(self):
        self.assertEqual(exe.main(['--check']), 0)


if __name__ == '__main__':
    unittest.main()
