import cli  # noqa: F401  (import order: avoids circular imports)
"""RC gap audit: the PACSAT row (switch plus ports) on the 'File area' tab of the file transfer settings fits at
1280x720 and 1536x810 in all 11 languages, also with 10 % wider fonts (DEV-GUI-2: ws and the Pis differ)."""
import unittest

from settings_fit_base import PageFitTest, all_langs
from fit_themes import each_theme  # noqa: E402


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestFTPacsatRowFits(PageFitTest):
    def _page(self):
        from gui.settings.guiFTSettings import FTSettings
        return FTSettings

    def test_eleven_languages(self):
        self.assertEqual(len(all_langs()), 11)
        self.assertFits(self._page(), langs=all_langs())

    def test_eleven_languages_wider_fonts(self):
        self.assertFitsWiderFonts(self._page(), langs=all_langs())


if __name__ == '__main__':
    unittest.main()
