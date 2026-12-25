import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""logscan r42 (smoke): opening the BBS settings logged 'String table: no entry for key 'bbs_tip_pn_fwd'' (and
bbs_tip_pn_prio, bbs_tip_bl_fwd) - the tabs look for an optional tooltip per field, most fields have none.
SettingsTab._get_optional asks without the WARNING; a real tooltip is still shown."""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock
from tkinter import ttk

from cfg.default_config import getNew_BBS_cfg
from tests.test_bbs_settings_bs3 import _partner, _tk_root
from bbs_settings_link import DirectLink


class OptionalTipsTest(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS')})
        # get_strTab warns once per key and process: start with a clean slate, or an earlier test hides it
        patcher = mock.patch('fnc.str_fnc._STR_WARNED', set())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _no_string_warnings(self, build):
        with self.assertLogs('PoPT', logging.DEBUG) as cm:
            logging.getLogger('PoPT').debug('start')
            tab = build()
        self.addCleanup(tab.destroy_win)
        self.assertEqual([line for line in cm.output if 'String table: no entry' in line], [])
        return tab

    def test_routing_tab_opens_without_string_warnings(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        tab = self._no_string_warnings(lambda: BBSRoutingSettings(
            ttk.Notebook(self.root), SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg)))
        self.assertTrue(tab._tips)                                      # existing tooltips are still attached

    def test_general_tab_opens_without_string_warnings(self):
        from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
        self._no_string_warnings(lambda: BBSGeneralSettings(
            ttk.Notebook(self.root),
            SimpleNamespace(get_root_pms_cfg=lambda: self.cfg, get_bbs_link=lambda: DirectLink(None))))

    def test_get_optional(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        tab = BBSRoutingSettings(ttk.Notebook(self.root),
                                 SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg))
        self.addCleanup(tab.destroy_win)
        self.assertEqual(tab._get_optional('bbs_tip_no_such_field'), '')
        self.assertEqual(tab._get_optional('bbs_tip_pn_fwd_auto_path'), tab._get('bbs_tip_pn_fwd_auto_path'))


if __name__ == '__main__':
    unittest.main()
