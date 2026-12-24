"""PRIO 58e / gap audit R42 B1 (A12, A16, A18): the FWDNEG switches, the FWDNEG block list and the guest PN to
the sysop had a model setter (general_model, DEV-BBS) but no way to set them in the GUI. Tab "General" now shows
them. Calls MD<n>xxx only. Tk tests need a display (xvfb) and are skipped without."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk
from types import SimpleNamespace

from gui.bbs_gui.bbs_settings import general_model as gm
from test_bbs_settings_bs2 import _cfg, _tk_root
from bbs_settings_link import DirectLink

NEW = ('fwdneg_accept', 'fwdneg_send_path', 'guest_sp_sysop', 'fwdneg_block')


class TestGeneralFwdneg(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def _tab(self, cfg):
        from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
        self.cfg = cfg
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.cfg, get_bbs_link=lambda: DirectLink(None))
        return BBSGeneralSettings(ttk.Notebook(self.root), root_win)

    def test_every_model_field_has_a_widget(self):
        """ the gap itself: a field of the model without a widget can only be set by import """
        tab = self._tab(_cfg())
        shown = set(tab._vars)
        missing = [k for k in gm.FIELDS if k not in shown and k != 'single_auto_conn']
        self.assertEqual(missing, [])
        for key in NEW:
            self.assertIn(key, shown)

    def test_old_config_defaults_and_no_change(self):
        cfg = _cfg()
        for key in NEW:
            cfg.pop(key, None)
        tab = self._tab(cfg)
        self.assertFalse(tab._vars['fwdneg_accept'].get())          # off by default
        self.assertTrue(tab._vars['fwdneg_send_path'].get())        # model default for an old config
        self.assertFalse(tab._vars['guest_sp_sysop'].get())
        self.assertEqual(tab._vars['fwdneg_block'].get(), '')
        self.assertFalse(tab.has_changes())

    def test_switches_and_block_list_saved(self):
        tab = self._tab(_cfg())
        tab._vars['fwdneg_accept'].set(True)
        tab._vars['fwdneg_send_path'].set(False)
        tab._vars['guest_sp_sysop'].set(True)
        tab._vars['fwdneg_block'].set('md9spm, MD8XYZ md9spm')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertTrue(self.cfg['fwdneg_accept'])
        self.assertFalse(self.cfg['fwdneg_send_path'])
        self.assertTrue(self.cfg['guest_sp_sysop'])
        self.assertEqual(self.cfg['fwdneg_block'], ['MD9SPM', 'MD8XYZ'])
        tab.saved()
        self.assertFalse(tab.has_changes())

    def test_wrong_call_in_block_list_writes_nothing(self):
        tab = self._tab(_cfg(fwdneg_block=['MD9SPM']))
        tab._vars['fwdneg_block'].set('MD9SPM no/call')
        tab._vars['fwdneg_accept'].set(True)
        self.assertFalse(tab.save_config())
        self.assertEqual(self.cfg['fwdneg_block'], ['MD9SPM'])
        self.assertFalse(self.cfg.get('fwdneg_accept', False))
        self.assertTrue(tab.error_lines())

    def test_tips_attached(self):
        tab = self._tab(_cfg())
        self.assertGreaterEqual(len(tab._tips), 4)


if __name__ == '__main__':
    unittest.main()
