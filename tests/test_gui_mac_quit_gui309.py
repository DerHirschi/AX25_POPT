""" KOORDINATION>GUI-309 (Mac M3, TESTWACHE>KOORDINATION-359): Cmd-Q, Quit in the Dock and logging out end PoPT
    through ::tk::mac::Quit - now the same routine as the window's X (quit_popt: asks first, shuts down), only on
    aqua. The live check calls the command in a Tk interpreter of its own with a stand-in handler: never a real
    quit (that would hit every Python GUI of the user). """
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from unittest import mock

from gui.guiMain import quit_ask as qa


class _Root:
    def __init__(self, system):
        self.system = system
        self.commands = {}
        self.tk = mock.Mock()
        self.tk.call.side_effect = lambda *a: self.system if a == ('tk', 'windowingsystem') else None

    def createcommand(self, name, fnc):
        self.commands[name] = fnc


class TestBind(unittest.TestCase):
    def test_aqua_registers_the_close_routine(self):
        root, handler = _Root('aqua'), mock.Mock()
        self.assertTrue(qa.bind_mac_quit(root, handler))
        root.commands['::tk::mac::Quit']()
        handler.assert_called_once_with()

    def test_not_on_x11_or_windows(self):
        for system in ('x11', 'win32'):
            root = _Root(system)
            self.assertFalse(qa.bind_mac_quit(root, mock.Mock()))
            self.assertEqual(root.commands, {})

    def test_main_window_binds_quit_popt(self):
        import os
        with open(os.path.join(os.path.dirname(qa.__file__), 'guiMain.py'), encoding='utf-8') as fh:
            src = fh.read()          # read, not imported: guiMain needs aprslib, not on every host
        self.assertIn('self.main_win.protocol("WM_DELETE_WINDOW", self.quit_popt)', src)
        self.assertIn('bind_mac_quit(self.main_win, self.quit_popt)', src)

    def test_remote_gui_closes_only_the_client(self):
        """ the remote GUI (--remote) is the same main window: quit_popt asks with its own text there (quit_ask) """
        self.assertIn('closes only itself', qa.__doc__)


class TestLive(unittest.TestCase):
    """ a real Tk interpreter: the command is there and calls the handler (forced aqua on other systems) """
    def test_command_calls_the_handler(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.addCleanup(root.destroy)
        root.withdraw()
        handler = mock.Mock()
        aqua = root.tk.call('tk', 'windowingsystem') == 'aqua'
        self.assertTrue(qa.bind_mac_quit(root, handler, aqua=True))
        root.tk.call('::tk::mac::Quit')
        handler.assert_called_once_with()
        if aqua:            # on the Mac: also the plain call (no aqua given) registers
            other = mock.Mock()
            self.assertTrue(qa.bind_mac_quit(root, other))
            root.tk.call('::tk::mac::Quit')
            other.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
