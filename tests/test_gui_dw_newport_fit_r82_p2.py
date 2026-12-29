import cli  # noqa: F401  (import order: avoids circular imports)
"""Part 2 of 2 of test_gui_dw_newport_fit_r82 (KOORDINATION>DIREWOLF-65), see fit_parts."""
import unittest

import test_gui_dw_newport_fit_r82 as base


class TestNewPortFits(base.TestNewPortFits):
    PART = (1, base.PARTS)


if __name__ == '__main__':
    unittest.main()
