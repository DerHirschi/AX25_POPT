import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config (B1): PRP-Admin SET of port configs must reach their own files (stations: local only, L17).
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

    def test_stations_not_writable_remotely(self):
        # L17 (DEV-Rechte, KOORDINATION>PRP-24): station configs (own calls, CLI type, texts) local only.
        # Before (B1) a remote SET reached the station file; now nothing is written.
        new = station('TEST1', stat_parm_Name='Ganz')
        new['stat_parm_ctext'] = 'Hallo'
        # B3 (R43, spec c570aeb8): the five station texts alone are writable now (tests/test_prp_admin_stat_texts.py)
        for key, value in (('stat_cfgs.TEST1.stat_parm_Name', 'Neu'), ('stat_cfgs.TEST1', new),
                           ('stat_cfgs.TEST1.stat_parm_utext', 'Info'), ('stat_cfgs.TEST9.stat_parm_Name', 'x'),
                           ('stat_cfgs', {'TEST2': station('TEST2', stat_parm_Name='Zwei')})):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
            self.assertIn('not writable remotely', ret['reason'], key)
        cfg = self._reload()
        self.assertEqual(cfg.get_stat_CFG_keys(), ['TEST1'])
        self.assertEqual(cfg.get_stat_CFG_fm_call('TEST1')['stat_parm_Name'], 'Alt')
        self.assertFalse(os.path.exists(os.path.join('data', 'userdata', 'TEST1', 'TEST1.ctx')))
        self.assertFalse(os.path.exists(os.path.join('data', 'userdata', 'TEST1', 'TEST1.utx')))

    def test_station_text_still_readable(self):
        os.makedirs(os.path.join('data', 'userdata', 'TEST1'), exist_ok=True)
        with open(os.path.join('data', 'userdata', 'TEST1', 'TEST1.ctx'), 'w') as file:
            file.write('Hallo')
        req = {'op': 'get', 'key': 'stat_cfgs.TEST1.stat_parm_ctext'}
        ret = json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))
        self.assertEqual((ret['status'], ret['value']), ('ok', 'Hallo'))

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
