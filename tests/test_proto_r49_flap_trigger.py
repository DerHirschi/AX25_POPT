import cli  # noqa: F401
"""R49 Testwache NETROM-110: trigger, window edge, cap, halving, switch, config, second way later."""
import unittest

from core.routing.config import getNew_flap_damp_cfg, normalize_routing_cfg
from core.routing.constants import INP, LOCAL_M
from core.routing.routing_db import Peer, RoutingDB
from tests.log_assert import assert_no_logs
from tests.test_routing_flap_damp_r49 import _damp, _flap, _peer

A, B, DEST = 'MD1FTA', 'MD2FTB', 'MD9FTD'


class TestTrigger(unittest.TestCase):
    def test_window_edge_inclusive(self):
        damp, _ = _damp(window=30)
        p = _peer(A)
        _flap(damp, p, 0, gap=10)
        _flap(damp, p, 900, gap=10)
        _flap(damp, p, 1800, gap=10)          # first flap at 10, third at 1810: exactly 30 min
        self.assertEqual(damp.factor(p), 4)
        damp2, _ = _damp(window=30)
        _flap(damp2, p, 0, gap=10)
        _flap(damp2, p, 900, gap=10)
        _flap(damp2, p, 1801, gap=10)         # 1 s too late
        self.assertEqual(damp2.factor(p), 1)

    def test_cap_16_halving_and_end(self):
        damp, _ = _damp()
        p = _peer(A)
        t = 0
        for _ in range(3):
            t = _flap(damp, p, t + 10)
        self.assertEqual(damp.factor(p), 4)
        for _ in range(4):
            t = _flap(damp, p, t + 10)
        self.assertEqual(damp.factor(p), 16)
        damp.tick(now=t + 599)
        self.assertEqual(damp.factor(p), 16)
        damp.tick(now=t + 600)
        self.assertEqual(damp.factor(p), 8)
        damp.tick(now=t + 1200)
        damp.tick(now=t + 1800)
        self.assertEqual(damp.factor(p), 2)
        damp.tick(now=t + 2400)
        self.assertEqual(damp.factor(p), 1)
        self.assertEqual(damp.damped, {})

    def test_off_then_on_starts_clean(self):
        damp, _ = _damp()
        p = _peer(A)
        t = 0
        for _ in range(3):
            t = _flap(damp, p, t + 10)
        damp.configure(dict(on=False))
        self.assertEqual(damp.factor(p), 1)
        self.assertEqual(damp.snapshot(p)['flap_factor'], 1)
        damp.configure(dict(on=True))
        _flap(damp, p, t + 10)
        self.assertEqual(damp.factor(p), 1)   # old flaps forgotten

    def test_old_config_without_key(self):
        with assert_no_logs(self, 'PoPT'):
            cfg = normalize_routing_cfg(dict(enabled=True))
        self.assertEqual(cfg['flap_damp'], getNew_flap_damp_cfg())

    def test_lplus_exempt(self):
        damp, _ = _damp()
        p = _peer(A, typ=LOCAL_M)
        t = 0
        for _ in range(4):
            t = _flap(damp, p, t + 10)
        self.assertEqual(damp.factor(p), 1)


class TestSecondWayLater(unittest.TestCase):
    def test_alternative_comes_and_goes(self):
        db = RoutingDB()
        damp, _ = _damp()
        db.flap_damp = damp
        a, b = Peer(dict(call=A, port_id=1, typ=INP)), Peer(dict(call=B, port_id=1, typ=INP))
        a.quality, b.quality = 100, 150
        db.set_peers([a, b])
        db.update_route(a, DEST, 50)
        t = 0
        for _ in range(3):
            t = _flap(damp, a, t + 10)
        self.assertEqual(db.find_best(DEST), (150, a))
        db.update_route(b, DEST, 50)
        self.assertEqual(db.find_best(DEST), (200, b))
        db.update_route(b, DEST, 0)
        self.assertEqual(db.find_best(DEST), (150, a))
        db.update_route(b, DEST, 50)
        damp.configure(dict(on=False))
        self.assertEqual(db.find_best(DEST), (150, a))


if __name__ == '__main__':
    unittest.main()
