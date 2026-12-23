"""KOORDINATION>USERDB-55: the network inventory dropped NET/ROM entries of CB nodes without a digit ('FRNOD') as
'call' every minute. The call rule is now the one of AX.25/NET/ROM in PoPT (1-6 of A-Z/0-9, SSID 0-15, no digit
required); a rejected call is named once on INFO, the same reason warns at most once an hour. Calls invented."""
import unittest
from unittest import mock

from cfg.log_helpers import Throttle
from core.net_inventory import inventory as inv_mod
from core.net_inventory.inventory import NetInventory
from core.net_inventory.memory_store import MemoryStore
from core.net_inventory.validate import check_batch, normalize_call
from fnc.ax25_fnc import validate_ax25Call
from log_assert import assert_no_logs

T0 = 1798000000.0


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def nr(call, ts=T0):
    return dict(call=call, src='NR', typ='NODE', ts=ts, port=1, how='node')


class CallRuleTest(unittest.TestCase):
    def test_cb_calls_without_digit_are_calls(self):
        for raw, want in (('FRNOD', 'FRNOD'), ('frnod-3', 'FRNOD-3'), ('DNX476', 'DNX476'),
                          ('CB0GM-14', 'CB0GM-14'), ('MD1ABC-0', 'MD1ABC'), ('123456', '123456')):
            self.assertEqual(normalize_call(raw), want, raw)

    def test_still_no_call(self):
        for raw in ('', 'TOOLONG7', 'MD1-16', 'MD1-X', 'MD 1', 'MD1ÄB', 'A-B-1', None, 7):
            self.assertEqual(normalize_call(raw), '', raw)

    def test_same_as_popt_ax25_rule(self):
        """ every valid AX.25 call of PoPT (2-6 chars) passes the inventory too """
        for call in ('FRNOD', 'DNX476', 'CB0GM-14', 'CQ', 'ID', 'MD1ABC-15', 'ABCDEF'):
            self.assertTrue(validate_ax25Call(call), call)
            self.assertTrue(normalize_call(call), call)

    def test_batch_keeps_cb_nodes_and_names_the_rest(self):
        res = check_batch(dict(time=T0, src='NR', sights=[nr('FRNOD'), nr('MD1-99')],
                               links=[dict(a='FRNOD', b='CB0GM-14', kind='nr_neighbour', ts=T0)]), T0)
        self.assertEqual([s['call'] for s in res.sights], ['FRNOD'])
        self.assertEqual(len(res.links), 1)
        self.assertEqual(res.rejected['call'], 1)
        self.assertEqual(res.bad_calls, ["'MD1-99'"])


class RejectLogTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.inv = NetInventory(MemoryStore(), cfg=dict(enabled=True), clock=self.clock, sleep=mock.Mock())
        self.inv._reject_throttle = Throttle(inv_mod.REJECT_WARN_EVERY_S, clock=self.clock)

    def batch(self, *calls):
        return dict(time=self.clock.t, src='NR', sights=[nr(c, self.clock.t) for c in calls], links=[])

    def test_cb_node_accepted_without_log(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.inv._accept(self.batch('FRNOD'), 'NR')
        self.assertEqual(self.inv.counts['accepted'], 1)

    def test_bad_call_named_once_warning_once_an_hour(self):
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.inv._accept(self.batch('MD1-99'), 'NR')
        self.assertEqual(sum('rejected (call)' in line for line in cm.output), 1)
        self.assertEqual(sum("call 'MD1-99' rejected" in line for line in cm.output), 1)
        self.clock.t += 60                                  # next minute, same value: nothing new in the log
        with assert_no_logs(self, 'PoPT', 'INFO'):
            self.inv._accept(self.batch('MD1-99'), 'NR')
        self.clock.t += inv_mod.REJECT_WARN_EVERY_S          # an hour later: one WARNING with the count
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.inv._accept(self.batch('MD1-99'), 'NR')
        self.assertIn('suppressed', cm.output[0])
        self.assertEqual(self.inv.counts['rejected:call'], 3)


if __name__ == '__main__':
    unittest.main()
