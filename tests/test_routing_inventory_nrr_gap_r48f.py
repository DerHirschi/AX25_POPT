"""
H48F-CORE-8 (Testwache, hunt R48 final): NRR paths with '?' (node without NRR entry, NETROM-109) went to the
network inventory as nr_path links and were rejected there as call '?' on every refresh (a WARNING an hour).
Taken from the Testwache hunt file (its other part, H48F-CORE-7, belongs to DEV-UserDB). Calls are inventions.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core.net_inventory.validate import check_batch
from core.routing import inventory_feed
from tests import test_routing_sim as rsim

T0 = 1798000000.0


class TestFeedPathWithMissingHop(unittest.TestCase):

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [('MD2NNA', rsim.INP)])

    def test_nrr_path_with_question_mark_gives_no_rejected_link(self):
        self.eng.check.paths = {'MD9ZZZ': ['MD1NOD', 'MD2NNA', '?', 'MD9ZZZ', 'MD2NNA', 'MD1NOD']}
        _sights, links = inventory_feed.collect(self.eng, T0)
        res = check_batch(dict(time=T0, src='NR', sights=[], links=links), T0)
        self.assertEqual(res.rejected['call'], 0, res.bad_calls)
        self.assertFalse([x for x in links if '?' in (x['a'], x['b'])])

    def test_counter_check_full_path_all_links_taken(self):
        self.eng.check.paths = {'MD9ZZZ': ['MD1NOD', 'MD2NNA', 'MD9ZZZ', 'MD2NNA', 'MD1NOD']}
        _sights, links = inventory_feed.collect(self.eng, T0)
        res = check_batch(dict(time=T0, src='NR', sights=[], links=links), T0)
        self.assertEqual((res.rejected['call'], len(res.links)), (0, 4))


if __name__ == '__main__':
    unittest.main()
