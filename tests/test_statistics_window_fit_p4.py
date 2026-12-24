import cli  # noqa: F401  (import order: avoids circular imports)
"""Part 4 of 4 of test_statistics_window_fit (KOORDINATION>GUI-2-61),
see fit_parts."""
import unittest

import test_statistics_window_fit as base


class TestStatWindowFits(base.TestStatWindowFits):
    PART = (3, base.PARTS)


class TestOverviewFitsInThemes(base.TestOverviewFitsInThemes):
    PART = (3, base.PARTS)


if __name__ == '__main__':
    unittest.main()
