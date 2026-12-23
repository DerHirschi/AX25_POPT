import cli  # noqa: F401  (import order: avoids circular imports)
"""
Planner settings (PRIO 69, cfg/planner_cfg.py, SCHEDULER>CONFIG-1): defaults equal schedule/planner of
DEV-Scheduler, normalizing, Main_CFG getter/setter and old configs, schema, and the local only fields
(history_file, history_file_max_kb, cmd_enabled): never written remotely, an import keeps the local value.
"""
import os
import tempfile
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.planner_cfg import CATCHUP_CHOICES, LIMITS, LOCAL_KEYS, SWITCHES, getNew_planner_cfg, normalize_planner_cfg
from cfg.popt_config import Main_CFG
from cfg.schema import LOCAL_FIELDS, LOCAL_ONLY_SECTIONS
from cfg_tmpdir import TmpDataDirMixin

DEFAULTS = {'history_max': 500, 'history_file': False, 'history_file_max_kb': 256, 'log_skips': True,
            'gate_advances': False, 'catchup': 'none', 'catchup_max_min': 10,
            'burst_spread_s': 0, 'gui_refresh_s': 1, 'cmd_enabled': False,
            'status_next': False}


def _scheduler_planner():
    try:
        from schedule import planner
    except ImportError:
        return None
    return planner if hasattr(planner, 'getNew_planner_cfg') else None


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(getNew_planner_cfg(), DEFAULTS)
        self.assertEqual(normalize_planner_cfg(None), DEFAULTS)
        self.assertEqual(normalize_planner_cfg({}), DEFAULTS)

    @unittest.skipIf(_scheduler_planner() is None, 'schedule/planner.py of DEV-Scheduler not merged yet')
    def test_same_as_scheduler(self):
        planner = _scheduler_planner()
        ours, theirs = getNew_planner_cfg(), planner.getNew_planner_cfg()
        switches = set(SWITCHES)
        if 'status_next' not in theirs:     # S4e: until the scheduler's copy has the key (SCHEDULER>CONFIG-6)
            ours.pop('status_next')
            switches.discard('status_next')
        self.assertEqual(ours, theirs)
        self.assertEqual(LIMITS, planner._LIMITS)
        self.assertEqual(switches, set(planner._BOOLS))
        for raw in ({'history_max': 9, 'burst_spread_s': 999, 'catchup': 'once', 'cmd_enabled': True},
                    {'gui_refresh_s': 10, 'log_skips': False}):
            ours = normalize_planner_cfg(raw)
            if 'status_next' not in theirs:
                ours.pop('status_next')
            self.assertEqual(ours, planner.normalize_planner_cfg(raw))

    def test_config_imports_alone(self):
        # cfg.popt_config loads this module: it must not load the schedule/ax25/core packages
        import subprocess
        import sys
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, '-c', 'import cfg.planner_cfg, sys; '
                              'print(sorted(m for m in sys.modules if m.split(".")[0] in '
                              '("schedule", "ax25", "core", "gui", "cli")))'],
                             capture_output=True, text=True, timeout=60, cwd=repo,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])
        self.assertEqual(out.stdout.strip(), '[]')

    def test_wrong_type_gives_default(self):
        got = normalize_planner_cfg({'history_max': '600', 'history_file': 1, 'log_skips': 'no', 'catchup': 'all',
                                     'gui_refresh_s': True, 'burst_spread_s': 1.5, 'junk': 1})
        self.assertEqual(got, DEFAULTS)

    def test_clamped(self):
        got = normalize_planner_cfg({key: -1 for key in LIMITS})
        self.assertEqual({key: got[key] for key in LIMITS}, {key: low for key, (low, _) in LIMITS.items()})
        got = normalize_planner_cfg({key: 10 ** 6 for key in LIMITS})
        self.assertEqual({key: got[key] for key in LIMITS}, {key: high for key, (_, high) in LIMITS.items()})

    def test_values(self):
        raw = {'catchup': 'once', 'cmd_enabled': True, 'history_max': 1000}
        got = normalize_planner_cfg(raw)
        self.assertEqual({k: got[k] for k in raw}, raw)

    def test_removed_keys_dropped(self):
        """ R43: interval_grid and max_search_years had no reader; an old config loses them """
        got = normalize_planner_cfg({'interval_grid': True, 'max_search_years': 20, 'history_max': 700})
        self.assertNotIn('interval_grid', got)
        self.assertNotIn('max_search_years', got)
        self.assertEqual(got['history_max'], 700)


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_getter_setter(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_planner_cfg(), DEFAULTS)
        cfg.set_planner_cfg({'history_max': 800, 'catchup': 'once', 'junk': 1})
        got = cfg.get_planner_cfg()
        self.assertEqual((got['history_max'], got['catchup'], 'junk' in got), (800, 'once', False))
        got['history_max'] = 50                          # a copy
        self.assertEqual(cfg.get_planner_cfg()['history_max'], 800)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_CFG_by_key('planner_cfg')['history_max'], 800)   # what the planner reads

    def test_old_config_without_key(self):
        cfg = Main_CFG()
        del cfg._config['planner_cfg']
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG()._config['planner_cfg'], DEFAULTS)          # filled at load


