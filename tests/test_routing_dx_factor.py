"""DX mode E5 (PRIO 53, DEV-Core core/dx_mode): full NODES report rarer, only to N+ neighbours."""
import unittest

from core.routing import engine as E
from core.routing.constants import DEFAULT_PARAMS, INP, TNN, THENET
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


def make(typ=TNN):
    eng = RoutingEngine(popt_handler=None)
    eng.enabled, eng.node_call, eng.params = True, 'MD1NOD', dict(DEFAULT_PARAMS)
    peer = Peer(dict(call='MD2NBR', port_id=2, typ=typ))
    peer.typ = typ                          # detected type (the config only sets soll_typ)
    eng.db.set_peers([peer])
    return eng, peer


class TestDxFactor(unittest.TestCase):
    def test_default_is_one(self):
        eng, peer = make()
        self.assertEqual(eng.dx_factor(peer), 1)

    def test_only_tnn_and_limited(self):
        eng, peer = make()
        eng.set_dx_factor_query(lambda port_id: {2: 9}.get(port_id, 1))
        self.assertEqual(eng.dx_factor(peer), E.DX_FACTOR_MAX)
        eng.set_dx_factor_query(lambda port_id: 2)
        self.assertEqual(eng.dx_factor(peer), 2)
        for typ in (THENET, INP):
            other, op = make(typ)
            other.set_dx_factor_query(lambda port_id: 4)
            self.assertEqual(other.dx_factor(op), 1)

    def test_broken_query_is_normal(self):
        eng, peer = make()

        def broken(_port):
            raise KeyError('x')
        eng.set_dx_factor_query(broken)
        self.assertEqual(eng.dx_factor(peer), 1)
        eng.set_dx_factor_query(lambda _p: 0)
        self.assertEqual(eng.dx_factor(peer), 1)

    def test_full_report_stretched_changes_not(self):
        eng, peer = make()
        peer.link_state = 'up'
        peer.quality = peer.my_quality = peer.his_quality = 200
        sent = []
        eng.l3.inform_peer = lambda p, kind: sent.append(kind)
        eng.l3.congested = lambda p, n: False
        eng.set_dx_factor_query(lambda _p: 2)
        rounds = eng.params['infocast'] * 2
        with eng.db.lock:
            for _ in range(rounds):
                eng.l3.brosrv10(peer)
        from ax25.ax25_netrom.netrom_l3 import ALL, CHANGES
        self.assertEqual(sent.count(ALL), 1)                 # normally 2 in this time
        self.assertEqual(sent.count(CHANGES), rounds)


if __name__ == '__main__':
    unittest.main()
