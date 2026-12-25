"""
R62 (KOORDINATION>PRP-64): gui/prp without core imports - the constants and pure helpers the admin window reads
are in _const modules that load no PoPT module but prp.prp_const and the package __init__ files:

    prp.prp_admin.admin_const                       REMOTE_TOO_OLD, JOB_*, ADMIN_SUB_OP, SUB_OP_*, RAW_KEY, ST_*
    prp.prp_log_const                               LOG_SOURCES, LOG_LEVELS, META_*, LOG_WAIT_RANGE, RX_HISTORY,
                                                    parse_since
    prp.prp_admin.port_guard_const                  LEVEL_*, FREE_KEYS, WARN_KEYS, TIMEOUT_*, key_level
    prp.prp_admin.prp_admin_modules.stat_text_const STAT_TEXT_SUFFIX, STAT_TEXT_MAX_*, clean_stat_text
    prp.prp_const                                   + PRP_DEC_OFF/SHORT/FULL/MODES

The old modules keep every name as the same object. Purity proof of test_import_allowed_pure with a counter-check
(the old modules are refused), and the gui/prp modules load none of the old ones.
"""
import unittest

from tests.test_prp_r61_pure import _loaded
from tests import test_import_allowed_pure as P

# step 4: the config rules and the editor fields load the central config schema (proven pure, CONFIG-102)
SCHEMA_USERS = ('prp.prp_admin.prp_admin_modules.cfg_rules_const', 'prp.prp_admin.prpAdmin_fields')
NEW_CONST = ('prp.prp_admin.admin_const', 'prp.prp_log_const', 'prp.prp_admin.port_guard_const',
             'prp.prp_admin.prp_admin_modules.stat_text_const', 'prp.prp_const')
OLD = ('prp.prp_admin.prpAdmin_client', 'prp.prp_admin.prpAdmin_handler', 'prp.prp_log_stream',
       'prp.prp_admin.port_guard', 'prp.prp_admin.prp_admin_modules.prpAdminMod_config', 'prp.prp_mon_decoder',
       'prp.prp_remote', 'prp.prp_admin.prp_admin_modules.prpAdminMod_config')
SAME = (
    ('prp.prp_admin.prpAdmin_client', 'prp.prp_admin.admin_const',
     ('REMOTE_TOO_OLD', 'JOB_QUEUED', 'JOB_SENT', 'JOB_RECEIVING', 'JOB_DONE', 'JOB_ERROR', 'JOB_CANCELLED',
      'JOB_FINAL')),
    ('prp.prp_admin.prpAdmin_handler', 'prp.prp_admin.admin_const', ('ADMIN_SUB_OP', 'SUB_OP_CANCEL', 'SUB_OP_NAME')),
    ('prp.prp_admin.prpAdmin_v2', 'prp.prp_admin.admin_const', ('RAW_KEY',)),
    ('prp.prp_admin.prpAdmin_logfetch', 'prp.prp_admin.admin_const',
     ('ST_LISTING', 'ST_CONFIRM', 'ST_FETCHING', 'ST_DONE', 'ST_FAILED', 'ST_STOPPED')),
    ('prp.prp_log_stream', 'prp.prp_log_const',
     ('LOG_SOURCES', 'LOG_LEVELS', 'META_REPEAT', 'META_DROPPED', 'LOG_WAIT_RANGE', 'RX_HISTORY')),
    ('prp.prp_admin.prp_admin_modules.prpAdminMod_log', 'prp.prp_log_const', ('parse_since',)),
    ('prp.prp_admin.port_guard', 'prp.prp_admin.port_guard_const',
     ('LEVEL_FREE', 'LEVEL_WARN', 'LEVEL_DANGER', 'FREE_KEYS', 'WARN_KEYS', 'TIMEOUT_DEFAULT', 'TIMEOUT_MIN',
      'TIMEOUT_MAX', 'key_level')),
    ('prp.prp_admin.prp_admin_modules.prpAdminMod_config', 'prp.prp_admin.prp_admin_modules.stat_text_const',
     ('STAT_TEXT_SUFFIX', 'STAT_TEXT_MAX_CHARS', 'STAT_TEXT_MAX_BYTES', 'clean_stat_text')),
    ('prp.prp_mon_decoder', 'prp.prp_const', ('PRP_DEC_OFF', 'PRP_DEC_SHORT', 'PRP_DEC_FULL', 'PRP_DEC_MODES')),
    ('prp.prp_remote', 'prp.prp_const', ('PRP_RM_RESP_LOGIN', 'PRP_RM_RESP_LOGOUT')),
    ('prp.prp_admin.prp_admin_modules.prpAdminMod_config', 'prp.prp_admin.prp_admin_modules.cfg_rules_const',
     ('_PROTECTED_PRP_PREFIX', 'stat_text_target', 'protected_cfg_reason', '_PRP_EXTRA_LOCAL_FIELDS',
      '_LOCAL_ONLY_FIELDS', '_is_field', 'allowlist_areas', 'below_schema_leaf')),
)
GUI_PRP = ('gui.prp.guiPRP_control', 'gui.prp.prp_mon_option', 'gui.prp.admin.admin_window',
           'gui.prp.admin.port_mask', 'gui.prp.admin.section_mask', 'gui.prp.admin.tab_editor',
           'gui.prp.admin.channel_strip', 'gui.prp.admin.client_proxy', 'gui.prp.admin.stat_text_dialog',
           'gui.prp.admin.tab_console', 'gui.prp.admin.tab_files', 'gui.prp.admin.tab_logs',
           'gui.prp.admin.tab_monitor')


