import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 143 at the load factors x1, x10, x20 (netmap_scale_case); x50 in test_netmap_scale_x50_p143."""
import unittest

from netmap_scale_case import ScaleNetmap


class NetmapX1(ScaleNetmap, unittest.TestCase):
    FACTOR = 1


class NetmapX10(ScaleNetmap, unittest.TestCase):
    FACTOR = 10


class NetmapX20(ScaleNetmap, unittest.TestCase):
    FACTOR = 20


if __name__ == '__main__':
    unittest.main()
