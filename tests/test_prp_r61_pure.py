"""
R61 (KOORDINATION>PRP-62/-63): the PRP pages of the settings without core imports.

- prp/__init__.py loads no PRP runtime (PEP 562): PRPremote on first access, init_prpAX25L3 loads it when called.
  ax25Connection ('from prp import PRPremote') gets it when it is imported itself, as before; an unknown name is an
  AttributeError. Counter-check: the same probe with the __init__ of before (it imported prp_remote) sees the load.
- prp/prp_ui/ui_const.py and prp_admin_modules/run_cmd_const.py load no PoPT module (only package __init__ files
  and fnc.ax25_fnc, pure, of the prp package itself) and pass the purity proof of test_import_allowed_pure;
  counter-check: prp.prp_ui.service does not.
- the old modules keep every name as the same object. The settings pages: tests/test_gui_prp_settings_pure_r61.py.
"""
import os
import tempfile
import unittest
from unittest import mock

from tests.test_ax25_ports_lazy_r59 import ROOT, run
from tests import test_import_allowed_pure as P

NEW_CONST = ('prp.prp_ui.ui_const', 'prp.prp_admin.prp_admin_modules.run_cmd_const', 'prp.prp_shell_const')
POPT_TOP = ('ax25', 'ax25aprs', 'cfg', 'core', 'UserDB', 'fnc', 'cli', 'prp', 'bbs', 'gui', 'classes', 'schedule')
OLD_INIT = 'from fnc.ax25_fnc import reverse_uid\nfrom prp.prp_remote import PRPremote\n'   # the __init__ of before


def _loaded(module: str, root: str = None) -> list:
    path = f'sys.path.insert(0, {root!r})\n' if root else ''
    return run(f'{path}import {module}\n'
               f'print(json.dumps(sorted(m for m in sys.modules if m.split(".")[0] in {POPT_TOP!r})))')


class TestLazyPackage(unittest.TestCase):
    def test_import_prp_loads_no_runtime(self):
        self.assertEqual(_loaded('prp'), ['fnc', 'fnc.ax25_fnc', 'prp'])

    def test_counter_check_old_init_loads_runtime(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, 'prp', 'prp_ui'))
            with open(os.path.join(root, 'prp', '__init__.py'), 'w') as f:
                f.write(OLD_INIT)
            with open(os.path.join(root, 'prp', 'prp_remote.py'), 'w') as f:
                f.write('class PRPremote:\n    pass\n')
            for name in ('__init__.py', 'ui_const.py'):
                with open(os.path.join(ROOT, 'prp', 'prp_ui', name), encoding='utf-8') as src, \
                        open(os.path.join(root, 'prp', 'prp_ui', name), 'w') as dst:
                    dst.write(src.read())
            self.assertIn('prp.prp_remote', _loaded('prp.prp_ui.ui_const', root))
        self.assertNotIn('prp.prp_remote', _loaded('prp.prp_ui.ui_const'))

    def test_old_names(self):
        out = run('import prp\nfrom prp import PRPremote\nimport prp.prp_remote as R\n'
                  'print(json.dumps([PRPremote is R.PRPremote, prp.PRPremote is R.PRPremote, '
                  'callable(prp.init_prpAX25L3), "PRPremote" in dir(prp)]))')
        self.assertEqual(out, [True, True, True, True])

    def test_unknown_name_attribute_error(self):
        import prp
        with self.assertRaises(AttributeError):
            prp.NoSuchName  # noqa: B018
        self.assertFalse(hasattr(prp, 'prp_remote_x'))
        with self.assertRaises(ImportError):
            exec('from prp import NoSuchName', {})

    def test_connection_gets_prpremote_at_its_import(self):
        """ the core's connections: ax25Connection takes PRPremote when it is imported, as before """
        out = run('import ax25.ax25_l3.ax25Connection as C\nimport prp.prp_remote as R\n'
                  'print(json.dumps([C.PRPremote is R.PRPremote]))')
        self.assertEqual(out, [True])

    def test_l3_init_returns_prpremote(self):
        import prp
        import prp.prp_remote as R
        conn = mock.Mock(is_incoming_conn=False, uid='MD1ABC:MD2XYZ', to_call_str='MD2XYZ')
        with mock.patch.object(R, 'PRPremote') as cls:
            out = prp.init_prpAX25L3('ph', conn)
        self.assertIs(out, cls.return_value)
        cls.assert_called_once_with('ph', dict(uid='MD1ABC:MD2XYZ', remote_uid='MD2XYZ:MD1ABC',
                                               to_call_str='MD2XYZ', conn_typ='ax25_l3'), conn)
        with mock.patch.object(R, 'PRPremote', side_effect=KeyError('x')):
            self.assertIsNone(prp.init_prpAX25L3('ph', conn))


