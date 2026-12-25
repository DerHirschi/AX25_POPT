"""
STATISTIK-77 (R58, S2 ratchet): the pure parts of compaction, audit_export and the MH list are modules of their own
(core/statistics/retention_rules.py, core/statistics/audit_export_rules.py, ax25/ax25_util/mh_retention.py).
The old modules re-export them unchanged (same objects), so callers and patches of the old names keep working;
the statistics window and the MH limits dialog import only the pure modules.
"""
import ast
import os
import tempfile
import unittest

from ax25.ax25_util import ax25MHList, mh_retention
from core.statistics import audit_export, audit_export_rules, compaction, retention_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI_FILES = ('gui/plots/statistic/fmt.py', 'gui/plots/statistic/model.py', 'gui/plots/statistic/panels.py',
             'gui/plots/statistic/retention_dlg.py', 'gui/plots/statistic/window.py', 'gui/guiMH/mh_limits_dlg.py')
OLD = ('core.statistics.compaction', 'core.statistics.audit_export', 'ax25.ax25_util.ax25MHList')


def imported_modules(path):
    with open(path if os.path.isabs(path) else os.path.join(ROOT, path), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            out.add(node.module)
    return out


class TestReExports(unittest.TestCase):
    def test_compaction(self):
        for name in ('CFG_KEY', 'DEFAULTS', 'KEEP_RANGE', 'compaction_cfg'):
            self.assertIs(getattr(compaction, name), getattr(retention_rules, name), name)

    def test_audit_export(self):
        for name in ('DEFAULTS', 'FILE_NAME', 'LIMITS', 'export_cfg'):
            self.assertIs(getattr(audit_export, name), getattr(audit_export_rules, name), name)

    def test_mh(self):
        for name in ('MH_LIMITS', 'MH_MAX_ENTRIES', 'MH_MAX_ROUTES_PER_CALL', 'MH_MAX_TO_CALLS_PER_CALL',
                     'mh_limits'):
            self.assertIs(getattr(ax25MHList, name), getattr(mh_retention, name), name)


class TestValues(unittest.TestCase):
    """ the values did not change with the move """

    def test_retention(self):
        self.assertEqual(retention_rules.CFG_KEY, 'stat_compaction')
        self.assertEqual(retention_rules.compaction_cfg(None), {'minute_keep_days': 30, 'hour_keep_days': 400})
        self.assertEqual(retention_rules.compaction_cfg({'minute_keep_days': 1, 'hour_keep_days': 9999}),
                         {'minute_keep_days': 2, 'hour_keep_days': 3650})
        self.assertEqual(retention_rules.compaction_cfg({'minute_keep_days': -3, 'hour_keep_days': 'x'}),
                         {'minute_keep_days': 0, 'hour_keep_days': 400})

    def test_audit_export(self):
        self.assertEqual(audit_export_rules.FILE_NAME, 'audit_export.log')
        cfg = audit_export_rules.export_cfg({'max_kb': 1, 'backups': 'x', 'severities': ['info', 'bogus'],
                                             'enabled': 1})
        self.assertEqual((cfg['max_kb'], cfg['backups'], cfg['severities'], cfg['enabled']), (16, 3, ['info'], True))
        self.assertEqual(audit_export_rules.export_cfg(None), audit_export_rules.DEFAULTS)
        self.assertIsNot(audit_export_rules.export_cfg(None), audit_export_rules.DEFAULTS)

    def test_mh(self):
        self.assertEqual(mh_retention.mh_limits({}), (500, 20, 50))
        self.assertEqual(mh_retention.mh_limits({'parm_mh_max_entries': 1, 'parm_mh_max_routes': 'x',
                                                 'parm_mh_max_to_calls': 10 ** 6}), (100, 20, 1000))
        self.assertEqual(mh_retention.mh_limits(None), (500, 20, 50))


class TestGuiImports(unittest.TestCase):
    def test_gui_files_do_not_import_the_runtime_modules(self):
        for rel in GUI_FILES:
            self.assertFalse(imported_modules(rel) & set(OLD), rel)

    def test_counter_case(self):
        """ the scan finds an import of an old module """
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'x.py')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('from core.statistics.compaction import CFG_KEY\nimport ax25.ax25_util.ax25MHList\n')
            self.assertEqual(imported_modules(path) & set(OLD), {OLD[0], OLD[2]})


if __name__ == '__main__':
    unittest.main()
