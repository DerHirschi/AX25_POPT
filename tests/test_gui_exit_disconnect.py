"""PRIO 34 (CORE>GUI-4): the GUI never disconnects at exit - close_popt() runs the shutdown step 'disconnect_all'.
S2 (KOORDINATION>GUI-177, B6): the window's end goes over core_boot - ports held first, the sound closed, close_popt
in its own thread; the old hard disconnect for a core without the step is gone (core/shutdown_disconnect.py is
there since DEV-Core 43fbbbb2)."""
import unittest
from unittest import mock

from gui.guiMain import guiMain
from gui.guiMain.core_boot import CoreBoot


def closing_gui():
    core = mock.Mock()
    gui = guiMain.PoPT_GUI_Main.__new__(guiMain.PoPT_GUI_Main)
    gui._quit = False
    order = []
    gui.core_boot = CoreBoot(core)
    core.close_sound_PH.side_effect = lambda: order.append('sound')
    core.close_popt.side_effect = lambda: order.append('close_popt')
    gui._GuiTasker = mock.Mock()
    gui._block_ports_for_closing = mock.Mock(side_effect=lambda: order.append('ports'))
    gui._splash_exit_start = mock.Mock(side_effect=lambda: order.append('splash'))
    gui.add_thread_gc = mock.Mock()
    gui.monFrame = mock.Mock()
    gui.toplevel_manager = mock.Mock()
    gui.save_all_data = mock.Mock(side_effect=lambda save_cfg=True: order.append(('save', save_cfg)))
    gui._getTabStr = lambda key: key
    return gui, core, order


class TestExitOverCoreBoot(unittest.TestCase):
    def test_order_and_no_disconnect_by_the_window(self):
        gui, core, order = closing_gui()
        with mock.patch.object(CoreBoot, 'close_core', autospec=True,
                               side_effect=lambda boot: boot._popt_handler.close_popt()) as close_core:
            gui._destroy_win()
        self.assertEqual(order, ['ports', 'splash', 'sound', ('save', False), 'close_popt'])
        close_core.assert_called_once()
        self.assertTrue(gui._quit and gui._GuiTasker.quit)
        core.connection_manager.disco_all_Conn.assert_not_called()

    def test_second_close_does_nothing(self):
        gui, core, order = closing_gui()
        gui._quit = True
        gui._destroy_win()
        self.assertEqual(order, [])

    def test_no_old_disconnect_path_left(self):
        self.assertFalse(hasattr(guiMain, '_has_shutdown_disconnect'))


if __name__ == '__main__':
    unittest.main()
