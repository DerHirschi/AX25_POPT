import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GCV-6/7 (R83): the locked state of File transfer and PRP (fields the station sent masked, the hint names them -
tests/test_gui_gcv67_masked_r83.py) fits the settings window: 11 languages, every theme, +10 % fonts, 1280x720
and 1536x810 (settings_fit_base, no scroll bar)."""
import unittest
from unittest.mock import patch

from cfg.ft_cfg import getNew_ft_cfg
from settings_fit_base import THEMES, PageFitTest, all_langs

MASK = '***'


class TestMaskedFits(PageFitTest):
    def test_ft_locked_fits(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiFTSettings import FTSettings
        ft = dict(getNew_ft_cfg(), share_gets_per_hour=MASK, share_upload_total_kb=MASK, share_max_file_kb=MASK,
                  share_upload_max_file_kb=MASK, share_upload_call_kb=MASK)
        with patch.dict(POPT_CFG._config, {'ft_cfg': ft}):
            top, page = self.build(FTSettings, 1064, 610)
            self.assertEqual(len(page.masked), 5)               # the state measured below
            top.destroy()
            self.assertFitsWiderFonts(FTSettings, langs=all_langs(), themes=THEMES)

    def test_prp_locked_fits(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiPRPSettings import PRPSettings
        prp = dict(POPT_CFG._config.get('prp_cfg') or {}, handshake_timeout=MASK, admin_run_cmd_whitelist=MASK)
        with patch.dict(POPT_CFG._config, {'prp_cfg': prp}):
            top, page = self.build(PRPSettings, 1064, 610)
            self.assertEqual(page.masked, ['admin_run_cmd_whitelist', 'handshake_timeout'])
            top.destroy()
            self.assertFitsWiderFonts(PRPSettings, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
