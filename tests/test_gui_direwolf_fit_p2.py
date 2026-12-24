import cli  # noqa: F401  (import order: avoids circular imports)
"""Part 2 of 3 of test_gui_direwolf_fit (KOORDINATION>GUI-2-61),
see fit_parts."""
import unittest

import test_gui_direwolf_fit as base


class TestDirewolfTabFitsInThemes(base.TestDirewolfTabFitsInThemes):
    PART = (1, base.PARTS)


if __name__ == '__main__':
    unittest.main()
