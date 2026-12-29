import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28: a hint label cleared with show_state(label, 'off', '') showed a lone '○' (port window above 'Show expert
values', mesh chat). state_text gives no symbol without a sentence."""
import os
import unittest

from gui.settings.port_settings.common import STATE_SYMBOL, state_text
from tests.display_ok import display_ok


class TestStateText(unittest.TestCase):
    def test_symbol_and_sentence(self):
        self.assertEqual(state_text('wait', 'DAMA master on'), f"{STATE_SYMBOL['wait']} DAMA master on")

    def test_no_sentence_no_symbol(self):
        for state in ('off', 'wait', 'up'):
            for text in ('', '   ', None):
                self.assertEqual(state_text(state, text), '', (state, text))

    @unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
    def test_label_cleared(self):
        import tkinter as tk
        from tkinter import ttk
        from gui.settings.port_settings.common import show_state
        root = tk.Tk()
        try:
            label = ttk.Label(root)
            show_state(label, 'wait', 'x')
            self.assertTrue(label.cget('text').endswith('x'))
            show_state(label, 'off', '')
            self.assertEqual(label.cget('text'), '')
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
