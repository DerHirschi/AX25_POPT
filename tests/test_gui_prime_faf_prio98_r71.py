import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 R71 (BBS>KOORDINATION-405): no synchronous wait in the Tk thread.
1) QueryCache.prime(name, default, **args): the entry with the default, renewed over ask_async at once - the first
   get() returns the default without waiting, the answer replaces it; without an async way the old first get().
2) ui_access FIRE_AND_FORGET (idempotent: alarm.reset, chan.bell_ack): the same command (name and args) still on its
   way is dropped without any client call; call_async refused at once: dropped, never client.call."""
import unittest
from unittest import mock

from gui.guiMain import ui_access
from gui.guiMain.ui_query_cache import QueryCache
from test_gui_call_async_r68 import BASE, Base
from test_s34b_query_cache import Backend, Clock


class TestPrime(unittest.TestCase):
    def setUp(self):
        self.clock, self.be = Clock(), Backend({'bbs.partner_states': {'MD2ABC': 'up'}})
        self.cache = QueryCache(self.be.ask, self.be.ask_async, clock=self.clock)

    def test_first_get_never_waits(self):
        self.assertTrue(self.cache.prime('bbs.partner_states', {}))
        self.assertEqual([n for n, _a, _d in self.be.sent], ['bbs.partner_states'])
        self.assertEqual(self.cache.get('bbs.partner_states', {}), {})        # the default, at once
        self.assertEqual((self.be.sync, len(self.be.sent)), ([], 1))          # not asked again, not waited
        self.be.deliver()
        self.assertEqual(self.cache.get('bbs.partner_states', {}), {'MD2ABC': 'up'})
        self.assertEqual(self.be.sync, [])

    def test_args_and_twice(self):
        self.assertTrue(self.cache.prime('userdb.bbs_pw_set', False, call='MD2ABC'))
        self.assertFalse(self.cache.prime('userdb.bbs_pw_set', False, call='MD2ABC'))   # there already
        self.assertEqual(self.be.sent[0][:2], ('userdb.bbs_pw_set', {'call': 'MD2ABC'}))
        self.assertTrue(self.cache.has('userdb.bbs_pw_set', call='MD2ABC'))
        self.assertFalse(self.cache.has('userdb.bbs_pw_set', call='MD2XYZ'))

    def test_without_async_old_first_get(self):
        be = Backend({'n': 'v1'}, async_ok=False)
        cache = QueryCache(be.ask, be.ask_async, clock=self.clock)
        self.assertFalse(cache.prime('n', 'dflt'))
        self.assertFalse(cache.has('n'))
        self.assertEqual(cache.get('n', 'dflt'), 'v1')
        self.assertEqual(be.sync, [('n', {})])
        cache = QueryCache(be.ask, None, clock=self.clock)
        self.assertFalse(cache.prime('n', 'dflt'))
        self.assertEqual(cache.get('n', 'dflt'), 'v1')

    def test_failed_answer_keeps_default_and_close_cancels(self):
        cancelled = []
        cache = QueryCache(self.be.ask, self.be.ask_async, cancelled.append, clock=self.clock)
        cache.prime('bbs.partner_states', {})
        with self.assertLogs('PoPT', level='WARNING'):
            self.be.deliver(ok=False, error='QueryRefused')
        self.assertEqual(cache.get('bbs.partner_states', {}), {})
        cache.prime('stats.providers', [])
        cache.close()
        self.assertEqual(cancelled, [2])


class TestFireAndForget(Base):
    def test_same_one_on_its_way_dropped(self):
        first = ui_access.core_call(self.gui, 'alarm.reset', name='dx')
        self.assertGreaterEqual(first, BASE)
        self.assertEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), 0)     # still on its way
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'alarm.reset', name='mh'), BASE)  # other args
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'chan.bell_ack', ch_id=1), BASE)
        self.assertEqual([(n, a) for n, a, _d, _o in self.client.async_calls],
                         [('alarm.reset', {'name': 'dx'}), ('alarm.reset', {'name': 'mh'}),
                          ('chan.bell_ack', {'ch_id': 1})])
        self.assertEqual(self.client.called, [])                                         # never the waiting way
        self.client.book.answer(first - BASE, True, '', None)
        self.col.drain()
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), BASE)  # ended: again

    def test_failed_end_frees_too(self):
        first = ui_access.core_call(self.gui, 'alarm.reset', name='dx')
        self.client.book.answer(first - BASE, False, 'JobFailed', None)
        self.col.drain()
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), BASE)

    def test_lost_done_sent_again_after_max(self):
        with mock.patch('gui.guiMain.ui_access.time.monotonic', return_value=500.0):
            ui_access.core_call(self.gui, 'alarm.reset', name='dx')
        with mock.patch('gui.guiMain.ui_access.time.monotonic', return_value=500.0 + ui_access.FAF_PENDING_MAX_S):
            self.assertGreaterEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), BASE)

    def test_only_idempotent_listed(self):
        self.assertEqual(ui_access.FIRE_AND_FORGET, frozenset(('alarm.reset', 'chan.bell_ack',
                                                                 'text.sysop_active',       # PRIO 184 b2: idle reset
                                                                 'ft.ask_available')))      # A15: the ask bar lease


class TestRefusedDropped(Base):
    refuse = True

    def setUp(self):
        super().setUp()
        # R79 (KOORDINATION>GUI-256, flake ws): the 'dropped' line goes over log_throttled, keyed by the name - a
        # neighbour test of the same process that dropped alarm.reset within the interval swallowed it here
        from cfg import log_helpers
        self.process_throttle = log_helpers._THROTTLE
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_refused_at_once_never_waits(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), 0)
        self.assertIn('dropped', '\n'.join(logs.output))
        self.assertEqual(self.client.called, [])

    def test_counter_check_throttled_line_of_a_neighbour_does_not_matter(self):
        key = ('ui_faf_dropped', 'alarm.reset')
        self.process_throttle.allow(key)                                     # as a neighbour test leaves it
        self.addCleanup(self.process_throttle.reset, key)
        self.test_refused_at_once_never_waits()                              # a fresh throttle per test: logged


if __name__ == '__main__':
    unittest.main()
