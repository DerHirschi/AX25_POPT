"""
B32 SOLL counter check (SECURITY>KOORDINATION-848): the test station opens converse.state (admin only) for every
role and the network on purpose (gui_compare/station.py GC_OPEN_QUERY); the viewer's converse settings then show
the admin-only fields in plain, and the admin-field check (gui_compare/cases.admin_fields) must turn red. Without
the opening the same window is green (test_gui_compare_role_viewer_p176).
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.cases import CompareCase  # noqa: E402

KEY = 'settings:converse_settings'


class TestOpenedFieldIsRed(CompareCase):
    KEYS = (KEY,)
    LINE_S = 0.0
    ROLE = 'viewer'
    OPEN_QUERY = 'converse.state'

    def test_opened_admin_field_is_red(self):
        with self.assertRaises(AssertionError) as cm:
            self.check(KEY)
        self.assertIn('admin_leak', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
