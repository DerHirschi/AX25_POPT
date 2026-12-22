"""
Hub contract for states NOW (C6 / audit sketch section 4): StatProvider.conditions() and the optional ack(keys, who)
at the owner (one acknowledgement state, SECURITY>STATISTIK-5/-6). All keys and calls are invented.
"""
import threading
import unittest

from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import Condition


class Owner(StatProvider):
    """ like the security provider: open notices as conditions, 'seen' acknowledges them here """
    id = 'sec_fake'
    title_key = 'x'
    acks = True

    def __init__(self):
        self.open = {'notice:1': ('warn', 200.0), 'notice:2': ('alarm', 300.0), 'notice:3': ('info', 100.0)}
        self.acked = []

    def conditions(self):
        return [Condition(key, 'sec_t_notice', {'id': key}, sev, 'MD1AAA', since,
                          ['security', 'notices', key]) for key, (sev, since) in self.open.items()]

    def ack(self, keys, who='GUI'):
        self.acked.append((list(keys), who))
        done = [k for k in keys if k in self.open]
        for key in done:
            del self.open[key]
        return len(done)


class Plain(StatProvider):
    id = 'ports_fake'
    title_key = 'x'

    def conditions(self):
        return [Condition('silent:3', 'stat_t_silent', {'port': 3}, 'alarm', '3', 250.0, ['ports', '3']),
                'not a condition']


class Broken(StatProvider):
    id = 'broken_fake'
    title_key = 'x'
    acks = True

    def conditions(self):
        raise RuntimeError('gone')

    def ack(self, keys, who='GUI'):
        raise RuntimeError('gone')


class Off(Plain):
    id = 'off_fake'

    def available(self):
        return False, 'stat_no_data'


class TestConditions(unittest.TestCase):
    def setUp(self):
        self.hub = StatisticsHub(factories=[])
        self.owner = Owner()
        for prov in (self.owner, Plain(), Broken(), Off()):
            self.hub.register(prov)

    def test_default_contract(self):
        base = StatProvider()
        self.assertEqual(base.conditions(), [])
        self.assertEqual(base.ack(['x']), 0)
        self.assertFalse(base.acks)

    def test_all_worst_first_then_oldest(self):
        with self.assertLogs('PoPT', 'WARNING'):
            conds = self.hub.conditions()
        self.assertEqual([(pid, c.key) for pid, c in conds],
                         [('ports_fake', 'silent:3'), ('sec_fake', 'notice:2'), ('sec_fake', 'notice:1'),
                          ('sec_fake', 'notice:3')])
        self.assertEqual(conds[1][1].open, ['security', 'notices', 'notice:2'])
        self.assertEqual(conds[1][1].to_dict()['since'], 300.0)            # JSON-ready

    def test_one_provider(self):
        self.assertEqual(len(self.hub.conditions('sec_fake')), 3)
        self.assertEqual(self.hub.conditions('off_fake'), [])

    def test_ack_only_at_owners(self):
        self.assertTrue(self.hub.can_ack('sec_fake'))
        self.assertFalse(self.hub.can_ack('ports_fake'))
        self.assertFalse(self.hub.can_ack('missing'))
        self.assertEqual(self.hub.ack('sec_fake', ['notice:1', 'notice:9', ''], who='Statistik'), 1)
        self.assertEqual(self.owner.acked, [(['notice:1', 'notice:9'], 'Statistik')])
        self.assertNotIn('notice:1', [c.key for _p, c in self.hub.conditions('sec_fake')])
        self.assertEqual(self.hub.ack('ports_fake', ['silent:3']), 0)
        self.assertEqual(self.hub.ack('sec_fake', []), 0)
        self.assertEqual(len(self.owner.acked), 1)                      # nothing to acknowledge: not called
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.hub.ack('broken_fake', ['k']), 0)

    def test_cached_job(self):
        done = threading.Event()
        got = []
        self.hub.cached('conditions', 'sec_fake', callback=lambda res: (got.append(res), done.set()))
        self.assertTrue(done.wait(5.0))
        self.hub.stop()
        self.assertEqual(len(got[0]), 3)


if __name__ == '__main__':
    unittest.main()
