"""
KOORDINATION>NETROM-108 (R48): our own NRR came back over a loop (a node behind the forced first hop routes the
destination over us) and counted as 'ok' with neither the destination nor a turning '*' in the path.
Now: status 'not_reached' with the hop where it turned; never sent on again. Calls are free inventions.
"""
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from ax25.ax25_netrom.nrr import answer_status
from core.routing.route_check import HARD_FAIL
from tests import test_routing_sim as rsim

ME, N1, N2, DEST, OTHER = 'MD1NOD', 'MD2NNA', 'MD3NNB', 'MD9ZZZ', 'MD4XXX'
UID = 0x1234


def entry(call, lt, echo=False):
    return bytes(codec.encode_ax25call(call)), (lt | (codec.NRR_ECHO_FLAG if echo else 0)) & 0xFF


def payload(origin, dest, entries, ttl=13):
    return codec.encode_nrr(origin, dest, ttl, bytes([0, 1, UID >> 8, UID & 0xFF, 0]), entries)


class _Base(unittest.TestCase):

    def setUp(self):
        self.eng = rsim.make_engine(ME, 'NODEA', [(N1, rsim.INP), (N2, rsim.INP)])
        self.nrr = self.eng.nrr
        self.sent = []
        self.nrr._send = lambda *args, **kw: self.sent.append((args, kw)) or True
        self.nrr.pending[UID] = dict(dest=DEST, started=time.time(), requester='TEST', via=N1, forced=True)

    def rx(self, origin, dest, entries, ttl=13, peer=N2):
        self.nrr.rx(self.eng.db.find_peer(peer, 0), origin, dest, ttl, payload(origin, dest, entries, ttl))

    def result(self):
        results = self.nrr.get_results()
        self.assertEqual(len(results), 1)
        return results[0]


class TestOwnRequestLoopedBack(_Base):

    def test_own_request_back_on_its_way_out_is_not_reached(self):
        # EIGEN N1 N2 -> back to us, destination still DEST, nobody set '*'
        self.rx(ME, DEST, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        res = self.result()
        self.assertEqual(res['status'], 'not_reached')
        self.assertIn(f'{DEST} not reached, turned at {N2}', res['text'])
        self.assertEqual([h['call'] for h in res['hops'] if h.get('turn')], [N2])
        self.assertEqual(self.sent, [])                  # never sent on again
        self.assertNotIn(UID, self.nrr.pending)
        self.assertIn('not_reached', HARD_FAIL)          # the route check takes it as a broken way

    def test_old_request_looped_back_is_dropped_quietly(self):
        self.nrr.pending.clear()                         # timed out before
        self.rx(ME, DEST, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        self.assertEqual((self.nrr.get_results(), self.sent), ([], []))

    def test_answer_without_turning_node_is_not_ok(self):
        # came back to us as an answer (destination = us), but no node marked itself with '*'
        self.rx(DEST, ME, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        res = self.result()
        self.assertEqual(res['status'], 'not_reached')
        self.assertIn('not reached', res['text'])

    def test_counter_check_real_answer_is_ok(self):
        # EIGEN N3 Z* EIGEN: the destination turned it
        self.rx(DEST, ME, [entry(ME, 16), entry(N1, 15), entry(DEST, 14, echo=True), entry(N1, 13)], ttl=12,
                peer=N1)
        res = self.result()
        self.assertEqual(res['status'], 'ok')
        self.assertNotIn('not reached', res['text'])
        self.assertIn(f'{DEST}*', res['text'])

    def test_answer_status(self):
        self.assertEqual(answer_status([dict(call=N1), dict(call=ME)]), 'not_reached')
        self.assertEqual(answer_status([dict(call=N1), dict(call=DEST, echo=True, reason='')]), 'ok')


class TestForeignRequestWithUsInThePath(_Base):

    def test_returned_to_its_origin_not_circling(self):
        # a foreign NRR to DEST that passed us already comes back to us: sent back to its origin with '*'
        self.rx(OTHER, DEST, [entry(OTHER, 16), entry(ME, 15), entry(N1, 14)], peer=N1)
        self.assertEqual(len(self.sent), 1)
        args, _kw = self.sent[0]
        origin, dest, _ttl, _l4, entries = args[:5]
        self.assertEqual((origin, dest), (ME, OTHER))
        raw, lt = entries[-1]
        self.assertEqual(codec.nrr_entry_call(raw), ME)
        self.assertTrue(lt & codec.NRR_ECHO_FLAG)
        self.assertEqual(self.nrr.get_results(), [])     # not ours: no result


if __name__ == '__main__':
    unittest.main()
