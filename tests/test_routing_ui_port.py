"""S2 facade of the routing (GUI-294 Q10): routing.status, read only, local only."""
import unittest
from types import SimpleNamespace

from ui_port_area_check import AreaContract
from test_ui_port_s2_facade import fake_core

SNAP = dict(parts={'status', 'peers', 'circuits'}, status=dict(enabled=True, nodes=3, node_call='MD1XYZ'),
            peers=[dict(call='MD2ABC', port=1, quality=(150, 140), up=True)], circuits=[], other='not shown')


class FakeEngine:
    def __init__(self, snap):
        self.snap, self.wanted = snap, []

    def want_snapshot(self, *parts):
        self.wanted.append(parts)

    def latest_snapshot(self):
        return self.snap


class TestRoutingUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.routing.routing_ui_port'
    AREA = 'routing'

    def make_core(self):
        core = fake_core()
        core.get_routing_engine = lambda: FakeEngine(SNAP)
        return core


class TestRoutingStatus(unittest.TestCase):

    def _ask(self, engine):
        from core.routing import routing_ui_port
        return routing_ui_port._routing_status(SimpleNamespace(get_routing_engine=lambda: engine))

    def test_plain_copy_of_the_parts(self):
        engine = FakeEngine(SNAP)
        got = self._ask(engine)
        self.assertEqual(engine.wanted, [('status', 'peers', 'circuits', 'ip', 'traffic')])
        self.assertEqual(got['parts'], ['circuits', 'peers', 'status'])
        self.assertEqual(got['peers'][0]['quality'], [150, 140])
        self.assertNotIn('other', got)

    def test_none_without_engine_or_parts(self):
        self.assertIsNone(self._ask(None))
        self.assertIsNone(self._ask(FakeEngine(None)))
        self.assertIsNone(self._ask(FakeEngine(dict(parts={'status'}, status={}))))

    def test_registered_local_only(self):
        from core.ui_port import areas
        self.assertIn('core.routing.routing_ui_port', areas.AREA_MODULES)


if __name__ == '__main__':
    unittest.main()
