import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 131 (user via KOORDINATION): the routing table of the live node at x50 - 7500 nodes, 74 000 routes, 1100 links
(tests/routing_scale_case.py says what is checked). A module of its own: its table alone takes long to publish.
"""
import unittest

from routing_scale_case import ScaleGraph, ScaleLocal, ScaleRemote, ScaleTk
from test_gui_net_client_r71 import Base


class LocalX50(ScaleLocal, unittest.TestCase):
    FACTOR = 50


class RemoteX50(ScaleRemote, Base):
    FACTOR = 50


class GraphTkX50(ScaleGraph, ScaleTk, unittest.TestCase):
    FACTOR = 50


if __name__ == '__main__':
    unittest.main()
