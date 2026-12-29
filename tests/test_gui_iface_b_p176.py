"""
PRIO 176 (A) interface hunt, second half of the catalog (see test_gui_iface_p176): its own core and remote GUI, so
suite_split.sh can run it on another slot at the same time.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_gui_iface_p176 import IfaceCase  # noqa: E402


class TestIfacePart2(IfaceCase, unittest.TestCase):
    PART = '2-2'


if __name__ == '__main__':
    unittest.main()
