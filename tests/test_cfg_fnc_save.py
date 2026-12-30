import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K1: characterization tests of the file layer (cfg/cfg_fnc.py, UserDB.save_data,
MH.save_mh_data) before the atomic-save rework (Cleanup AP-2).

They pin what must NOT change: file names, pickle protocol, byte-identical content, what is
skipped or rejected. Error handling (truncated file after a failed dump) is covered by the
AP-2 tests and is left out here on purpose.
All tests run in a temporary working directory: the PoPT paths are relative ('data/...').
"""
import copy
import json
import os
import pickle
import threading
import unittest
from unittest.mock import patch

from cfg import cfg_fnc
from cfg.cfg_fnc import cleanup_obj_dict
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg_tmpdir import TmpDataDirMixin


class PickleFileTest(TmpDataDirMixin, unittest.TestCase):
    def test_save_writes_protocol_2_byte_identical(self):
        data = {'a': 1, 'b': (b'\x00\xff', 'UTF-8'), 3: [1.5, None], 'n': {'x': {'y': True}}}
        cfg_fnc.save_to_pickle_file('test.popt', data)
        self.assertEqual(self.read_bytes('data/test.popt'), pickle.dumps(data, 2))

    def test_save_overwrites_existing_file(self):
        cfg_fnc.save_to_pickle_file('test.popt', {'old': 'x' * 1000})
        cfg_fnc.save_to_pickle_file('test.popt', {'new': 1})
        self.assertEqual(self.read_bytes('data/test.popt'), pickle.dumps({'new': 1}, 2))

    def test_save_into_subdir_of_data(self):
        os.makedirs('data/userdata/TEST1')
        cfg_fnc.save_to_pickle_file('userdata/TEST1/x.popt', [1, 2])
        self.assertEqual(cfg_fnc.load_fm_pickle_file('userdata/TEST1/x.popt'), [1, 2])

    def test_load_roundtrip(self):
        data = {'k': [1, 2, 3], 'b': b'abc'}
        cfg_fnc.save_to_pickle_file('test.popt', data)
        self.assertEqual(cfg_fnc.load_fm_pickle_file('test.popt'), data)

    def test_load_missing_or_empty_returns_empty_string(self):
        self.assertEqual(cfg_fnc.load_fm_pickle_file('missing.popt'), '')
        open('data/empty.popt', 'wb').close()
        self.assertEqual(cfg_fnc.load_fm_pickle_file('empty.popt'), '')

    def test_save_leaves_no_extra_files(self):
        cfg_fnc.save_to_pickle_file('test.popt', {'a': 1})
        cfg_fnc.save_to_pickle_file('test.popt', {'a': 2})
        self.assertEqual(sorted(os.listdir('data')), ['test.popt', 'userdata'])


class JsonFileTest(TmpDataDirMixin, unittest.TestCase):
    def test_save_json_byte_identical(self):
        data = {'a': [1, 2], 'b': 'äö', 'c': {'d': None}}
        cfg_fnc.save_to_json_file('test.json', data)
        with open('data/test.json', encoding=None) as file:
            self.assertEqual(file.read(), json.dumps(data))

    def test_json_roundtrip_and_missing(self):
        cfg_fnc.save_to_json_file('test.json', {'x': [1, {'y': 2}]})
        self.assertEqual(cfg_fnc.load_fm_json_file('test.json'), {'x': [1, {'y': 2}]})
        self.assertEqual(cfg_fnc.load_fm_json_file('missing.json'), '')


class StationFileTest(TmpDataDirMixin, unittest.TestCase):
    def _stat(self, call, **kw):
        cfg = getNew_station_cfg()
        cfg.update(stat_parm_Call=call, **kw)
        return cfg

    def test_station_file_path_and_content(self):
        cfg = self._stat('TEST1', stat_parm_Name='Name')
        self.assertTrue(cfg_fnc.save_station_CFG_to_file(cfg))
        path = 'data/userdata/TEST1/statTEST1.popt'
        self.assertEqual(self.read_bytes(path), pickle.dumps(cfg, 2))

    def test_station_save_failure_reported(self):
        # CLEANUP>CONFIG-15 NIT: a failed write is no success; the old file stays
        cfg = self._stat('TEST1', stat_parm_Name='old')
        self.assertTrue(cfg_fnc.save_station_CFG_to_file(cfg))
        broken = self._stat('TEST1', stat_parm_Name=threading.Lock())     # TypeError: cannot pickle
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(cfg_fnc.save_station_CFG_to_file(broken))
        self.assertEqual(self.read_bytes('data/userdata/TEST1/statTEST1.popt'), pickle.dumps(cfg, 2))

    def test_station_rejects_empty_and_default_call(self):
        self.assertFalse(cfg_fnc.save_station_CFG_to_file({}))
        self.assertFalse(cfg_fnc.save_station_CFG_to_file(self._stat('')))
        self.assertFalse(cfg_fnc.save_station_CFG_to_file(getNew_station_cfg()))   # NOCALL
        self.assertEqual(os.listdir('data/userdata'), [])

    def test_get_all_stat_cfgs_reads_folders_and_skips_missing_files(self):
        cfg_fnc.save_station_CFG_to_file(self._stat('TEST1'))
        cfg_fnc.save_station_CFG_to_file(self._stat('TEST2'))
        os.makedirs('data/userdata/TEST3')            # folder without station file
        ret = cfg_fnc.get_all_stat_CFGs()
        self.assertEqual(sorted(ret), ['TEST1', 'TEST2'])
        self.assertEqual(ret['TEST1'], self._stat('TEST1'))


class PortFileTest(TmpDataDirMixin, unittest.TestCase):
    def _port(self, nr, **kw):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=nr, parm_PortName=f'P{nr}', parm_PortTyp='AXIP', parm_PortParm=('', 10093 + nr))
        cfg.update(kw)
        return cfg

    def test_ports_saved_per_file_and_loaded(self):
        cfgs = {0: self._port(0), 2: self._port(2)}
        self.assertTrue(cfg_fnc.save_all_port_cfg_to_file(cfgs))
        self.assertEqual(self.read_bytes('data/port0.popt'), pickle.dumps(cfgs[0], 2))
        self.assertEqual(self.read_bytes('data/port2.popt'), pickle.dumps(cfgs[2], 2))
        self.assertEqual(cfg_fnc.load_all_port_cfg_fm_file(), cfgs)

    def test_port_with_other_port_nr_is_skipped(self):
        cfg_fnc.save_all_port_cfg_to_file({1: self._port(5)})
        self.assertFalse(os.path.exists('data/port1.popt'))
        self.assertFalse(os.path.exists('data/port5.popt'))

    def test_empty_port_cfgs_returns_false(self):
        self.assertFalse(cfg_fnc.save_all_port_cfg_to_file({}))

    def test_del_port_data(self):
        cfg_fnc.save_all_port_cfg_to_file({3: self._port(3)})
        cfg_fnc.del_port_data(3)
        self.assertFalse(os.path.exists('data/port3.popt'))


class UserDBFileTest(TmpDataDirMixin, unittest.TestCase):
    def test_userdb_json_content(self):
        from UserDB.UserDBmain import USER_DB, Client
        ent = Client()
        ent.Call = 'TEST1'
        ent.Name = 'Name'
        ent.last_conn = '01/02/26 10:11:12'      # already a string: save_data leaves it as it is
        db = {'TEST1': ent}
        with patch.object(USER_DB, 'db', db):
            USER_DB.save_data()     # model v2 (A3 S0): the first save records source/time of the public fields
            from UserDB.UserDBmain import _entry_snapshot     # B19: only values off the class default
            expected = json.dumps({'TEST1': _entry_snapshot(ent)})
            self.assertIn('name', ent.meta)
            USER_DB.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            self.assertEqual(file.read(), expected)


class MHFileTest(TmpDataDirMixin, unittest.TestCase):
    def test_mh_pickle_content(self):
        from ax25.ax25_util.ax25Statistics import MH, MyHeard
        heard = MyHeard()
        heard.own_call = 'TEST1'
        heard.pac_n = 7
        mh = MH.__new__(MH)
        mh._lock = threading.Lock()
        mh._MH_db = {0: {'TEST1': heard}}
        expected = copy.deepcopy(mh._MH_db)
        for k in list(expected.keys()):
            expected[k] = cleanup_obj_dict(expected[k])
        with patch.object(mh, '_save_to_cfg', create=True):
            mh.save_mh_data()
        self.assertEqual(self.read_bytes('data/mh_data.popt'), pickle.dumps(expected, pickle.HIGHEST_PROTOCOL))


if __name__ == '__main__':
    unittest.main()
