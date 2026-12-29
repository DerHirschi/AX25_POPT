import cli  # noqa: F401  (import order: avoids circular imports)
""" Audit 122 B1 (KOORDINATION>GUI-261, TESTWACHE-122): the side bar's connect history read mh.conn_hist blocking in
every tasker round (up to 100 pages; remote GUI: a network round trip each, 'slowest=side_frame 0.15 s' live). Now
ConnHistSource answers from a ConnHistMirror at once, the new entries come over query_async; the blocking read only
when the mirror cannot ask (no client). Measured with a query stub of 100 ms per answer. Tk-free. """
import time
import unittest

from gui.guiMH.mh_facade import ConnHistMirror, ConnHistSource
from gui.gui_classes.conn_hist_model import ConnHistFeed

STUB_S = 0.100


class Async:
    def __init__(self, ticket=True):
        self.sent, self.ticket = [], ticket

    def ask(self, name, args, done):
        self.sent.append((name, dict(args), done))
        return len(self.sent) if self.ticket else 0


def slow_ask(asked):
    def ask(name, **args):
        asked.append((name, args))
        time.sleep(STUB_S)
        return {'gen': 1, 'seq': 0, 'entries': [], 'more': False}
    return ask


class TestSideBarConnHist(unittest.TestCase):
    def test_rounds_never_wait_and_new_entries_show(self):
        blocking, a = [], Async()
        src = ConnHistSource(slow_ask(blocking), mirror=ConnHistMirror(a.ask, lambda t: None, keep=50))
        feed = ConnHistFeed(50)
        t = time.perf_counter()
        for _ in range(10):                                      # ten tasker rounds
            self.assertEqual(feed.poll(src)[1], [])
        self.assertLess(time.perf_counter() - t, STUB_S / 2, 'ten rounds without one wait')
        self.assertEqual(blocking, [], 'no blocking mh.conn_hist')
        self.assertEqual([(n, args) for n, args, _d in a.sent], [('mh.conn_hist', {'since': 0})], 'one ask on its way')
        a.sent[0][2](True, '', {'gen': 7, 'seq': 2, 'entries': [{'call': 'MD2ABC'}, {'call': 'MD3ABC'}],
                                'more': False})
        rebuild, entries = feed.poll(src)
        self.assertTrue(rebuild)
        self.assertEqual([e['call'] for e in entries], ['MD2ABC', 'MD3ABC'])
        self.assertEqual(a.sent[-1][1], {'since': 2}, 'asks on for what is new')
        a.sent[-1][2](True, '', {'gen': 7, 'seq': 3, 'entries': [{'call': 'MD4ABC'}], 'more': False})
        self.assertEqual(feed.poll(src), (False, [{'call': 'MD4ABC'}]))
        self.assertEqual(blocking, [])

    def test_refused_asked_again_never_blocking(self):
        blocking, a = [], Async()
        src = ConnHistSource(slow_ask(blocking), mirror=ConnHistMirror(a.ask, lambda t: None))
        feed = ConnHistFeed(50)
        feed.poll(src)
        a.sent[0][2](False, 'query timed out', None)
        feed.poll(src)
        self.assertEqual(len(a.sent), 2, 'asked again at the next round')
        self.assertEqual(blocking, [])

    def test_counter_check_without_a_client_reads_the_old_way(self):
        blocking = []
        src = ConnHistSource(slow_ask(blocking), mirror=ConnHistMirror(Async(ticket=False).ask, lambda t: None))
        ConnHistFeed(50).poll(src)
        self.assertEqual(blocking, [('mh.conn_hist', {'since': 0})], 'no client: the blocking read as before')

    def test_counter_check_old_source_waits_every_round(self):
        blocking = []
        src, feed = ConnHistSource(slow_ask(blocking)), ConnHistFeed(50)
        t = time.perf_counter()
        for _ in range(3):
            feed.poll(src)
        self.assertGreaterEqual(time.perf_counter() - t, 3 * STUB_S, 'without a mirror: one wait per round')

    def test_the_side_bar_builds_its_source_with_a_mirror(self):
        import inspect
        from gui.guiMain.frames import guiMain_TabbedSideFrame as side
        text = inspect.getsource(side)
        self.assertIn('mirror=hist_mirror(self._root_class', text)


if __name__ == '__main__':
    unittest.main()
