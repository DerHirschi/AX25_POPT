"""KOORDINATION D5 (R72): the console dialog of PRP > Options ("Set up the console ...", gui/settings/
prp_shell_section.py) with its new limits fits a screen of 1280x720 and 1536x810 - no cut
widget, no scroll bar - in every GUI language, also with 10 % wider fonts in the built-in themes. The dialog is a
window of its own over the settings window: it may be nearly as wide as the screen, its height is that of a page
(its title bar, the OK row below and the panel take the rest). Needs DISPLAY (xvfb)."""
import unittest

from settings_fit_base import THEMES, PageFitTest, all_langs
from test_gui_prp_shell_section import FakeProxy

OWN = 'MD2XYZ'


def dialog(parent, _owner):
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    from gui.settings.prp_shell_section import PRPShellSection
    state = dict(FakeProxy().st, on=True, calls=['MD1ABC-2', 'MD3QWE-7'], pairs=[[OWN, 'MD1ABC-2']],
                 warnings=[['prp_sh_warn_root', ''], ['prp_sh_warn_sudo', '']], brake=[['MD1ABC', 600]],
                 session={'owner': 'MD1ABC-15', 'age_s': 86399, 'idle_s': 3599})     # B17: the longest line
    return PRPShellSection(parent, lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language()), own_calls=[OWN],
                           proxy=FakeProxy(state), ask=lambda _t, _x: True)


# the dialog is a window of its own: nearly the screen's width; the height as a page (title bar, its OK row, panel)
DIALOG_ROOMS = ((1280 - 40, 720 - 110), (1536 - 40, 810 - 110))


class ShellDialogFit(PageFitTest):
    def setUp(self):
        super().setUp()
        from unittest import mock
        import settings_fit_base
        p = mock.patch.object(settings_fit_base, 'ROOMS', DIALOG_ROOMS)
        p.start()
        self.addCleanup(p.stop)

    def test_fits_in_every_language(self):
        self.assertFits(dialog, langs=all_langs())

    def test_fits_with_wider_fonts_in_every_theme(self):
        self.assertFitsWiderFonts(dialog, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
