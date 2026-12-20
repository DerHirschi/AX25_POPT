import cli  # noqa: F401  (import order: avoids circular imports)
"""
WZ4b: safe factory values for NEW entries only - a new APRS beacon is off, the IGate does not
send to RF (IS->RF off). Existing configs keep what they had (cfg_migrate step 3).
"""
import os
import pickle
import unittest

from cfg.cfg_migrate import SCHEMA_KEY, migrate_main_cfg
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.default_config import getNew_APRS_beacon_cfg, getNew_APRS_IGate_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join(CFG_data_path, CFG_MAIN_data_file)


def write_main_file(data):
    with open(MAIN_FILE, 'wb') as file:
        pickle.dump(data, file, 2)


class TestFactoryValues(unittest.TestCase):

    def test_new_beacon_is_off(self):
        self.assertIs(getNew_APRS_beacon_cfg()['be_enabled'], False)

    def test_new_igate_does_not_send_to_rf(self):
        cfg = getNew_APRS_IGate_cfg()
        self.assertIs(cfg['igate_is_to_rf'], False)
        self.assertIs(cfg['igate_rf_to_is'], True)        # RF->IS (receive only) unchanged


class TestStep3(unittest.TestCase):
    """ migrate_main_cfg on dicts (no files, no backup) """

    def test_old_file_without_value_keeps_old_default(self):
        cfg = {'aprs_igate': {'igate_active': True}}
        migrate_main_cfg(cfg, backup=False)
        self.assertIs(cfg['aprs_igate']['igate_is_to_rf'], True)
        self.assertIs(cfg['aprs_igate']['igate_active'], True)

    def test_old_file_without_section(self):
        cfg = {'gui_parm': {}}
        migrate_main_cfg(cfg, backup=False)
        self.assertEqual(cfg['aprs_igate'], {'igate_is_to_rf': True})

    def test_saved_value_stays(self):
        for value in (False, True):
            cfg = {'aprs_igate': {'igate_is_to_rf': value}}
            migrate_main_cfg(cfg, backup=False)
            self.assertIs(cfg['aprs_igate']['igate_is_to_rf'], value)

    def test_runs_only_once(self):
        cfg = {SCHEMA_KEY: 3, 'aprs_igate': {}}
        migrate_main_cfg(cfg, backup=False)
        self.assertNotIn('igate_is_to_rf', cfg['aprs_igate'])


class TestMainCfg(TmpDataDirMixin, unittest.TestCase):
    """ Through Main_CFG: fresh install vs. existing files """

    def test_fresh_install_is_safe(self):
        cfg = Main_CFG()
        self.assertIs(cfg.get_CFG_aprs_igate()['igate_is_to_rf'], False)
        cfg.save_MAIN_CFG_to_file()
        self.assertIs(Main_CFG().get_CFG_aprs_igate()['igate_is_to_rf'], False)   # restart: stays off

    def test_existing_file_without_value_unchanged(self):
        data = dict(Main_CFG()._config)
        data.pop(SCHEMA_KEY)
        data['aprs_igate'] = {k: v for k, v in getNew_APRS_IGate_cfg().items() if k != 'igate_is_to_rf'}
        write_main_file(data)
        self.assertIs(Main_CFG().get_CFG_aprs_igate()['igate_is_to_rf'], True)

    def test_existing_file_with_value_unchanged(self):
        for value in (False, True):
            data = dict(Main_CFG()._config)
            data[SCHEMA_KEY] = 2
            data['aprs_igate'] = dict(getNew_APRS_IGate_cfg(), igate_is_to_rf=value)
            write_main_file(data)
            self.assertIs(Main_CFG().get_CFG_aprs_igate()['igate_is_to_rf'], value)

    def test_existing_beacons_unchanged(self):
        data = dict(Main_CFG()._config)
        data.pop(SCHEMA_KEY)
        ais = dict(data['aprs_ais'])
        ais['aprs_beacons'] = {'MD1AAA': dict(getNew_APRS_beacon_cfg(), be_from='MD1AAA', be_enabled=True),
                               'MD1BBB': dict(getNew_APRS_beacon_cfg(), be_from='MD1BBB', be_enabled=False)}
        data['aprs_ais'] = ais
        write_main_file(data)
        beacons = Main_CFG().get_CFG_aprs_ais()['aprs_beacons']
        self.assertIs(beacons['MD1AAA']['be_enabled'], True)
        self.assertIs(beacons['MD1BBB']['be_enabled'], False)


if __name__ == '__main__':
    unittest.main()
