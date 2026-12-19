import cli  # noqa: F401  (test bootstrap: project path)
import unittest

from cfg.cfg_migrate import merge_defaults
from cfg.default_config import getNew_maniGUI_parm

NEW_KEYS = {
    'gui_cfg_mon_ports_off': [],
    'gui_cfg_mon_filter': {},
    'gui_cfg_mon_cat_colors': {},
    'gui_cfg_fullscreen': False,
    'gui_cfg_menubar': True,
}


class GuiParmDefaultsTest(unittest.TestCase):
    """ gui_main_parm keys agreed with DEV-GUI (G4 monitor filter, G6 window/colors). """

    def test_defaults(self):
        cfg = getNew_maniGUI_parm()
        for key, value in NEW_KEYS.items():
            self.assertEqual(cfg[key], value, key)

    def test_no_shared_objects(self):
        a, b = getNew_maniGUI_parm(), getNew_maniGUI_parm()
        a['gui_cfg_mon_ports_off'].append(1)
        a['gui_cfg_mon_filter']['enabled'] = True
        a['gui_cfg_mon_cat_colors']['aprs'] = {'on': True}
        self.assertEqual(b['gui_cfg_mon_ports_off'], [])
        self.assertEqual(b['gui_cfg_mon_filter'], {})
        self.assertEqual(b['gui_cfg_mon_cat_colors'], {})

    def test_old_config_gets_keys(self):
        old = {'gui_cfg_mon_scroll': False}
        merged = merge_defaults(getNew_maniGUI_parm(), old)
        self.assertFalse(merged['gui_cfg_mon_scroll'])
        for key, value in NEW_KEYS.items():
            self.assertEqual(merged[key], value, key)

    def test_stored_values_kept_unmixed(self):
        stored = {'gui_cfg_mon_ports_off': [2],
                  'gui_cfg_mon_filter': {'version': 1, 'enabled': True},
                  'gui_cfg_mon_cat_colors': {'prp': {'on': True, 'fg': '#00ff00'}},
                  'gui_cfg_fullscreen': True, 'gui_cfg_menubar': False}
        merged = merge_defaults(getNew_maniGUI_parm(), stored)
        for key, value in stored.items():
            self.assertEqual(merged[key], value, key)


if __name__ == '__main__':
    unittest.main()
