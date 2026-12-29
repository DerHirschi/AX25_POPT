"""
PRIO 176 full run (KOORDINATION>TESTWACHE-127/132, before each candidate): every window (menu and open_window) of the GUI register, local and
in the real remote GUI, without line delay; one test method per window (suite_split.sh spreads them by their times).
Agents: POPT_FUNK_GC_ONLY=<part of the key> for the windows of a change. See test_gui_compare_p176.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.cases import CompareCase, add_methods  # noqa: E402
from gui_compare.windows import FRAME, all_keys  # noqa: E402


@add_methods
class TestFullWin(CompareCase):
    KEYS = tuple(k for k in all_keys(os.path.dirname(HERE)) if k.startswith(('menu:', 'window:', 'pane:', 'bbs:'))
                 and k not in FRAME)     # P180: the panes (PANES) too; GUI-281: the dialogs (DIALOGS)
    LINE_S = 0.0


if __name__ == '__main__':
    unittest.main()
