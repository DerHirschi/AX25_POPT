"""
B32 (lücken-audit group B, user 29.12.: before the release): the PRIO 176 window comparison with the remote GUI
logged in as operator - every window and settings page of the full runs reads the redacted and refused answers a operator
gets. Red only when a window breaks (no take, an exception in the remote GUI) or a mask place shows the plain value
(gui_compare/cases.ROLE_RATCHET); the differences are expected and only printed (GC176 lines).
Agents: POPT_FUNK_GC_ONLY=<part of the key> as in test_gui_compare_p176.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.cases import CompareCase, add_methods  # noqa: E402
from gui_compare.windows import FRAME, all_keys  # noqa: E402


@add_methods
class TestRoleOperator(CompareCase):
    KEYS = tuple(k for k in all_keys(os.path.dirname(HERE)) if k.startswith(('menu:', 'window:', 'pane:', 'bbs:',
                                                                             'sett:', 'settings:')) and k not in FRAME)
    LINE_S = 0.0
    ROLE = 'operator'


if __name__ == '__main__':
    unittest.main()
