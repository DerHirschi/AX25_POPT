"""
GCV-53 (TESTWACHE>KOORDINATION-480, KOORDINATION>CORE-285): text the user gives while the own L2 connect is set up
(state 2: SABM out, no UA yet). AX.25 2.2 (6.3.1, SDL 'awaiting connection'): I frames go only in the information
transfer state - the text waits and goes after the UA, in its order, as the first I frames. The QSO shows it as sent
only then, behind '*** Connected to'. No link (DM, timeout): nothing goes out and the QSO never shows it as sent.
Before: S2's accept emptied the send buffer, the text never went out - but its TX echo was in the QSO, even before
'*** Connected to'.
On the order harness of TESTWACHE-206 (tests/tw_order: U user, N node over AXIP through the test relay, form mock).
Counter-checks: text given right after the UA (state 5) as before; a connect without a link sends nothing.
"""
import time
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import Session, P, INVALID, IDENT

NOBODY = 'MD9NIX'           # no station of N: its SABM gets no link


class _Base(unittest.TestCase):
    form = 'mock'

    @classmethod
    def setUpClass(cls):
        cls.net = H.Net(form=cls.form)
        try:
            cls.net.start()
            cls.net.wait_routes()
        except Exception:
            cls.net.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def _tx_after_connected(self, s, texts):
        """ the local QSO: each TX text once, all of them behind the one '*** Connected to' line, in order """
        q = s.qso_local()
        con = [i for i, (d, t) in enumerate(q) if d == 'SYS' and t.strip('\r') == f'*** Connected to {s.dest}']
        self.assertEqual(len(con), 1, q)
        tx = [(i, t) for i, (d, t) in enumerate(q) if d == 'TX']
        joined = ''.join(t for _i, t in tx)
        self.assertEqual(joined, ''.join(texts), q)
        self.assertTrue(all(i > con[0] for i, _t in tx), q)

    def _sent_on_line(self, s) -> str:
        return b''.join(p for _t, p in self.net.relay.i_frames('U>N', src=s.own, dst=s.dest,
                                                               since=s.t_connect - 0.5)).decode('latin-1')


class SetupText_mock(_Base):

    def test_typed_before_ua_goes_after(self):
        s = Session(self, self.net, 3)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE), INVALID, P(H.NODE)], then='XYZZY\r')
        self.assertIn('state 2', s.note)                 # it really was typed before the UA
        self.assertEqual(self._sent_on_line(s), 'XYZZY\r')
        self._tx_after_connected(s, ['XYZZY\r'])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=(IDENT, INVALID))

    def test_two_lines_before_ua_keep_their_order(self):
        s = Session(self, self.net, 4)
        s.connect([IDENT, P(H.NODE), INVALID, P(H.NODE), INVALID, P(H.NODE)], then='XYZZY\rPLUGH\r')
        self.assertEqual(self._sent_on_line(s), 'XYZZY\rPLUGH\r')
        self._tx_after_connected(s, ['XYZZY\rPLUGH\r'])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()

    def test_typed_after_ua_as_before(self):
        """ counter-check: state 5, the text goes at once """
        s = Session(self, self.net, 5)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('XYZZY\r', [INVALID, P(H.NODE)])
        self.assertEqual(self._sent_on_line(s), 'XYZZY\r')
        self._tx_after_connected(s, ['XYZZY\r'])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()

    def test_no_link_nothing_sent_nothing_shown(self):
        """ counter-check: a connect that gets no link (the call is no station of N) - the text typed during the
            setup never goes out, and the QSO never shows it as sent """
        s = Session(self, self.net, 6, dest=NOBODY)
        s.connect([], then='XYZZY\r')

        def gone():
            return not any(c['uid'] == s.uid for c in self.net.u.cmd('conns').get('conns', []))
        if not H.wait_for(gone, 150.0, 0.5):
            self.net.u.cmd('disc', uid=s.uid)
            H.wait_for(gone, 30.0, 0.5)
        time.sleep(0.5)
        self.assertEqual(self._sent_on_line(s), '')
        self.assertNotIn('XYZZY', ''.join(t for d, t in s.qso_local() if d == 'TX'), s.qso_local())


if __name__ == '__main__':
    unittest.main()
