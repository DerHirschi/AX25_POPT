import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R67 (DEV-GUI find, KOORDINATION): the security window's Toplevel destroyed by another way than close() (a helper
that destroys raw Toplevels, the main window going) - the window unregisters as with close(). Before,
toplevel_manager kept a dead window and the next open ended in a TclError. Pattern of the routing window
(tests/test_gui_routing_destroyed.py, DEV-GUI d70e31db4). The window is built as in test_security_gui.TestWindow."""
import os
import unittest

from tests import test_security_gui as base
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDestroyedToplevel(unittest.TestCase):
    setUp = base.TestWindow.setUp
    wait = base.TestWindow.wait

    def tearDown(self):
        try:
            if not self.win._quit:
                self.win.close()
            self.root.destroy()
        except self.tk.TclError:
            pass
        base.shutil.rmtree(self.dir, ignore_errors=True)

    def test_raw_destroy_unregisters(self):
        win = self.win
        win._window.destroy()
        self.assertIsNone(self.groot.toplevel_manager.security_win)
        self.assertEqual(self.groot.gc, [win])
        self.assertTrue(win._quit)
        self.assertTrue(win.is_destroyed)
        self.assertFalse(win.tasker())                  # nothing left to do, no TclError

    def test_open_again_after_raw_destroy(self):
        """ the opener of ToplevelManager.open_security_win: a registered window is lifted, else a new one built """
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        self.win._window.destroy()
        self.groot.toplevel_manager._gui_root = self.groot
        ToplevelManager.open_security_win(self.groot.toplevel_manager, 'calls')   # before: lift() of the dead one
        new = self.groot.toplevel_manager.security_win
        self.assertIsNotNone(new)
        self.assertIsNot(new, self.win)
        self.win = new
        self.assertTrue(new._window.winfo_exists())

    def test_close_then_destroy_once(self):
        win = self.win
        win.close()
        win._window.destroy()                           # the window GC destroys it later: no second close
        self.assertEqual(self.groot.gc, [win])

    def test_child_destroyed_is_no_close(self):
        child = self.tk.Frame(self.win._window)
        child.destroy()
        self.assertIs(self.groot.toplevel_manager.security_win, self.win)
        self.assertFalse(self.win._quit)


if __name__ == '__main__':
    unittest.main()
