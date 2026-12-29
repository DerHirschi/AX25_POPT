"""
WEB>GUI-2-21 (DEV-Web, PRIO 176 comparison PortStat): FacadeHub.on_ready invalidates stats.describe at every
stats_ready (now=False). QueryCache.invalidate dropped the answer on its way each time - when the event comes more
often than a slow answer takes (remote GUI, answer in parts), no answer ever landed: 'Loading ...' for ever.
Now an entry without a real answer yet keeps that answer through invalidate(): it is taken, and the entry is asked
once again. An entry with a real answer drops the old one as before (counter-checks).
"""
import unittest

from gui.guiMain.ui_query_cache import QueryCache
from test_s34b_query_cache import Backend, Clock


class SlowFirstAnswer(unittest.TestCase):
    def setUp(self):
        self.clock, self.be = Clock(), Backend({'stats.describe': {'views': [1]}})
        self.cache = QueryCache(self.be.ask, self.be.ask_async, clock=self.clock)

    def test_events_faster_than_the_first_answer(self):
        self.assertTrue(self.cache.prime('stats.describe', None, provider='ports'))
        for _ in range(10):                                  # stats_ready again and again while it is on its way
            self.cache.invalidate('stats.describe', now=False, provider='ports')
            self.assertIsNone(self.cache.get('stats.describe', None, provider='ports'))
            self.clock.t += 0.2
        self.assertEqual(len(self.be.sent), 1)              # the one on its way kept, no second ticket
        self.be.deliver(0)
        self.assertEqual(self.cache.answers, 1)             # before: dropped (generation changed)
        self.assertEqual(self.cache.get('stats.describe', None, provider='ports'), {'views': [1]})
        self.assertEqual(len(self.be.sent), 2)              # ... and asked once again (it was invalidated)
        self.be.deliver(1)
        self.cache.get('stats.describe', None, provider='ports')
        self.assertEqual(len(self.be.sent), 2)              # then kept
        self.assertEqual(self.be.sync, [])                  # never waited

    def test_failed_while_stale_no_hammering(self):
        self.cache.prime('stats.describe', None, provider='ports')
        self.cache.invalidate('stats.describe', now=False, provider='ports')
        self.be.deliver(0, ok=False, error='busy')
        for _ in range(5):
            self.cache.get('stats.describe', None, provider='ports')
        self.assertEqual(len(self.be.sent), 1)              # the ask-again wait, not a ticket per read

    def test_counter_check_a_real_answer_drops_the_old_one(self):
        self.cache.prime('stats.describe', None, provider='ports')
        self.be.deliver(0)
        self.cache.invalidate('stats.describe', now=False, provider='ports')
        self.cache.get('stats.describe', None, provider='ports')            # sends the renewal
        self.cache.invalidate('stats.describe', now=False, provider='ports')    # a newer change
        self.be.deliver(1, value={'views': ['old']})
        self.assertEqual(self.cache.get('stats.describe', None, provider='ports'), {'views': [1]})  # dropped


if __name__ == '__main__':
    unittest.main()
