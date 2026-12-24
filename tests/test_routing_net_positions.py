"""Routing window, tab network: User-DB places over the facade query userdb.locations (NETROM-121 stage 2,
no get_userDB in the window). Calls MD<n>xxx."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.routing import tab_network as T

TAB = next(getattr(T, n) for n in dir(T) if isinstance(getattr(T, n), type) and hasattr(getattr(T, n), '_fetch_places'))


def fake_tab():
    tab = SimpleNamespace(_win=object(), _places={}, _net=SimpleNamespace(own='MD1XYZ'))
    for name in ('_fetch_places', '_place', '_location', '_locator'):
        setattr(tab, name, getattr(TAB, name).__get__(tab))
    return tab


class Places(unittest.TestCase):
    def test_base_call_fallback_cache_and_batches(self):
        answers = {'MD2ABC': [52.1, 11.2, 'JO52NU'], 'MD3XYZ': [0.0, 0.0, 'JO40AA']}
        calls = []

        def query(_win, name, calls_=None, **kw):
            self.assertEqual(name, 'userdb.locations')
            asked = kw['calls']
            calls.append(asked)
            return {c: answers[c] for c in asked if c in answers}

        tab = fake_tab()
        with mock.patch.object(T, 'core_query', side_effect=query), mock.patch.object(T, 'LOCATIONS_BATCH', 2):
            tab._fetch_places(['MD2ABC-7', 'MD3XYZ', 'MD4NIX'])
            self.assertEqual(sorted(sum(calls, [])), ['MD2ABC', 'MD2ABC-7', 'MD3XYZ', 'MD4NIX'])
            self.assertTrue(all(len(c) <= 2 for c in calls))
            self.assertEqual(tab._location('MD2ABC-7'), (52.1, 11.2))      # base call as fallback
            self.assertEqual(tab._locator('MD2ABC-7'), 'JO52NU')
            self.assertIsNone(tab._location('MD3XYZ'))                     # locator only: no map position
            self.assertEqual(tab._locator('MD3XYZ'), 'JO40AA')
            self.assertIsNone(tab._location('MD4NIX'))
            self.assertEqual(tab._locator('MD4NIX'), '')
            self.assertEqual(len(calls), 2)                                # all from the cache

    def test_failed_query_caches_nothing(self):
        tab = fake_tab()
        with mock.patch.object(T, 'core_query', return_value=None) as q, \
                mock.patch.object(T.POPT_CFG, 'get_CFG_aprs_ais', return_value={}):
            self.assertIsNone(tab._location('MD2ABC'))
            self.assertIsNone(tab._location('MD2ABC'))
        self.assertEqual(q.call_count, 2)
        self.assertEqual(tab._places, {})


if __name__ == '__main__':
    unittest.main()
