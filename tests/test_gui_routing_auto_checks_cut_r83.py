import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R83 fit (KOORDINATION, pi2 and vps): Routing > Konfiguration > Autorouting with 4 ports was 10-27 px too wide at
1280x720 with +10 % fonts (DE: the lock check boxes 'Neue Auto-Links mit Export-Sperre (gegen alle anderen
Links)' made the filter column wider than its hints). A check box of the filter is cut with … to CHECK_ROOM_AUTO px
(as wide as the hints below it); cut, its tooltip starts with the whole text, then the parameter reference.
The page width itself: test_gui_routing_auto_ports_fit.
"""
import tkinter as tk
import unittest
from tkinter import ttk

from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestCappedCheck(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_long_text_cut_whole_text_in_the_tooltip(self):
        import tkinter.font as tkfont
        from unittest import mock
        from gui.routing import tab_config as tc
        long = 'Neue Auto-Links mit Export-Sperre ' * 4 + '(gegen alle anderen Links)'
        made = []
        with mock.patch.object(tc, 'Tooltip', lambda w, text: made.append((w, text))):
            box = ttk.Checkbutton(self.root)
            tc.capped_text(box, long, 'auto.lock_export')
        shown = str(box.cget('text'))
        self.assertTrue(shown.endswith('…'), shown)
        self.assertLessEqual(tkfont.nametofont('TkDefaultFont').measure(shown), tc.CHECK_ROOM_AUTO)
        self.assertEqual(box.full_text, long)
        self.assertEqual(len(made), 1)
        text = made[0][1]()
        self.assertTrue(text.startswith(long), text)

    def test_short_text_whole_with_the_parameter_tip(self):
        from unittest import mock
        from gui.routing import tab_config as tc
        with mock.patch.object(tc, 'param_tip') as tip, mock.patch.object(tc, 'Tooltip') as own:
            box = ttk.Checkbutton(self.root)
            tc.capped_text(box, 'kurz', 'auto.lock_export')
        self.assertEqual(str(box.cget('text')), 'kurz')
        tip.assert_called_once_with('auto.lock_export', box)
        own.assert_not_called()


if __name__ == '__main__':
    unittest.main()
