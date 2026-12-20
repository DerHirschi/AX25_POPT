import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config (B1): PRP-Admin SET of station and port configs must reach their own files.
Before, only the main config was saved (which never holds stations/ports) and the change
was lost on the next start.
"""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode


def station(call, **kw):
    cfg = getNew_station_cfg()
    cfg.update(stat_parm_Call=call, **kw)
    return cfg


class PRPAdminConfigPersistTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        patcher = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        handler = SimpleNamespace(prp_root=SimpleNamespace(prp_rights=None), uid='TEST1:TEST2',
                                  has_admin_access=True, remote_logged_in=True)   # P-M1: set needs login
        self.mod = AdminConfigModule(handler)
        self.cfg.set_stat_CFG_fm_conf(station('TEST1', stat_parm_Name='Alt'))

    def _set(self, key, value):
        req = {'op': 'set', 'key': key, 'value': _cfg_encode(value)}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _reload(self):
        return Main_CFG()

    def test_station_field_survives_restart(self):
        self.assertEqual(self._set('stat_cfgs.TEST1.stat_parm_Name', 'Neu')['status'], 'ok')
        self.assertEqual(self.cfg.get_stat_CFG_fm_call('TEST1')['stat_parm_Name'], 'Neu')
        self.assertEqual(self._reload().get_stat_CFG_fm_call('TEST1')['stat_parm_Name'], 'Neu')

    def test_whole_station_survives_restart_and_texts_go_to_files(self):
        new = station('TEST1', stat_parm_Name='Ganz')
        new['stat_parm_ctext'] = 'Hallo'
        self.assertEqual(self._set('stat_cfgs.TEST1', new)['status'], 'ok')
        st = self._reload().get_stat_CFG_fm_call('TEST1')
        self.assertEqual(st['stat_parm_Name'], 'Ganz')
        self.assertNotIn('stat_parm_ctext', st)
        with open(os.path.join('data', 'userdata', 'TEST1', 'TEST1.ctx')) as file:
            self.assertEqual(file.read(), 'Hallo')

    def test_text_field_goes_to_file(self):
        self.assertEqual(self._set('stat_cfgs.TEST1.stat_parm_itext', 'Info')['status'], 'ok')
        with open(os.path.join('data', 'userdata', 'TEST1', 'TEST1.itx')) as file:
            self.assertEqual(file.read(), 'Info')

    def test_unknown_station_field_set_is_refused(self):
        ret = self._set('stat_cfgs.TEST9.stat_parm_Name', 'x')
        self.assertEqual(ret['status'], 'error')
        self.assertEqual(self.cfg.get_stat_CFG_fm_call('TEST9'), {})
        self.assertFalse(os.path.exists(os.path.join('data', 'userdata', 'TEST9')))

    def test_call_cannot_be_renamed(self):
        self.assertEqual(self._set('stat_cfgs.TEST1.stat_parm_Call', 'TEST2')['status'], 'error')
        self.assertEqual(self.cfg.get_stat_CFG_keys(), ['TEST1'])

    def test_all_stations_at_once(self):
        ret = self._set('stat_cfgs', {'TEST2': station('TEST2', stat_parm_Name='Zwei')})
        self.assertEqual(ret['status'], 'ok')
        cfg = self._reload()
        self.assertEqual(sorted(cfg.get_stat_CFG_keys()), ['TEST1', 'TEST2'])
        self.assertEqual(cfg.get_stat_CFG_fm_call('TEST2')['stat_parm_Name'], 'Zwei')

    def test_port_change_survives_restart(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('', 10093))
        self.cfg.set_port_CFG_fm_id(0, port)
        self.cfg.save_PORT_CFG_to_file()
        self.assertEqual(self._set('port_cfgs.0.parm_PortName', 'Neu')['status'], 'ok')
        self.assertEqual(self._reload().get_port_CFG_fm_id(0)['parm_PortName'], 'Neu')

    def test_main_section_still_saved(self):
        self.assertEqual(self._set('gui_main_parm.gui_cfg_qth', 'Testort')['status'], 'ok')
        self.assertEqual(self._reload().get_guiCFG_qth(), 'Testort')


if __name__ == '__main__':
    unittest.main()
