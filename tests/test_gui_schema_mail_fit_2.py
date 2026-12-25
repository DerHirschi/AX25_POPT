"""R63: part 2 of test_gui_schema_mail_fit (themes alt + classic)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_gui_schema_mail_fit import TestMailBoxFits


class TestMailBoxFitsPart2(TestMailBoxFits):
    PART = 1

    test_mail_box_drawn_without_cut = None


del TestMailBoxFits

if __name__ == '__main__':
    unittest.main()