class SchemaTest(unittest.TestCase):
    def test_entries(self):
        tops = {e['path'].split('.', 1)[1] for e in S.SCHEMA if e['path'].startswith('planner_cfg.')}
        self.assertEqual(tops, set(DEFAULTS))
        for key in SWITCHES:
            self.assertEqual(S.find('planner_cfg.' + key)['type'], 'bool')
        for key, limit in LIMITS.items():
            self.assertEqual(S.find('planner_cfg.' + key)['range'], limit)
        self.assertEqual(tuple(c[0] for c in S.find('planner_cfg.catchup')['choices']), CATCHUP_CHOICES)
        self.assertFalse(S.validate('planner_cfg.history_max', 10)[0])

    def test_not_yet_marked(self):
        from cfg.schema.planner import NOT_YET
        self.assertLessEqual(NOT_YET, set(DEFAULTS))
        for key in DEFAULTS:
            help_ = S.find('planner_cfg.' + key)['help']
            self.assertEqual(help_[0].endswith('Noch ohne Wirkung (kommt später).'), key in NOT_YET, key)
            self.assertEqual(help_[1].endswith('No effect yet (comes later).'), key in NOT_YET, key)

    def test_local_fields(self):
        self.assertNotIn('planner_cfg', LOCAL_ONLY_SECTIONS)
        self.assertEqual(LOCAL_FIELDS['planner_cfg'], frozenset(LOCAL_KEYS))
        for key in DEFAULTS:
            self.assertFalse(S.remote_writable('planner_cfg.' + key), key)      # no entry is remote yet


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, planner_cfg):
        src = Main_CFG()
        src.set_planner_cfg(planner_cfg)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['general'])))

    def _import(self, doc, local, mode=T.MODE_MERGE):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                dst.set_planner_cfg(local)
                T.apply_import(dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                return dst.get_planner_cfg()
            finally:
                os.chdir(here)

    def test_exported(self):
        doc = self._doc({'history_max': 900})
        self.assertEqual(doc['sections']['general']['planner_cfg']['history_max'], 900)

    def test_import_keeps_local_fields(self):
        doc = self._doc({'history_file': True, 'history_file_max_kb': 4096, 'cmd_enabled': True,
                         'history_max': 900, 'catchup': 'once'})
        for mode in (T.MODE_MERGE, T.MODE_REPLACE):
            with self.subTest(mode=mode):
                got = self._import(doc, {'history_file_max_kb': 64}, mode=mode)
                self.assertEqual((got['history_file'], got['history_file_max_kb'], got['cmd_enabled']),
                                 (False, 64, False))
                self.assertEqual((got['history_max'], got['catchup']), (900, 'once'))
        off = self._doc({'cmd_enabled': False})
        self.assertTrue(self._import(off, {'cmd_enabled': True})['cmd_enabled'])     # the local value stays


if __name__ == '__main__':
    unittest.main()