class TestConstModulesPure(unittest.TestCase):
    def test_load_no_popt_module(self):
        for mod in NEW_CONST:
            with self.subTest(mod):
                pkgs = {'.'.join(mod.split('.')[:i]) for i in range(1, mod.count('.') + 1)}
                self.assertEqual(sorted(set(_loaded(mod)) - pkgs - {mod}), ['fnc', 'fnc.ax25_fnc'])

    def test_purity_proof(self):
        for mod in NEW_CONST:
            with self.subTest(mod):
                self.assertEqual(P.violations(mod), [])

    def test_counter_check_service_impure(self):
        self.assertTrue(P.violations('prp.prp_ui.service'))


class TestSameObjects(unittest.TestCase):
    def test_prp_ui(self):
        from prp.prp_ui import burst, obj_cfg, service, ui_const, ui_sig
        self.assertIs(burst.MODES, ui_const.MODES)
        self.assertIs(obj_cfg.MODES, ui_const.MODES)
        self.assertIs(burst.DEFAULT_MODE, ui_const.DEFAULT_MODE)
        self.assertIs(obj_cfg.BC_FROM_MAX, ui_const.BC_FROM_MAX)
        self.assertIs(service.UI_AVAILABLE, ui_const.UI_AVAILABLE)
        self.assertIs(service.UI_OBJ_AVAILABLE, ui_const.UI_OBJ_AVAILABLE)
        self.assertIs(service.FILE_NAME, ui_const.FILE_NAME)
        for name in ('KEY_LEN', 'FILE_NAME', 'new_key', 'parse_key', 'format_key', 'norm_call'):
            self.assertIs(getattr(ui_sig, name), getattr(ui_const, name), name)
        self.assertEqual(ui_const.parse_key(ui_const.format_key(bytes(16))), bytes(16))
        self.assertEqual(len(ui_const.new_key()), ui_const.KEY_LEN)

    def test_r43_switch_still_works_in_service(self):
        from prp.prp_ui import service
        with mock.patch.object(service, '_prp_cfg', lambda: {'ui_enabled': True}):
            self.assertTrue(service.ui_enabled())                       # R72: open
            with mock.patch.object(service, 'UI_AVAILABLE', False):
                self.assertFalse(service.ui_enabled())

    def test_run_cmd(self):
        from prp.prp_admin.prp_admin_modules import run_cmd_const as R
        from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule as A
        for name in ('RUN_CMD_ALL', 'RUN_CMD_RISKY', 'RUN_CMD_REFUSED_EXT', 'parse_whitelist_text',
                     'format_whitelist_text', 'risky_entries'):
            self.assertIs(getattr(A, name), getattr(R, name), name)
        self.assertEqual(A.risky_entries(['uptime', '/bin/sh', '"df -h"', 'x.cmd', '*']), ['/bin/sh', 'x.cmd', '*'])
        self.assertEqual(A.parse_whitelist_text('uptime "df  -h"'), ['uptime', 'df -h'])


if __name__ == '__main__':
    unittest.main()
