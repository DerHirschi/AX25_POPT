"""
TESTWACHE-206 order matrix, load form: ten users (MD1U00..MD1U09 on U) at the same time through the same way, C-texts
ten times as long, on the mock line (tests/tw_order/forms.py 'mock'). Each user's connection is checked at the three
places as in tests/tw_order/ways.py (stream, line, QSO local, QSO remote).
"""
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import IDENT, INVALID, P, Session

USERS = tuple(f'MD1U{i:02d}' for i in range(10))


class TestOrderLoad(unittest.TestCase):
    form = 'mock'

    @classmethod
    def setUpClass(cls):
        cls.net = H.Net(form=cls.form, users=USERS, ctext_mul=10)
        try:
            cls.net.start()
            cls.net.wait_routes()
        except Exception:
            cls.net.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def _all(self, sessions, fn):
        for s in sessions:
            fn(s)

    def test_l2_x10(self):
        ss = [Session(self, self.net, i + 1, own=u) for i, u in enumerate(USERS)]
        for s in ss:
            r = self.net.u.cmd('connect', dest=s.dest, own=s.own, axip=s.axip, ch=s.ch)
            self.assertIn('uid', r, r)
            s.uid, s.t_connect = r['uid'], __import__('time').time()
        self._all(ss, lambda s: s.expect([IDENT, 'CTX-N line two', P(H.NODE)], 90))
        for s in ss:
            self.net.u.cmd('send', uid=s.uid, text='XYZZY\r')
        self._all(ss, lambda s: s.expect([INVALID, P(H.NODE)], 60))
        for s in ss:
            self.net.u.cmd('send', uid=s.uid, text='B\r')
        self._all(ss, lambda s: s.expect(['BYE-N 73'], 60))
        self._all(ss, lambda s: s.wait_end(90))
        self._all(ss, lambda s: s.check(once=(IDENT, INVALID, 'BYE-N 73')))

    def test_l4_x10(self):
        ss = [Session(self, self.net, i + 1, own=u) for i, u in enumerate(USERS)]
        for s in ss:
            r = self.net.u.cmd('connect', dest=s.dest, own=s.own, axip=s.axip, ch=s.ch)
            self.assertIn('uid', r, r)
            s.uid, s.t_connect = r['uid'], __import__('time').time()
        self._all(ss, lambda s: s.expect([IDENT, 'CTX-N line two', P(H.NODE)], 90))
        for s in ss:
            self.net.u.cmd('send', uid=s.uid, text='C ZZZ3\r')
        self._all(ss, lambda s: s.expect(['Interlink setup', '*** Connected to ZZZ3:MD3ZZZ', IDENT, 'CTX-Z hello',
                                          P(H.ZNODE)], 90))
        for s in ss:
            self.net.u.cmd('send', uid=s.uid, text='Q\r')
        self._all(ss, lambda s: s.expect(['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)], 60))
        for s in ss:
            self.net.u.cmd('send', uid=s.uid, text='B\r')
        self._all(ss, lambda s: s.expect(['BYE-N 73'], 60))
        self._all(ss, lambda s: s.wait_end(90))
        self._all(ss, lambda s: s.check(once=('*** Connected to ZZZ3:MD3ZZZ', '*** Reconnected to NOD2:MD2NOD',
                                              'BYE-Z 73', 'BYE-N 73'),
                                        not_before=(('CTX-Z', '*** Connected to ZZZ3'),)))


if __name__ == '__main__':
    unittest.main()
