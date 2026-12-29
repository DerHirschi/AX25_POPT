"""
P172 S5 (BBS settings over the remote GUI, full settings comparison): the core keeps at most RESULTS_WAITING_MAX
unread results per subscription; a window asking three slow queries at once over query_async (BBS settings:
bbs.partner_states, bbs.passive_stats ...) got 'result not delivered: 2 earlier results not read yet' for the third
and showed '-' (remote) where the local window shows the counters. The async gate now asks such a reading query
again (doubling pause, at most TRIES_MAX sends), as the beat of the slow queries does. Over the net the text has the
class in front ('JobFailed: result not delivered ...'): both count. Counter-checks: a writing query is never sent
again; another failure ends at once.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.guiMain import async_gate, slow_takt
from test_ui_async_no_sync_fallback import _Client

LOST_LOCAL = 'result not delivered: 2 earlier results not read yet'
LOST_NET = 'JobFailed: ' + LOST_LOCAL


class _Lossy(_Client):
    def lose(self, text=LOST_NET):
        ticket = next(iter(self.open))
        self.open.pop(ticket)(False, text, None)


class TestLostResult(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.g = async_gate.AsyncGate(clock=lambda: self.now[0], known=lambda name: True)
        self.c, self.got = _Lossy(), []

    def ask(self, name):
        self.g.ask(self.c, None, 'w', name, {}, lambda ok, e, v: self.got.append((ok, e, v)))
        self.g.pump()

    def test_lost_result_asked_again(self):
        self.ask('bbs.passive_stats')
        for text in (LOST_NET, LOST_LOCAL):
            self.c.lose(text)
            self.g.pump()
            self.assertEqual(self.got, [])                  # no done(False): it waits for its pause
            self.now[0] += 5
            self.g.pump()
        self.assertEqual(self.c.sent, ['bbs.passive_stats'] * 3)
        self.c.answer(value={'rx_x': 2})
        self.g.pump()
        self.assertEqual(self.got, [(True, '', {'rx_x': 2})])  # before: (False, 'JobFailed: result not ...')

    def test_given_up_after_the_tries(self):
        self.ask('bbs.passive_stats')
        for _ in range(async_gate.TRIES_MAX + 2):
            if self.c.open:
                self.c.lose()
            self.now[0] += 5
            self.g.pump()
        self.assertEqual(len(self.c.sent), async_gate.TRIES_MAX)
        self.assertEqual([ok for ok, _e, _v in self.got], [False])      # exactly once, with the reason
        self.assertIn('result not delivered', self.got[0][1])

    def test_counter_check_a_writing_query_not_again(self):
        self.ask('bbs.msg_save')
        self.c.lose()
        self.g.pump()
        self.assertEqual(self.c.sent, ['bbs.msg_save'])
        self.assertEqual([ok for ok, _e, _v in self.got], [False])

    def test_counter_check_other_failure_at_once(self):
        self.ask('bbs.passive_stats')
        self.c.lose('JobFailed: BBS off')
        self.g.pump()
        self.assertEqual(self.c.sent, ['bbs.passive_stats'])
        self.assertEqual(self.got[0][:2], (False, 'JobFailed: BBS off'))


class TestLostText(unittest.TestCase):
    def test_both_forms(self):
        self.assertTrue(slow_takt.lost(LOST_LOCAL))
        self.assertTrue(slow_takt.lost(LOST_NET))
        self.assertFalse(slow_takt.lost('JobFailed: BBS off'))
        self.assertFalse(slow_takt.lost(None))


if __name__ == '__main__':
    unittest.main()
