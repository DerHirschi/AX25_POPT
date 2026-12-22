import cli  # noqa: F401  (import order: avoids circular imports)
"""
Config key 'stat_audit_export' (DEV-Statistik U8, KOORDINATION R40): defaults and limits equal the core module,
the schema knows every field, it is local only (no PRP/web write) and an import never switches it on.
"""
import importlib
import unittest

from cfg import cfg_transfer as T
from cfg import cfg_schema as S
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from cfg.schema import LOCAL_ONLY_SECTIONS
from cfg.stat_audit_export_cfg import (CFG_KEY, DEFAULT_SEVERITIES, LIMITS, SEVERITIES,
                                       getNew_stat_audit_export_cfg)


def _core():
    try:
        return importlib.import_module('core.statistics.audit_export')
    except ImportError:     # the export module of DEV-Statistik is not on this branch yet
        return None


class StatAuditExportCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_defaults_off(self):
        new = getNew_stat_audit_export_cfg()
        self.assertEqual(new, {'enabled': False, 'max_kb': 1024, 'backups': 3, 'period_s': 60,
                               'severities': ['alarm', 'warn'], 'log': True})
        self.assertEqual(Main_CFG().get_default_CFG_by_key(CFG_KEY), new)

    @unittest.skipIf(_core() is None, 'core.statistics.audit_export not on this branch')
    def test_equal_to_core(self):
        core = _core()
        from core.statistics import audit
        self.assertEqual(getNew_stat_audit_export_cfg(), dict(core.DEFAULTS, severities=list(core.DEFAULTS['severities'])))
        self.assertEqual(LIMITS, core.LIMITS)
        self.assertEqual((SEVERITIES, DEFAULT_SEVERITIES), (audit.AUDIT_SEVERITIES, audit.DEFAULT_SEVERITIES))
        self.assertEqual(core.export_cfg(getNew_stat_audit_export_cfg()), getNew_stat_audit_export_cfg())

    def test_schema(self):
        paths = {e['path'] for e in S.SCHEMA if e['path'].startswith(CFG_KEY + '.')}
        self.assertEqual(paths, {CFG_KEY + '.' + key for key in getNew_stat_audit_export_cfg()})
        for key, (low, high) in LIMITS.items():
            entry = S.find(CFG_KEY + '.' + key)
            self.assertEqual(entry['range'], (low, high))
        ok, _value, _err = S.validate(CFG_KEY + '.severities', ['warn', 'alarm'])
        self.assertTrue(ok)
        self.assertFalse(S.validate(CFG_KEY + '.severities', ['debug'])[0])

    def test_local_only(self):
        self.assertIn(CFG_KEY, LOCAL_ONLY_SECTIONS)
        for key in getNew_stat_audit_export_cfg():
            self.assertFalse(S.remote_writable(CFG_KEY + '.' + key), key)

    def test_import_never_switches_on(self):
        self.assertIn(CFG_KEY, T.SECTIONS['general'])
        for local, file_value, expected in ((False, True, False), (None, True, False), (True, True, True),
                                            (True, False, False)):
            old = None if local is None else dict(getNew_stat_audit_export_cfg(), enabled=local)
            new = dict(getNew_stat_audit_export_cfg(), enabled=file_value, max_kb=2048)
            for path in T.IMPORT_NEVER_SWITCHED_ON[CFG_KEY]:
                T._never_switched_on(old, new, path)
            self.assertEqual((new['enabled'], new['max_kb']), (expected, 2048), (local, file_value))


if __name__ == '__main__':
    unittest.main()
