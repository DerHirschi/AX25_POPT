import cli  # noqa: F401  (import order: avoids circular imports)
"""
Port group config (DEV-AX25 D1-2, user decision N35, board B-0095): 'portGroup_cfg' next to the old
'dualPort_cfg'. Required test: an old config loads, the new version saves, an old version still reads it.
Every test builds its own Main_CFG in a temporary working directory.
"""
import os
import pickle
import unittest
from unittest import mock

from cfg import cfg_migrate
from cfg import cfg_transfer as T
from cfg.cfg_migrate import SCHEMA_KEY, migrate_main_cfg, CFG_SCHEMA
from cfg.constant import CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join('data', CFG_MAIN_data_file)
OLD_DUAL = {1: dict(primary_port_id=1, secondary_port_id=2, tx_primary=True, auto_tx=True, auto_tx_mode=1),
            3: dict(primary_port_id=3, secondary_port_id=4, tx_primary=False, auto_tx=False, auto_tx_mode=0)}


def _int_or_fail(val, default):
    if not isinstance(val, (int, str)) and val is not None:
        raise RuntimeError('broken entry')
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def write_main_file(data: dict):
    with open(MAIN_FILE, 'wb') as file:
        pickle.dump(data, file, 2)


def read_main_file() -> dict:
    with open(MAIN_FILE, 'rb') as file:
        return pickle.load(file)


def old_version_file():
    """ main file as PoPT before the port group wrote it: schema 1, only dualPort_cfg """
    data = dict(Main_CFG()._config)
    data.pop('portGroup_cfg')
    data['stat_cfgs'] = {}
    data['port_cfgs'] = {}
    data['dualPort_cfg'] = dict(OLD_DUAL)
    data[SCHEMA_KEY] = 1
    data.pop('cfg_steps_done', None)        # PoPT before the step list (U-5) had none
    write_main_file(data)


class TestOldConfigRoundTrip(TmpDataDirMixin, unittest.TestCase):
    def test_old_config_loads_new_saves_old_reads(self):
        old_version_file()
        cfg = Main_CFG()
        groups = cfg.get_portGroup_CFG()
        self.assertEqual(sorted(groups), [1, 3])
        self.assertEqual((groups[1]['members'], groups[1]['tx_mode']), ([1, 2], 'last_rx'))
        self.assertEqual((groups[3]['tx_mode'], groups[3]['tx_fixed']), ('fixed', 4))
        self.assertEqual(cfg.get_dualPort_CFG(), OLD_DUAL)               # old key unchanged
        cfg.save_MAIN_CFG_to_file()
        data = read_main_file()
        self.assertEqual(data['dualPort_cfg'], OLD_DUAL)
        self.assertEqual(sorted(data['portGroup_cfg']), [1, 3])
        # an old version (schema 1, does not know 'portGroup_cfg') reads the file
        with mock.patch.object(cfg_migrate, 'CFG_SCHEMA', 1), \
                mock.patch.object(cfg_migrate, '_STEPS', cfg_migrate._STEPS[:1]):
            migrate_main_cfg(data, backup=False)
        self.assertEqual(data['dualPort_cfg'], OLD_DUAL)
        self.assertIn('portGroup_cfg', data)                              # unknown key kept (B8)
        # ... saves (schema 1), the new version loads again: nothing is converted twice
        data['portGroup_cfg'][1]['name'] = 'north+south'
        write_main_file(data)
        self.assertEqual(Main_CFG().get_portGroup_CFG()[1]['name'], 'north+south')

    def test_new_group_written_for_old_version_too(self):
        cfg = Main_CFG()
        cfg.set_portGroup_CFG({5: dict(primary=5, members=[5, 6, 7], rx_only=[6], tx_mode='first_rx')})
        self.assertEqual(cfg.get_dualPort_CFG(), {5: dict(primary_port_id=5, secondary_port_id=7, tx_primary=True,
                                                          auto_tx=True, auto_tx_mode=0)})
        cfg.set_portGroup_CFG({})
        self.assertEqual(cfg.get_dualPort_CFG(), {})                     # deleted: no comeback
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_portGroup_CFG(), {})

    def test_fresh_start(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_portGroup_CFG(), {})
        self.assertEqual(cfg._config[SCHEMA_KEY], CFG_SCHEMA)

    def test_getter_returns_a_copy(self):
        cfg = Main_CFG()
        cfg.set_portGroup_CFG({1: dict(primary=1, members=[1, 2])})
        cfg.get_portGroup_CFG()[1]['members'].append(9)
        self.assertEqual(cfg.get_portGroup_CFG()[1]['members'], [1, 2])


class TestBrokenEntries(TmpDataDirMixin, unittest.TestCase):
    """ CONFIG>AX25-1: a broken entry never blocks the start or reaches the window as exception """
    def test_takeover_failure_does_not_block_the_start(self):
        config = {'dualPort_cfg': dict(OLD_DUAL), SCHEMA_KEY: 1}
        with mock.patch('ax25.ax25_ports.port_group.portgroup_cfg_from_dualport', side_effect=RuntimeError('x')):
            migrate_main_cfg(config, backup=False)
        self.assertEqual(config['portGroup_cfg'], {})
        self.assertEqual(config[SCHEMA_KEY], 1)                        # review R16 S5: not marked done
        migrate_main_cfg(config, backup=False)                         # next start: taken over
        self.assertEqual(sorted(config['portGroup_cfg']), [1, 3])
        self.assertEqual(config[SCHEMA_KEY], CFG_SCHEMA)

    def test_one_broken_old_entry_does_not_cost_the_others(self):
        config = {'dualPort_cfg': dict(OLD_DUAL, x=dict(primary_port_id=object())), SCHEMA_KEY: 1}
        with mock.patch('ax25.ax25_ports.port_group._int', side_effect=_int_or_fail):
            migrate_main_cfg(config, backup=False)
        self.assertEqual(sorted(config['portGroup_cfg']), [1, 3])
        self.assertEqual(config[SCHEMA_KEY], CFG_SCHEMA)

    def test_deleted_port_leaves_its_group(self):
        cfg = Main_CFG()
        cfg.set_portGroup_CFG({1: dict(primary=1, members=[1, 2, 3], station_tx={'MD1ABC': 3}),
                               5: dict(primary=5, members=[5, 6])})
        for port_id in (1, 6):
            cfg._config['port_cfgs'][port_id] = {}
            self.assertTrue(cfg.del_port_CFG_fm_id(port_id))
        groups = cfg.get_portGroup_CFG()
        self.assertEqual(sorted(groups), [2])                          # primary 1 gone: 2 takes over
        self.assertEqual(groups[2]['members'], [2, 3])
        self.assertEqual(groups[2]['station_tx'], {'MD1ABC': 3})
        self.assertNotIn(5, cfg._config['dualPort_cfg'])

    def test_bad_key_skipped(self):
        cfg = Main_CFG()
        cfg.set_portGroup_CFG({'x': dict(primary=1, members=[1, 2]), 5: dict(primary=5, members=[5, 6])})
        self.assertEqual(sorted(cfg.get_portGroup_CFG()), [5])


class TestTransfer(TmpDataDirMixin, unittest.TestCase):
    def test_export_of_old_version_gives_port_groups(self):
        cfg = Main_CFG()
        old, new = T._new_section(cfg, 'dualport', {'dualPort_cfg': dict(OLD_DUAL)}, T.MODE_MERGE, [])
        self.assertEqual(sorted(new['portGroup_cfg']), [1, 3])
        self.assertEqual(new['portGroup_cfg'][1]['tx_mode'], 'last_rx')


if __name__ == '__main__':
    unittest.main()
