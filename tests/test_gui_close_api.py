import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.guiToplevelBase import CLOSE_METHODS


class TestSettingsWindowsCloseApi(unittest.TestCase):
    """ Every window opened through ToplevelManager.open_settings_window offers destroy_win
        (gui_smoke closes them that way; before the PipeToolSettings alias the failing close
        left the shared slot occupied and masked the following windows). """

    def test_settings_windows_have_destroy_win(self):
        from gui.guiMain import guiMain_ToplevelManager as tm
        classes = (tm.PrivilegWin, tm.KeyBindsHelp, tm.About, tm.APRSSettingsMain,
                   tm.FileTransferManager, tm.PipeToolSettings, tm.LinkHolderSettings,
                   tm.BBSSettingsMain, tm.SettingsMain)
        for cls in classes:
            with self.subTest(cls=cls.__name__):
                self.assertTrue(callable(getattr(cls, 'destroy_win', None)))

    def test_pipe_tool_alias(self):
        from gui.settings.guiPipeToolSettings import PipeToolSettings
        self.assertIs(PipeToolSettings.destroy_win, PipeToolSettings._destroy_win)

    def test_close_methods_order(self):
        self.assertEqual(CLOSE_METHODS[0], 'destroy_win')
        self.assertNotIn('_on_close', CLOSE_METHODS)


if __name__ == '__main__':
    unittest.main()
