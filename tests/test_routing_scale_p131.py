import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 131 (user via KOORDINATION): the routing table of the live node at x1, x10 and x20 - local window, remote admin,
net.graph, the network tab with Tk (tests/routing_scale_case.py says what is checked). x50: test_routing_scale_x50_p131.
"""
import unittest

from routing_scale_case import ScaleGraph, ScaleLocal, ScaleRemote, ScaleTk
from test_gui_net_client_r71 import Base


class LocalX1(ScaleLocal, unittest.TestCase):
    FACTOR = 1


class LocalX10(ScaleLocal, unittest.TestCase):
    FACTOR = 10


class LocalX20(ScaleLocal, unittest.TestCase):
    FACTOR = 20


class RemoteX1(ScaleRemote, Base):
    FACTOR = 1


class RemoteX10(ScaleRemote, Base):
    FACTOR = 10


class RemoteX20(ScaleRemote, Base):
    FACTOR = 20


class GraphTk(ScaleGraph, ScaleTk, unittest.TestCase):
    FACTOR = 1


class GraphTkX10(ScaleGraph, ScaleTk, unittest.TestCase):
    FACTOR = 10


class GraphTkX20(ScaleGraph, ScaleTk, unittest.TestCase):
    FACTOR = 20


if __name__ == '__main__':
    unittest.main()
