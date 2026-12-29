"""GUI-2-101: part 3 of test_gui_schema_mail_fit (themes awdark + awlight, where the host has the awthemes)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from fit_themes import missing_reason
from test_gui_schema_mail_fit import TestMailBoxFits


@unittest.skipIf(missing_reason(), missing_reason())
class TestMailBoxFitsPart3(TestMailBoxFits):
    PART = 2

    test_mail_box_drawn_without_cut = None


del TestMailBoxFits

if __name__ == '__main__':
    unittest.main()
