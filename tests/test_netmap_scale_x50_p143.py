import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 143 at the load factor x50 (7500 nodes, 75 000 routes): an own module, an own suite block."""
import unittest

from netmap_scale_case import ScaleNetmap


class NetmapX50(ScaleNetmap, unittest.TestCase):
    FACTOR = 50


if __name__ == '__main__':
    unittest.main()
