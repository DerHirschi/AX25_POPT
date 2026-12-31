"""
TESTWACHE-206, the T2 trap on the mock line (full duplex, T2 0): tests/test_tw_order_t2trap.py with form 'mock'.
"""
import unittest

from tests.test_tw_order_t2trap import TestT2Trap


class TestT2TrapMock(TestT2Trap):
    """ the same on the mock line (full duplex, T2 0) """
    form = 'mock'


del TestT2Trap          # only the mock class runs from this module


if __name__ == '__main__':
    unittest.main()
