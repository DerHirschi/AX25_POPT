"""PRIO 34 (CORE>GUI-4): the GUI no longer disconnects hard at exit when the core has the shutdown step
'disconnect_all'; without it (older core) the old hard disconnect stays."""
import importlib.util
import unittest
from unittest import mock

from gui.guiMain import guiMain


class _Conns:
    def __init__(self):
        self.calls = 0

    def disco_all_Conn(self):
        self.calls += 1


class _Stop(Exception):
    pass


class TestExitDisconnect(unittest.TestCase):
    def run_destroy(self, has_step: bool) -> int:
        conns = _Conns()
        gui = guiMain.PoPT_GUI_Main.__new__(guiMain.PoPT_GUI_Main)
        gui._quit = False
        gui._popt_handler = mock.Mock(connection_manager=conns)
        gui._GuiTasker = mock.Mock()
        gui._block_ports_for_closing = mock.Mock()
        gui._splash_exit_start = mock.Mock()
        gui.add_thread_gc = mock.Mock()
        gui.monFrame = mock.Mock()
        gui._getTabStr = lambda key: key
        gui.toplevel_manager = mock.Mock(destroy_win=mock.Mock(side_effect=_Stop))   # stop after the part tested
        with mock.patch.object(guiMain, '_has_shutdown_disconnect', return_value=has_step):
            with self.assertRaises(_Stop):
                gui._destroy_win()
        gui._block_ports_for_closing.assert_called_once_with()
        return conns.calls

    def test_core_with_step_no_hard_disconnect(self):
        self.assertEqual(self.run_destroy(True), 0)

    def test_older_core_keeps_hard_disconnect(self):
        self.assertEqual(self.run_destroy(False), 2)

    def test_detection_follows_the_core_module(self):
        expected = importlib.util.find_spec('core.shutdown_disconnect') is not None
        self.assertEqual(guiMain._has_shutdown_disconnect(), expected)
        with mock.patch('importlib.util.find_spec', return_value=object()):
            self.assertTrue(guiMain._has_shutdown_disconnect())
        with mock.patch('importlib.util.find_spec', side_effect=ValueError):
            self.assertFalse(guiMain._has_shutdown_disconnect())


if __name__ == '__main__':
    unittest.main()
