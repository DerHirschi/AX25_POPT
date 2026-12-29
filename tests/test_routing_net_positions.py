"""Routing window, tab network: User-DB places over the facade query userdb.locations (NETROM-121 stage 2,
no get_userDB in the window). Calls MD<n>xxx."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.routing import tab_network as T

TAB = next(getattr(T, n) for n in dir(T) if isinstance(getattr(T, n), type) and hasattr(getattr(T, n), '_fetch_places'))


def fake_tab():
    tab = SimpleNamespace(_win=object(), _places={}, _places_pending=set(), _net=SimpleNamespace(own='MD1XYZ'),
                          _snap={}, shown=[])
    for name in ('_fetch_places', '_places_done', '_place', '_location', '_locator'):
        setattr(tab, name, getattr(TAB, name).__get__(tab))
    tab.winfo_exists = lambda: True
    tab.update_snapshot = tab.shown.append
    return tab


class Facade:
    """ core_query_async of the window: answers kept until answer() (like the collector in a later round) """
    def __init__(self, answers=None, ok=True):
        self.answers, self.ok, self.asked, self.open = answers or {}, ok, [], []

    def __call__(self, _win, name, done, **kw):
        assert name == 'userdb.locations', name
        self.asked.append(list(kw['calls']))
        self.open.append((done, kw['calls']))
        return len(self.asked)

    def answer(self):
        while self.open:
            done, calls = self.open.pop(0)
            if self.ok:
                done(True, '', {c: self.answers[c] for c in calls if c in self.answers})
            else:
                done(False, 'refused: local only', None)


class Places(unittest.TestCase):
    def test_base_call_fallback_cache_and_batches(self):
        facade = Facade({'MD2ABC': [52.1, 11.2, 'JO52NU'], 'MD3XYZ': [0.0, 0.0, 'JO40AA']})
        tab = fake_tab()
        tab._snap = {'nodes': []}
        with mock.patch.object(T, 'core_query_async', facade), mock.patch.object(T, 'LOCATIONS_BATCH', 2):
            tab._fetch_places(['MD2ABC-7', 'MD3XYZ', 'MD4NIX'])
            self.assertEqual(sorted(sum(facade.asked, [])), ['MD2ABC', 'MD2ABC-7', 'MD3XYZ', 'MD4NIX'])
            self.assertTrue(all(len(c) <= 2 for c in facade.asked))
            self.assertIsNone(tab._location('MD2ABC-7'))                   # asked, no answer yet: never waits
            self.assertEqual(tab._places_pending, {'MD2ABC-7', 'MD3XYZ', 'MD4NIX'})
            facade.answer()
            self.assertEqual(tab.shown, [tab._snap])                       # shown again once all answers are in
            self.assertEqual(tab._location('MD2ABC-7'), (52.1, 11.2))      # base call as fallback (other batch)
            self.assertEqual(tab._locator('MD2ABC-7'), 'JO52NU')
            self.assertIsNone(tab._location('MD3XYZ'))                     # locator only: no map position
            self.assertEqual(tab._locator('MD3XYZ'), 'JO40AA')
            self.assertIsNone(tab._location('MD4NIX'))
            self.assertEqual(tab._locator('MD4NIX'), '')
            self.assertEqual(len(facade.asked), 2)                         # all from the cache
            self.assertEqual(tab._places_pending, set())

    def test_refused_query_is_not_asked_again_per_row(self):
        """ PRIO 167: a remote GUI (userdb.locations is local_only) asked once per row and draw - 17 s """
        facade = Facade(ok=False)
        tab = fake_tab()
        with mock.patch.object(T, 'core_query_async', facade), \
                mock.patch.object(T.POPT_CFG, 'get_CFG_aprs_ais', return_value={}):
            self.assertIsNone(tab._location('MD2ABC'))
            facade.answer()
            self.assertIsNone(tab._location('MD2ABC'))
            tab._fetch_places(['MD2ABC'])
        self.assertEqual(len(facade.asked), 1)                             # unknown for POSITION_TTL
        self.assertEqual(tab._places['MD2ABC'][0], None)

    def test_asked_again_after_ttl(self):
        facade = Facade({'MD2ABC': [1.0, 2.0, 'JO00AA']})
        tab = fake_tab()
        with mock.patch.object(T, 'core_query_async', facade):
            tab._fetch_places(['MD2ABC'])
            facade.answer()
            tab._places['MD2ABC'] = (tab._places['MD2ABC'][0], tab._places['MD2ABC'][1] - T.POSITION_TTL)
            tab._fetch_places(['MD2ABC'])
        self.assertEqual(len(facade.asked), 2)

    def test_no_client_no_answer(self):
        tab = fake_tab()
        with mock.patch.object(T, 'core_query_async', return_value=0) as q:
            tab._fetch_places(['MD2ABC', 'MD3XYZ'])
            tab._fetch_places(['MD2ABC', 'MD3XYZ'])
        self.assertEqual(q.call_count, 1)
        self.assertEqual(tab._places_pending, set())
        self.assertEqual(tab.shown, [])                                    # the caller draws, no second draw


if __name__ == '__main__':
    unittest.main()
