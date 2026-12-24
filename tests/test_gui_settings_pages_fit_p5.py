import cli  # noqa: F401  (import order: avoids circular imports)
"""Part 5 of 5 of test_gui_settings_pages_fit (KOORDINATION>GUI-2-61),
see fit_parts."""
import unittest

import test_gui_settings_pages_fit as base


class TestPagesFit(base.TestPagesFit):
    PART = (4, base.PARTS)


if __name__ == '__main__':
    unittest.main()