class TestSameObjects(unittest.TestCase):
    def test_old_names_are_the_new_objects(self):
        import importlib
        for old, new, names in SAME:
            o, n = importlib.import_module(old), importlib.import_module(new)
            for name in names:
                with self.subTest(f'{old}.{name}'):
                    self.assertIs(getattr(o, name), getattr(n, name))

    def test_values(self):
        from prp.prp_admin import admin_const as C, port_guard_const as G
        from prp.prp_admin.prp_admin_modules import stat_text_const as T
        from prp import prp_log_const as L
        self.assertEqual(C.SUB_OP_NAME[16], 'RUN_COMMAND')
        self.assertEqual(G.key_level('parm_PortName'), G.LEVEL_FREE)
        self.assertEqual(G.key_level('parm_T2'), G.LEVEL_WARN)
        self.assertEqual(G.key_level('anything_new'), G.LEVEL_DANGER)          # fail closed
        self.assertEqual(T.clean_stat_text('a\r\nb'), ('a\nb', None))
        self.assertIsNone(T.clean_stat_text('a\x1bb')[0])
        self.assertEqual(L.parse_since(''), 0)
        with self.assertRaises(ValueError):
            L.parse_since('2026-13-01')


class TestPure(unittest.TestCase):
    def test_purity_proof(self):
        for mod in NEW_CONST + SCHEMA_USERS:
            with self.subTest(mod):
                self.assertEqual(P.violations(mod), [])

    def test_counter_check_old_modules_refused(self):
        # R63: prp_mon_decoder (and prp_log_stream through it) are proven pure now (IMPORT_PURE_DEPS for ax25monitor)
        for mod in ('prp.prp_admin.prpAdmin_client', 'prp.prp_admin.prp_admin_modules.prpAdminMod_config'):
            with self.subTest(mod):
                self.assertTrue(P.violations(mod))

    def test_load_no_popt_module(self):
        for mod in NEW_CONST:
            with self.subTest(mod):
                pkgs = {'.'.join(mod.split('.')[:i]) for i in range(1, mod.count('.') + 1)}
                self.assertLessEqual(set(_loaded(mod)) - pkgs - {mod}, {'fnc', 'fnc.ax25_fnc', 'prp.prp_const'})

    def test_schema_users_load_cfg_but_no_runtime(self):
        for mod in SCHEMA_USERS:
            with self.subTest(mod):
                loaded = set(_loaded(mod))
                self.assertIn('cfg.cfg_schema', loaded)
                self.assertFalse({'cfg.popt_config', 'ax25aprs.aprs_runtime', 'prp.prp_admin.cfg_apply'} & loaded)

    def test_gui_prp_loads_none_of_the_old_modules(self):
        for mod in GUI_PRP:
            with self.subTest(mod):
                loaded = set(_loaded(mod))
                self.assertFalse(loaded & set(OLD), sorted(loaded & set(OLD)))


if __name__ == '__main__':
    unittest.main()
