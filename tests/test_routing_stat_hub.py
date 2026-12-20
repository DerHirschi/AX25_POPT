"""Statistics hub knows the routing provider (DEFAULT_PROVIDERS, NETROM-57); without a running
routing engine (headless, routing off) it answers 'not available' instead of raising."""
import time
import unittest
from types import SimpleNamespace

from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
from core.statistics.types import Query


class TestRoutingProviderRegistered(unittest.TestCase):
    def test_in_default_providers(self):
        self.assertIn('core.routing.stat_provider:make', DEFAULT_PROVIDERS)

    def _hub(self, core):
        return StatisticsHub(core, factories=('core.routing.stat_provider:make',))

    def test_without_engine_not_available(self):
        for core in (SimpleNamespace(get_routing_engine=lambda: None),
                     SimpleNamespace()):                            # core without routing at all
            hub = self._hub(core)
            with self.subTest(core=core):
                entry = [p for p in hub.providers() if p['id'] == 'routing']
                self.assertEqual(len(entry), 1)
                self.assertFalse(entry[0]['available'])
                self.assertEqual(entry[0]['reason'], 'stat_no_routing')
                prov = hub.get_provider('routing')
                now = time.time()
                self.assertIsNone(prov.snapshot())
                self.assertEqual(prov.entities('link', now - 3600, now), [])
                self.assertEqual(prov.series(Query(['rtt_mean'], now - 7200, now, 'hour')).series, [])
                self.assertEqual(prov.table('links', now - 3600, now).rows, [])
                self.assertEqual(prov.events(now - 3600, now), [])
                self.assertEqual(prov.coverage(), {})
                self.assertEqual(hub._failed, {})                  # factory loaded, nothing raised

    def test_without_core_no_provider(self):
        hub = StatisticsHub(None, factories=('core.routing.stat_provider:make',))
        self.assertNotIn('routing', [p['id'] for p in hub.providers()])

    def test_history_off_has_its_own_reason(self):
        engine = SimpleNamespace(history=SimpleNamespace(enabled=False, path=''))
        hub = self._hub(SimpleNamespace(get_routing_engine=lambda: engine))
        entry = [p for p in hub.providers() if p['id'] == 'routing'][0]
        self.assertEqual((entry['available'], entry['reason']), (False, 'stat_no_routing_history'))


if __name__ == '__main__':
    unittest.main()
