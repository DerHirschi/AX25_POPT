import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""K2 part C (CONFIG>GUI-8): save_all_data() hands the main config to the background writer
after the GUI state was put into it."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain


class TestSaveAllData(unittest.TestCase):
    def test_request_save_after_gui_state(self):
        order = []
        fake = SimpleNamespace(
            monFrame=SimpleNamespace(sysMsg_to_monitor_task=lambda _t: None),
            _save_pacman=lambda: order.append('pacman'),       # R57: gui_pacman is the GUI's (GUI-183)
            _save_GUIvars=lambda: order.append('gui_vars'),
            _save_pw_pos=lambda: order.append('pw_pos'),
            guiChannels=SimpleNamespace(save_Channel_Vars=lambda: order.append('channels')),
        )
        # S2 (Fern-GUI step 1): the save is the command cfg.save over the window's UiClient
        with mock.patch.object(guiMain, 'core_call', side_effect=lambda *a, **k: order.append('save')) as rs:
            guiMain.PoPT_GUI_Main.save_all_data(fake)
        rs.assert_called_once_with(fake, 'cfg.save')
        self.assertEqual(order, ['pacman', 'gui_vars', 'pw_pos', 'channels', 'save'])


if __name__ == '__main__':
    unittest.main()
