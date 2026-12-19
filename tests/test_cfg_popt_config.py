import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K1: characterization tests of cfg/popt_config.py (Main_CFG) before the save rework.

Pinned: fresh start, file layout (stations/ports not in the main file), save/load round trip,
migration on load, station/port persistence and the getters that already return deep copies.
Tests marked "current behaviour" document what K4 is going to change (user decisions
2026-12-19, BERICHT_CONFIG_ANALYSE.md B8/B15); they get adapted in the same commit then.
Every test builds its own Main_CFG in a temporary working directory (paths are relative).
"""
import os
import pickle
import unittest

from cfg.cfg_fnc import save_all_port_cfg_to_file
from cfg.constant import CFG_MAIN_data_file, MAX_PORTS
from cfg.default_config import getNew_port_cfg, getNew_station_cfg, getNew_maniGUI_parm
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join('data', CFG_MAIN_data_file)


def write_main_file(data: dict):
    with open(MAIN_FILE, 'wb') as file:
        pickle.dump(data, file, 2)


def read_main_file() -> dict:
    with open(MAIN_FILE, 'rb') as file:
        return pickle.load(file)


def station(call, **kw):
    cfg = getNew_station_cfg()
    cfg.update(stat_parm_Call=call, **kw)
    return cfg


def port(nr, **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=nr, parm_PortName=f'P{nr}', parm_PortTyp='AXIP', parm_PortParm=('', 10093 + nr))
    cfg.update(kw)
    return cfg


class FreshStartTest(TmpDataDirMixin, unittest.TestCase):
    def test_all_default_keys_present(self):
        cfg = Main_CFG()
        self.assertEqual(set(cfg._config), set(cfg._default_cfg_tab))
        self.assertFalse(cfg.get_first_setup())
        self.assertEqual(cfg.get_stat_CFGs(), {})
        self.assertEqual(cfg.get_port_CFGs(), {})
        self.assertEqual(cfg.load_guiPARM_main(), getNew_maniGUI_parm())

    def test_fresh_start_writes_no_file(self):
        Main_CFG()
        self.assertFalse(os.path.exists(MAIN_FILE))

    def test_one_time_rights_markers_set(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_routing_cfg().get('cli_rights'), 2)
        self.assertEqual(cfg.get_security_cfg().get('cli_rights'), 1)


class SaveLoadTest(TmpDataDirMixin, unittest.TestCase):
    def test_main_file_is_protocol_2_without_stations_and_ports(self):
        cfg = Main_CFG()
        cfg._config['stat_cfgs']['TEST1'] = station('TEST1')
        cfg._config['port_cfgs'][0] = port(0)
        cfg.save_MAIN_CFG_to_file()
        data = read_main_file()
        self.assertEqual(data['stat_cfgs'], {})
        self.assertEqual(data['port_cfgs'], {})
        expected = dict(cfg._config)
        expected['stat_cfgs'] = {}
        expected['port_cfgs'] = {}
        with open(MAIN_FILE, 'rb') as file:
            self.assertEqual(file.read(), pickle.dumps(expected, 2))
        # in memory unchanged
        self.assertIn('TEST1', cfg.get_stat_CFGs())
        self.assertIn(0, cfg.get_port_CFGs())

    def test_round_trip(self):
        cfg = Main_CFG()
        cfg.set_first_setup(True)
        cfg.set_guiCFG_language(0)
        cfg.set_guiCFG_qth('Testort')
        cfg.set_Beacon_tasks([{'id': 1}])
        cfg.set_f_text_f_id(3, (b'text', 'UTF-8'))
        cfg.save_MAIN_CFG_to_file()
        cfg2 = Main_CFG()
        self.assertTrue(cfg2.get_first_setup())
        self.assertEqual(cfg2.get_guiCFG_language(), 0)
        self.assertEqual(cfg2.get_guiCFG_qth(), 'Testort')
        self.assertEqual(cfg2.get_Beacon_tasks(), [{'id': 1}])
        self.assertEqual(cfg2.get_f_text_fm_id(3), (b'text', 'UTF-8'))

    def test_save_load_save_keeps_content_and_gets_byte_stable(self):
        """ the first reload may change key order/object sharing (not the content);
        from the second save on the file is byte-stable """
        cfg = Main_CFG()
        cfg.set_guiCFG_qth('Testort')
        cfg.save_MAIN_CFG_to_file()
        first = read_main_file()
        Main_CFG().save_MAIN_CFG_to_file()
        self.assertEqual(read_main_file(), first)
        with open(MAIN_FILE, 'rb') as file:
            second = file.read()
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN_FILE, 'rb') as file:
            self.assertEqual(file.read(), second)


class MigrationTest(TmpDataDirMixin, unittest.TestCase):
    def _base(self):
        cfg = Main_CFG()
        data = dict(cfg._config)
        data['stat_cfgs'] = {}
        data['port_cfgs'] = {}
        return data

    def test_missing_top_key_gets_default(self):
        data = self._base()
        del data['dualPort_cfg']
        del data['gpio_cfg']
        write_main_file(data)
        cfg = Main_CFG()
        self.assertEqual(cfg.get_dualPort_CFG(), {})
        self.assertIn('gpio_cfg', cfg._config)

    def test_flat_merge_adds_missing_and_drops_unknown_sub_keys(self):
        data = self._base()
        gui = dict(data['gui_main_parm'])
        del gui['gui_parm_text_size']
        gui['gui_cfg_qth'] = 'Testort'
        gui['unknown_sub_key'] = 1
        data['gui_main_parm'] = gui
        write_main_file(data)
        cfg = Main_CFG()
        parm = cfg.load_guiPARM_main()
        self.assertEqual(parm['gui_parm_text_size'], getNew_maniGUI_parm()['gui_parm_text_size'])
        self.assertEqual(parm['gui_cfg_qth'], 'Testort')
        self.assertNotIn('unknown_sub_key', parm)

    def test_merge_is_flat_only(self):
        """ current behaviour: nested dicts are taken over as they are (K4: recursive merge) """
        data = self._base()
        bbs = dict(data['bbs_main'])
        nested_key = next((k for k, v in bbs.items() if isinstance(v, dict)), None)
        if nested_key is None:
            self.skipTest('no nested dict in bbs_main defaults')
        bbs[nested_key] = {'only_this': 1}
        data['bbs_main'] = bbs
        write_main_file(data)
        cfg = Main_CFG()
        self.assertEqual(cfg.get_BBS_cfg()[nested_key], {'only_this': 1})

    def test_unknown_top_key_is_deleted(self):
        """ current behaviour (B8): K4 keeps unknown keys (user decision, question 7) """
        data = self._base()
        data['key_of_a_newer_version'] = {'x': 1}
        write_main_file(data)
        cfg = Main_CFG()
        self.assertNotIn('key_of_a_newer_version', cfg._config)

    def test_legacy_pms_main_is_dropped(self):
        """ current behaviour (B15): _clean_old_CFGs runs before _update_BBS_cfg, so the
        old 'pms_main' -> 'bbs_main' migration never takes effect """
        data = self._base()
        data['pms_main'] = {'marker': 1}
        write_main_file(data)
        cfg = Main_CFG()
        self.assertNotIn('pms_main', cfg._config)
        self.assertNotIn('marker', cfg.get_BBS_cfg())

    def test_legacy_home_bbs_cfg_is_dropped(self):
        """ current behaviour (B15): the flat merge drops 'home_bbs_cfg' before
        _update_BBS_cfg could rename it to 'fwd_bbs_cfg' """
        data = self._base()
        bbs = dict(data['bbs_main'])
        bbs.pop('fwd_bbs_cfg', None)
        bbs['home_bbs_cfg'] = {'TEST2': {'x': 1}}
        data['bbs_main'] = bbs
        write_main_file(data)
        cfg = Main_CFG()
        self.assertNotIn('home_bbs_cfg', cfg.get_BBS_cfg())
        self.assertEqual(cfg.get_BBS_FWD_cfg('TEST2'), {})

    def test_routing_and_security_normalized(self):
        data = self._base()
        data['routing'] = {}
        data['security'] = {}
        write_main_file(data)
        cfg = Main_CFG()
        self.assertEqual(cfg.get_routing_cfg().get('cli_rights'), 2)
        self.assertTrue(cfg.get_security_cfg())


class StationPortTest(TmpDataDirMixin, unittest.TestCase):
    def test_station_saved_at_once_and_reloaded_with_defaults(self):
        cfg = Main_CFG()
        st = station('TEST1', stat_parm_Name='Name')
        self.assertTrue(cfg.set_stat_CFG_fm_conf(st))
        self.assertTrue(os.path.exists('data/userdata/TEST1/statTEST1.popt'))
        cfg2 = Main_CFG()
        self.assertEqual(cfg2.get_stat_CFG_fm_call('TEST1'), st)
        self.assertEqual(cfg2.get_stat_CFG_keys(), ['TEST1'])

    def test_old_station_file_gets_new_keys_and_loses_unknown(self):
        os.makedirs('data/userdata/TEST1')
        old = {'stat_parm_Call': 'TEST1', 'stat_parm_Name': 'Name', 'gone_key': 1}
        with open('data/userdata/TEST1/statTEST1.popt', 'wb') as file:
            pickle.dump(old, file, 2)
        cfg = Main_CFG()
        st = cfg.get_stat_CFG_fm_call('TEST1')
        self.assertEqual(set(st), set(getNew_station_cfg()))
        self.assertEqual(st['stat_parm_Name'], 'Name')

    def test_ports_only_saved_on_request(self):
        cfg = Main_CFG()
        self.assertTrue(cfg.set_port_CFG_fm_id(0, port(0)))
        self.assertFalse(os.path.exists('data/port0.popt'))
        cfg.save_PORT_CFG_to_file()
        self.assertTrue(os.path.exists('data/port0.popt'))
        self.assertEqual(Main_CFG().get_port_CFG_fm_id(0), port(0))

    def test_port_without_type_rejected(self):
        cfg = Main_CFG()
        self.assertFalse(cfg.set_port_CFG_fm_id(0, port(0, parm_PortTyp='')))
        self.assertEqual(cfg.get_port_CFGs(), {})

    def test_del_station_removes_folder_pipe_and_digi(self):
        cfg = Main_CFG()
        cfg.set_stat_CFG_fm_conf(station('TEST1'))
        cfg.set_pipe_CFG({'pipe_parm_own_call': 'TEST1', 'pipe_parm_port': 0})
        cfg.set_digi_CFG_f_call('TEST1', {'digi_enabled': True})
        self.assertTrue(cfg.del_stat_CFG_fm_call('TEST1'))
        self.assertFalse(os.path.exists('data/userdata/TEST1'))
        self.assertEqual(cfg.get_pipe_CFG(), {})
        self.assertEqual(cfg.get_digi_CFG(), {})


class DeepCopyGetterTest(TmpDataDirMixin, unittest.TestCase):
    """ getters that already return independent copies: must stay that way """

    def _assert_copy(self, getter):
        cfg = Main_CFG()
        first = getter(cfg)
        first['__test_marker__'] = 1
        self.assertNotIn('__test_marker__', getter(cfg))

    def test_deep_copy_getters(self):
        for getter in (lambda c: c.get_routing_cfg(), lambda c: c.get_security_cfg(),
                       lambda c: c.get_CFG_aprs_ais(), lambda c: c.get_CFG_aprs_igate(),
                       lambda c: c.get_CFG_aprs_digi(), lambda c: c.get_gpio_cfg(),
                       lambda c: c.get_BBS_cfg()):
            with self.subTest(getter=getter):
                self._assert_copy(getter)

    def test_aprs_ais_nested_copy(self):
        cfg = Main_CFG()
        ais = cfg.get_CFG_aprs_ais()
        ais['aprs_msg_pool']['__test__'] = 1
        self.assertNotIn('__test__', cfg.get_CFG_aprs_ais()['aprs_msg_pool'])


class SmallFixesTest(TmpDataDirMixin, unittest.TestCase):
    """ K4a: B9/B16 range checks, B10 default copies and dead getter """

    def test_port_id_range(self):
        cfg = Main_CFG()
        for bad in (-1, MAX_PORTS, MAX_PORTS + 5, True, '0', None):
            with self.subTest(port_id=bad):
                self.assertFalse(cfg.set_port_CFG_fm_id(bad, port(0)))
                self.assertEqual(cfg.get_port_CFG_fm_id(bad), {})
                self.assertFalse(cfg.del_port_CFG_fm_id(bad))
        self.assertEqual(cfg.get_port_CFGs(), {})
        self.assertTrue(cfg.set_port_CFG_fm_id(MAX_PORTS - 1, port(MAX_PORTS - 1)))
        self.assertTrue(cfg.del_port_CFG_fm_id(MAX_PORTS - 1))

    def test_port_file_out_of_range_not_written(self):
        save_all_port_cfg_to_file({MAX_PORTS: port(MAX_PORTS), 0: port(0)})
        self.assertEqual(sorted(os.listdir('data')), ['port0.popt', 'userdata'])

    def test_f_text_id_range(self):
        cfg = Main_CFG()
        for bad in (0, 13, -1):
            with self.subTest(f_id=bad):
                self.assertFalse(cfg.set_f_text_f_id(bad, (b'x', 'UTF-8')))
        self.assertTrue(cfg.set_f_text_f_id(12, (b'x', 'UTF-8')))
        self.assertNotIn(0, cfg.load_guiPARM_main()['gui_f_text_tab'])

    def test_plain_defaults_are_copies(self):
        cfg = Main_CFG()
        cfg._config['aprs_node_tab']['X'] = 1
        cfg._config['conn_history'].append(1)
        self.assertEqual(cfg.get_default_CFG_by_key('aprs_node_tab'), {})
        self.assertEqual(cfg.get_default_CFG_by_key('conn_history'), [])
        self.assertIsNot(cfg.get_default_CFG_by_key('beacon_tasks'), cfg.get_default_CFG_by_key('beacon_tasks'))

    def test_get_CFG_by_key_keeps_type_of_default(self):
        cfg = Main_CFG()
        del cfg._config['conn_history']
        self.assertEqual(cfg.get_CFG_by_key('conn_history'), [])

    def test_dead_style_getter_removed(self):
        self.assertFalse(hasattr(Main_CFG, 'get_guiCFG_STYLE_NAME'))


if __name__ == '__main__':
    unittest.main()
