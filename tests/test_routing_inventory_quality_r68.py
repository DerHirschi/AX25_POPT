"""PRIO 101 F1: the NET/ROM feed of the network inventory gives nr_route the NET/ROM quality 0..255.
find_best() answers with the transport time in 10 ms (up to HORIZON 60000); the inventory check keeps quality only
in 0..255 (catalog QUALITY_KINDS), so before almost every nr_route was stored without quality.
Counter check: on the old inventory_feed.py test_quality_survives_the_check and test_quality_is_netrom_quality fail."""
import unittest

from core.net_inventory import validate
from core.routing import inventory_feed as F
from core.routing.constants import HORIZON, rtt2qual, qual2rtt
from test_routing_inventory_feed import make_engine


def nr_routes(eng, now=1000.0):
    with eng.db.lock:
        _sights, links = F.collect(eng, now=now)
    return [x for x in links if x['kind'] == 'nr_route']


class TestInventoryQuality(unittest.TestCase):

    def test_quality_is_netrom_quality(self):
        eng, _nbr = make_engine()
        with eng.db.lock:
            best_q, _p = eng.db.find_best('MD4FAR', F.DG | 2 | 4)
        self.assertGreater(best_q, 255)                 # transport time, outside the quality range
        (link,) = nr_routes(eng)
        self.assertEqual(link['quality'], rtt2qual(best_q))
        self.assertTrue(3 <= link['quality'] <= 254)

    def test_quality_survives_the_check(self):
        eng, _nbr = make_engine()
        res = validate.CheckResult()
        out = validate.check_link(nr_routes(eng)[0], 'NR', 1000.0, None, res)
        self.assertIsNotNone(out)
        self.assertIn('quality', out)
        self.assertFalse(res.rejected)

    def test_better_route_higher_quality(self):
        """ the order of transport times is kept: faster route -> higher quality """
        qs = [rtt2qual(t) for t in (10, 500, 2000, 20000, HORIZON - 1)]
        self.assertEqual(qs, sorted(qs, reverse=True))
        self.assertTrue(all(3 <= q <= 254 for q in qs))
        self.assertLessEqual(abs(qual2rtt(rtt2qual(2000)) - 2000), 2 * 256)    # back to about the same time


if __name__ == '__main__':
    unittest.main()
