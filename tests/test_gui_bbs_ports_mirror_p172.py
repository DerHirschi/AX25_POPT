"""
PRIO 172 S5 (KOORDINATION, list GUI-2>GUI-51 item 1): BBS settings, tabs Partner and FWD ports read the station's
ports and calls over the main window's config mirror. Before, without a popt_cfg (the BBS settings window never
passes one) they took POPT_CFG - in a remote GUI the config of the computer it runs on: port names, kinds, the AXIP
self-loop and the own calls of the partner warnings were the local ones. Counter-check: POPT_CFG holds other
ports and calls; they must not show. Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from tkinter import ttk
from unittest import mock

from cfg.cfg_mirror import CfgMirror
from cfg.cfg_versions import AreaVersions
from cfg.popt_config import POPT_CFG

import test_bbs_settings_bs3 as _bs3


class StationCfg:
    """ the station's config as the mirror of a remote GUI holds it (only what the two tabs read) """
    def __init__(self):
        self.versions = AreaVersions()
        self._cfg_lock = threading.RLock()

    @staticmethod
    def get_port_CFGs():
        return {5: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'STA70cm'}, 7: {'parm_PortTyp': 'AXIP'}}

    @staticmethod
    def get_stat_CFG_keys():
        return ['MD5STA']


LOCAL_PORTS = {0: {'parm_PortTyp': 'KISSSER', 'parm_PortName': 'LOCAL2m'}}


class TestOverTheMirror(_bs3._Base):
    def setUp(self):
        super().setUp()
        self.root_win.cfg_mirror = CfgMirror(cfg=StationCfg())
        for name, value in (('get_port_CFGs', LOCAL_PORTS), ('get_stat_CFG_keys', ['MD6LOC'])):
            patcher = mock.patch.object(POPT_CFG, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_partner_tab_ports_and_calls_of_the_station(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Partner_Settings as mod
        tab = mod.BBSPartnerSettings(ttk.Notebook(self.root), self.root_win)
        self.addCleanup(tab.destroy_win)
        self.assertEqual(set(tab._ports), {5, 7})                         # before: {0} (POPT_CFG)
        calls = mod.own_calls(self.cfg, tab._popt_cfg)
        self.assertIn('MD5STA', calls)
        self.assertNotIn('MD6LOC', calls)

    def test_fwd_port_tab_names_of_the_station(self):
        from gui.bbs_gui.bbs_settings.guiBBS_fwdPort_Settings import BBS_FWD_PortSettings
        tab = BBS_FWD_PortSettings(ttk.Notebook(self.root), self.root_win)
        self.addCleanup(tab.destroy_win)
        self.assertEqual(tab._names, {5: 'STA70cm', 7: ''})               # before: {0: 'LOCAL2m'}

    def test_counter_check_a_given_popt_cfg_wins(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt())
        self.addCleanup(tab.destroy_win)
        self.assertEqual(set(tab._ports), {0, 3})


if __name__ == '__main__':
    unittest.main()
