import cli  # noqa: F401  (import order: avoids circular imports)
"""
Old configs hunt (KOORDINATION>CONFIG-37): configs written by PoPT 2.114.33, 2.122.4 and 2.127.11 (tests/old_cfg,
built with the old code) load, migrate and save without a crash, without a WARNING about wrong types and without
losing a value of the sysop; a second load of the saved files changes nothing.
"""
import os
import pickle
import shutil
import unittest

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_cfg')
VERSIONS = ('v2_114_33', 'v2_122_4', 'v2_127_11')


def _files(base):
    out = {}
    for root, _dirs, files in os.walk(base):
        for name in files:
            if name.endswith('.popt'):
                path = os.path.join(root, name)
                with open(path, 'rb') as file:
                    out[os.path.relpath(path, base)] = pickle.load(file)
    return out


class OldVersions(TmpDataDirMixin, unittest.TestCase):

    def _load(self, version):
        shutil.rmtree('data')
        shutil.copytree(os.path.join(HERE, version), 'data')
        with self.assertLogs('PoPT', level='INFO') as logs:
            cfg = Main_CFG()
            cfg.save_MAIN_CFG_to_file()
            cfg.save_PORT_CFG_to_file()
            self.assertTrue(cfg.flush_saves(10))
        return cfg, '\n'.join(logs.output)

    def test_load_migrate_save(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                cfg, log = self._load(version)
                self.assertNotIn('wrong type', log)
                self.assertNotIn('cannot be read', log)
                self.assertNotIn('ERROR', log)
                self.assertEqual(sorted(cfg.get_stat_CFGs()), ['MD1ABC', 'MD1ABC-5', 'MD1ABC-8'])
                ports = cfg.get_port_CFGs()
                self.assertEqual((ports[0]['parm_PortTyp'], list(ports[0]['parm_PortParm'])),
                                 ('KISSTCP', ['192.0.2.10', 10093]))
                self.assertEqual(cfg.get_stationCalls_fm_port(0), ['MD1ABC', 'MD1ABC-8'])
                bbs = cfg.get_BBS_cfg()
                self.assertEqual((bbs['user'], bbs['regio']), ('MD1ABC-8', '#HH.DEU.EU'))
                partner = bbs['fwd_bbs_cfg']['MD2BBS']
                self.assertEqual((partner['dest_call'], partner['regio']), ('MD2BBS', '#BER.DEU.EU'))
                self.assertIn('conn_window', partner)
                self.assertTrue(bbs['auto_conn'])                           # block A, schema step 5
                self.assertEqual(cfg.load_guiPARM_main()['gui_cfg_locator'], 'JO53AA')
                self.assertEqual(cfg.get_Beacon_tasks()[0]['text'], 'old beacon')

    def test_kiss_bytes_kept(self):
        cfg, _log = self._load('v2_114_33')
        self.assertEqual(cfg.get_port_CFGs()[0]['parm_kiss_init_cmd'], b'\x1b@K\r')   # ax25Kiss converts it

    def test_second_load_changes_nothing(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                self._load(version)
                first = _files('data')
                self._load_again()
                self.assertEqual(_files('data'), first)

    def _load_again(self):
        cfg = Main_CFG()
        cfg.save_MAIN_CFG_to_file()
        cfg.save_PORT_CFG_to_file()
        self.assertTrue(cfg.flush_saves(10))


if __name__ == '__main__':
    unittest.main()
