import cli  # noqa: F401  (import order: avoids circular imports)
"""
Station text variants survive a restart (PLAN-WIZARD>CONFIG-6): stat_parm_text_variants (PRIO 52) is not in
getNew_station_cfg(), and _update_old_STAT_CFGs() rebuilt every station from the defaults at load, so the key
was dropped. A fresh Main_CFG reads the station files from disk like a new PoPT process.
"""
import os
import subprocess
import sys
import unittest

from cfg.default_config import getNew_station_cfg
from cfg.popt_config import Main_CFG, STAT_OPTIONAL_KEYS
from cfg.station_text_cfg import STAT_KEY
from cfg_tmpdir import TmpDataDirMixin

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALL = 'MD1ABC'
TEXT_CFG = {'variants': ['kurz'], 'port_variant': {0: 'kurz'}}


class StationTextReloadTest(TmpDataDirMixin, unittest.TestCase):
    def _station(self, cfg):
        conf = dict(getNew_station_cfg(), stat_parm_Call=CALL)
        self.assertTrue(cfg.set_stat_CFG_fm_conf(conf))

    def test_key_optional(self):
        self.assertNotIn(STAT_KEY, getNew_station_cfg())
        self.assertIn(STAT_KEY, STAT_OPTIONAL_KEYS)
        self.assertIn('stat_parm_prompt', STAT_OPTIONAL_KEYS)
        self.assertIn('stat_parm_winstop', STAT_OPTIONAL_KEYS)

    def test_winstop_survives_reload(self):
        cfg = Main_CFG()
        ticks = {'qth': False, 'loc': True, 'si_ask': False, 'si_answer': True, 'all_sysop': False}
        conf = dict(getNew_station_cfg(), stat_parm_Call=CALL, stat_parm_winstop=ticks)
        self.assertTrue(cfg.set_stat_CFG_fm_conf(conf))
        cfg.close_saves()
        self.assertEqual(Main_CFG().get_stat_CFG_fm_call(CALL).get('stat_parm_winstop'), ticks)

    def test_prompt_survives_reload(self):
        cfg = Main_CFG()
        conf = dict(getNew_station_cfg(), stat_parm_Call=CALL, stat_parm_prompt='TNN')
        self.assertTrue(cfg.set_stat_CFG_fm_conf(conf))
        cfg.close_saves()
        self.assertEqual(Main_CFG().get_stat_CFG_fm_call(CALL).get('stat_parm_prompt'), 'TNN')

    def test_variants_survive_reload(self):
        cfg = Main_CFG()
        self._station(cfg)
        self.assertTrue(cfg.set_station_text_cfg(CALL, TEXT_CFG))
        cfg.close_saves()
        self.assertEqual(Main_CFG().get_station_text_cfg(CALL), TEXT_CFG)

    def test_no_variants_stay_absent(self):
        cfg = Main_CFG()
        self._station(cfg)
        cfg.close_saves()
        again = Main_CFG()
        self.assertNotIn(STAT_KEY, again.get_stat_CFG_fm_call(CALL))
        self.assertEqual(again.get_station_text_cfg(CALL), {})

    def test_other_unknown_keys_still_dropped(self):
        cfg = Main_CFG()
        self._station(cfg)
        conf = cfg.get_stat_CFG_fm_call(CALL)
        conf['stat_parm_obsolete_xyz'] = 1
        cfg.set_stat_CFG_fm_conf(conf)
        cfg.close_saves()
        self.assertNotIn('stat_parm_obsolete_xyz', Main_CFG().get_stat_CFG_fm_call(CALL))

    def test_new_process(self):
        cfg = Main_CFG()
        self._station(cfg)
        cfg.set_station_text_cfg(CALL, TEXT_CFG)
        cfg.close_saves()
        script = ('import cli\nfrom cfg.popt_config import Main_CFG\n'
                  'print(Main_CFG().get_station_text_cfg({!r}))\n'.format(CALL))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([REPO, os.environ.get('PYTHONPATH', '')]),
                   PYTHONDONTWRITEBYTECODE='1')
        out = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertIn("'variants': ['kurz']", out.stdout)


if __name__ == '__main__':
    unittest.main()
