import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
The Home / End commands of the settings navigation run without an event too (P176 run 31.12.: TypeError
'PageStack.__init__.<locals>.<lambda>() missing 1 required positional argument: _e', once in the PRP page).
Counter-check: with 'lambda _e:' the call without arguments raises (an assertion of this test, not an import).
"""
import re
import tkinter as tk
import unittest
from unittest import mock

from gui.settings import settings_nav as sn
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestKeysWithoutEvent(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.stack = sn.PageStack(self.root, 0, on_build=lambda *_a: None)

    def test_home_and_end_without_an_event(self):
        for key, at in (('<Home>', 0), ('<End>', -1)):
            script = self.stack._nav.bind(key)
            name = re.search(r'\[(\S+<lambda>)', script).group(1)
            with mock.patch.object(sn.PageStack, '_select_end') as select:
                self.stack._nav.tk.call(name)           # no %-arguments: as a stale command name is called
            select.assert_called_once_with(at)


if __name__ == '__main__':
    unittest.main()
