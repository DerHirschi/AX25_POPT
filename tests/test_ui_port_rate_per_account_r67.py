"""
KOORDINATION>CORE-115 point 3 (SECURITY>CORE-49 KANN 1, CORE-52): over the net the rate (RATE_PER_S, burst
RATE_BURST) is shared by all logins of one account, like the open counts - a second login or a new login after a
logout gets no fresh burst; an idle account is forgotten only when its rate is full again. Local clients keep their
own rate. The net queue (NET_JOBS_MAX) holds two accounts at their limit and still has room for a third.
Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)

import unittest

from core.ui_port import clients
from core.ui_port.clients import (ClientRegistry, MAX_OPEN_ASYNC, MAX_OPEN_QUERIES_BY_ORIGIN, RATE_BURST,
                                  RATE_PER_S)
from core.ui_port.jobs import NET_JOBS_MAX


def spend(rec, now, n=None) -> int:
    """ snapshot reads (rate only) at the same moment until refused; returns how many went """
    got = 0
    while (n is None or got < n) and rec.take_rate(now) == '':
        got += 1
    return got


class TestRatePerAccount(unittest.TestCase):
    def setUp(self):
        self.reg = ClientRegistry()

    def test_second_login_shares_the_burst(self):
        a = self.reg.register('net', 'operator', 'MD1ABC')
        b = self.reg.register('net', 'operator', 'md1abc')
        t = 1000.0
        a._slots.stamp = b._slots.stamp = t
        self.assertEqual(spend(a, t, 30), 30)
        self.assertEqual(spend(b, t), int(RATE_BURST) - 30)
        self.assertEqual(b.take_rate(t), 'too many queries')

    def test_new_login_after_logout_no_fresh_burst(self):
        a = self.reg.register('net', 'operator', 'MD1ABC')
        t = a._slots.stamp
        spend(a, t)
        self.reg.drop(a.id)
        b = self.reg.register('net', 'operator', 'MD1ABC')
        self.assertEqual(b.take_rate(t), 'too many queries')
        self.assertEqual(b.take_rate(t + 1.0 / RATE_PER_S + 0.001), '')        # refills at the net rate

    def test_other_account_and_local_have_their_own(self):
        a = self.reg.register('net', 'operator', 'MD1ABC')
        t = a._slots.stamp
        spend(a, t)
        other = self.reg.register('net', 'operator', 'MD2XYZ')
        self.assertEqual(other.take_rate(other._slots.stamp), '')
        local = self.reg.register('local', 'admin')
        self.assertEqual(local.take_rate(local._slots.stamp), '')

    def test_queries_and_async_take_from_the_same_rate(self):
        a = self.reg.register('net', 'operator', 'MD1ABC')
        b = self.reg.register('net', 'operator', 'MD1ABC')
        t = a._slots.stamp
        spend(a, t, int(RATE_BURST) - 1)
        self.assertEqual(b.take_query(t), '')
        self.assertEqual(a.take_async(t), 'too many queries')

    def test_idle_account_forgotten_only_with_full_rate(self):
        a = self.reg.register('net', 'operator', 'MD1ABC')
        spend(a, a._slots.stamp)
        self.reg.drop(a.id)
        self.reg._forget_idle()
        self.assertIn('MD1ABC', self.reg._accounts)
        self.reg._accounts['MD1ABC'].stamp -= RATE_BURST / RATE_PER_S + 1
        self.reg._forget_idle()
        self.assertNotIn('MD1ABC', self.reg._accounts)


class TestNetQueueBound(unittest.TestCase):
    def test_two_accounts_at_their_limit_leave_room(self):
        per_account = MAX_OPEN_QUERIES_BY_ORIGIN['net'] + MAX_OPEN_ASYNC['net']
        self.assertEqual(per_account, 10)
        self.assertGreater(NET_JOBS_MAX, 2 * per_account)
        self.assertEqual(clients.MAX_OPEN_ASYNC['net'], 8)      # the contract value (fern_gui 5.1a) stays


if __name__ == '__main__':
    unittest.main()
