import cli  # noqa: F401  (import order: avoids circular imports)
"""
Station alarm settings in mh_cfg (R41 S3, DEV-Statistik STATISTIK>CONFIG-9, released by DEV-Koordination):
defaults, schema (ranges = ax25MHList.ALARM_INT_RANGE, call patterns = core/call_pattern), the takeover of the
old DX alarm values on load, and the runtime marker alarm_v2 (not exported, not remote).
"""
import importlib
import unittest

from cfg import cfg_schema as S
from cfg import cfg_transfer as T
from cfg.default_config import getNew_MH_cfg
from cfg.popt_config import Main_CFG
from cfg.schema import RUNTIME_SUBKEYS
from cfg.schema.mh import ALARM_INT_RANGE, ALARM_LIST_MAX
from cfg_tmpdir import TmpDataDirMixin

NEW_KEYS = {'parm_rare_alarm': True, 'parm_rare_days': 2, 'parm_rare_window': 30, 'parm_unknown_alarm': False,
            'alarm_white': [], 'alarm_black': [], 'parm_alarm_per_call_h': 6, 'parm_alarm_flood_h': 20}


def _module(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


class MhAlarmDefaultsTest(unittest.TestCase):
    def test_defaults(self):
        mh = getNew_MH_cfg()
        for key, value in NEW_KEYS.items():
            self.assertEqual(mh[key], value, key)
        self.assertEqual(mh['parm_lastseen_alarm'], 30)          # user question 9 (was 1)
        self.assertIs(mh['alarm_v2'], False)                     # the takeover runs once in ax25MHList

    def test_schema(self):
        for key in NEW_KEYS:
            entry = S.find('mh_cfg.' + key)
            self.assertIsNotNone(entry, key)
            self.assertTrue(entry['remote'], key)
            if key in ALARM_INT_RANGE:
                self.assertEqual(entry['range'], ALARM_INT_RANGE[key], key)
                self.assertTrue(S.validate('mh_cfg.' + key, NEW_KEYS[key])[0], key)
        for key in ('alarm_white', 'alarm_black'):
            entry = S.find('mh_cfg.' + key)
            self.assertEqual((entry['item_type'], entry['max_len']), ('call_pattern', ALARM_LIST_MAX))
        self.assertIsNone(S.find('mh_cfg.alarm_v2'))
        self.assertIn('alarm_v2', RUNTIME_SUBKEYS['mh_cfg'])
        self.assertFalse(S.remote_writable('mh_cfg.alarm_v2'))
        self.assertIn('Stations-Alarm', S.find('mh_cfg.parm_lastseen_alarm')['help'][0])

    def test_call_patterns(self):
        ok, value, _err = S.validate('mh_cfg.alarm_white', ['dl*', ' *-15 ', 'MD1ABC-7', 'M?1ABC'])
        self.assertTrue(ok)
        self.assertEqual(value, ['DL*', '*-15', 'MD1ABC-7', 'M?1ABC'])
        for bad in ('*', '?*', '*-*', 'DL-1-2', '-15', 'DL-', 'DL1ABCDEFGH', 'DL_1', 'DÖ*', ''):
            self.assertFalse(S.validate('mh_cfg.alarm_black', [bad])[0], bad)
        self.assertFalse(S.validate('mh_cfg.alarm_black', ['DL*'] * (ALARM_LIST_MAX + 1))[0])

    @unittest.skipIf(_module('core.call_pattern') is None, 'core.call_pattern (DEV-UserDB) not on this branch')
    def test_patterns_never_wider_than_core(self):
        core = _module('core.call_pattern')
        self.assertEqual((S.CALL_PATTERN_MAX, ALARM_LIST_MAX), (core.MAX_LEN, core.MAX_WILDCARDS))
        for text in ('DL*', '*-15', 'MD1ABC-7', 'M?1ABC', '*', '?*', '*-*', 'DL-1-2', '-15', 'DL-', 'DL1ABCDEFGH',
                     'DL_1', 'dl*', 'A', '9*'):
            self.assertEqual(S.valid_call_pattern(text.upper()), core.normalize_pattern(text) is not None, text)

    @unittest.skipIf(_module('ax25.ax25_util.ax25MHList') is None or
                     not hasattr(_module('ax25.ax25_util.ax25MHList'), 'ALARM_INT_RANGE'),
                     'ax25MHList.ALARM_INT_RANGE (DEV-Statistik R41) not on this branch')
    def test_ranges_equal_mh_list(self):
        mh_list = _module('ax25.ax25_util.ax25MHList')
        self.assertEqual(ALARM_INT_RANGE, mh_list.ALARM_INT_RANGE)
        for key, _attr, default in mh_list.ALARM_KEYS:
            self.assertEqual(getNew_MH_cfg()[key], default, key)


class MhAlarmTakeoverTest(TmpDataDirMixin, unittest.TestCase):
    def test_old_dx_alarm_values_stay(self):
        # an old config (before R41): the DX alarm values of the sysop stay, the new keys come with defaults;
        # raising 'back again' below 30 is done once by ax25MHList (alarm_v2), not here
        cfg = Main_CFG()
        old = {'dx_alarm_hist': [], 'dx_alarm_perma_hist': {}, 'parm_new_call_alarm': True,
               'parm_distance_alarm': 120, 'parm_lastseen_alarm': 1, 'parm_alarm_ports': [0, 2],
               'parm_distance_direct_only': False}
        cfg._config['mh_cfg'] = dict(old)
        cfg._update_old_CFGs()
        mh = cfg.get_CFG_by_key('mh_cfg')
        for key, value in old.items():
            self.assertEqual(mh[key], value, key)
        for key, value in NEW_KEYS.items():
            self.assertEqual(mh[key], value, key)
        self.assertIs(mh['alarm_v2'], False)

    def test_marker_not_exported(self):
        cfg = Main_CFG()
        cfg._config['mh_cfg'] = dict(getNew_MH_cfg(), alarm_v2=True, alarm_white=['DL*'])
        mh = T.build_export(cfg, sections=['general'])['sections']['general']['mh_cfg']
        self.assertNotIn('alarm_v2', mh)
        self.assertEqual(mh['alarm_white'], ['DL*'])


if __name__ == '__main__':
    unittest.main()
