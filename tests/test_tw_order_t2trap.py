"""
TESTWACHE-206, the T2 trap (KOORDINATION, known from BPQ: an RR+P of ours during the peer's TXD reset its TXD and
the link hung): the line N>U is held back like a long TXD of the peer (relay dir_delay, 3 s; both ways 0.8 s), U has the smallest
timer values (form 'real': T2 10 ms, T1 min 500 ms) and so polls while N's answer is still 'keyed'. The user's way
(L2 to N, C ZZZ3 and back, B) must go on: no deadlock, no endless poll, stream / QSO local / QSO remote in order,
nothing lost or twice. The number of polls U sent is reported in the failure text and on stderr.
"""
import sys
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import IDENT, INVALID, P, Session


class TestT2Trap(unittest.TestCase):
    form = 'real'
    held = {'N>U': 3.0}         # longer than U's T1 at the start (T1 min 500 ms, SRTT of the loopback)

    @classmethod
    def setUpClass(cls):
        # baud 1 Mbd: the timers come from the loopback, not from 1200 Bd air time - T1 (min 500 ms) runs out
        # inside the held answer, so U must poll (else the case would not test the trap)
        cls.net = H.Net(form=cls.form, port_extra=dict(parm_baud=1000000))
        try:
            cls.net.start()
            cls.net.wait_routes()
        except Exception:
            cls.net.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def _polls(self, s):
        return [d for d in self.net.relay.describe('N>U', src=H.NODE, dst=s.own, since=s.t_connect - 0.5,
                                                   max_n=10000)
                if d[2] in ('RR', 'RNR', 'REJ') and d[5]]

    def _way(self, ch, held):
        self.net.relay.dir_delay = dict(held)
        try:
            s = Session(self, self.net, ch)
            s.connect([IDENT, 'CTX-N line two', P(H.NODE)], budget=60)
            s.send('XYZZY\r', [INVALID, P(H.NODE)], budget=60)
            s.send('C ZZZ3\r', ['Interlink setup', '*** Connected to ZZZ3:MD3ZZZ', 'CTX-Z hello', P(H.ZNODE)],
                   budget=60)
            s.send('Q\r', ['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)], budget=60)
            s.send('B\r', ['BYE-N 73'], budget=60)
            s.wait_end(90)
            polls = self._polls(s)
            by = {lab: sum(1 for d in polls if d[1] == lab) for lab in ('U>N', 'N>U')}
            s.note = f'(polls {by})'
            s.check(once=(INVALID, '*** Connected to ZZZ3:MD3ZZZ', '*** Reconnected to NOD2:MD2NOD',
                          'BYE-N 73'))
            seen = {}
            for d in self.net.relay.describe('N>U', src=H.NODE, dst=s.own, since=s.t_connect - 0.5, max_n=10000):
                key = f'{d[1]} {d[2]}{"+P" if d[5] else ""}'
                seen[key] = seen.get(key, 0) + 1
            print(f'T2 trap {self.form} {held}: polls (S frames with P/F) {by}; all frames {sorted(seen.items())}',
                  file=sys.stderr)
            self.assertLess(len(polls), 60, f'endless poll: {polls[:10]}')
            if max(held.values()) >= 2.0:
                self.assertGreater(sum(seen.get(k, 0) for k in seen if k.startswith('U>N') and '+P' in k
                                       and 'SABM' not in k and 'UA' not in k), 0,
                                   f'U never polled: the case does not test the trap {sorted(seen.items())}')
        finally:
            self.net.relay.dir_delay = {}

    def test_peer_keyed_long(self):
        """ only N's answers held 3 s (a long TXD of the peer): U's T1 runs out, it polls into it """
        self._way(1, self.held)

    def test_both_ways_slow(self):
        """ both ways held (TXD on both sides) """
        self._way(2, {'N>U': 0.8, 'U>N': 0.8})


if __name__ == '__main__':
    unittest.main()
