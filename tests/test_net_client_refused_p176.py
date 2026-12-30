"""
P176 (KOORDINATION>WEB-66 point 2): a query the remote process does not know and the login's list leaves out (a
local_only one with the switch 'remote system' off, or an unknown name) - the ways then/async said 'unknown query'
(refused in the client, never sent) while the way query said the core's reason ("needs the switch 'remote system'
at the core's computer"). Now query_async asks the core once per login, as the sync way does, and keeps its reason:
later asks get it at once, not sent (PRIO 137: no refusal on the line each tick).
"""
import time
import unittest

from core.ui_port.net import client as nc
from core.ui_port.net.client import NetClient
from test_gui_listener_loopback_r66 import LOCAL

SWITCH = "needs the switch 'remote system' at the core's computer"


def stub(status=403, msg=SWITCH):
    c = NetClient(LOCAL, 10093, tls=False)
    c.query_names = frozenset({'zz.listed'})
    sent = []

    def request(gen, way, body, sent_matters=False, **_kw):     # PRIO 200: small=, part= of _ctl_request
        sent.append(body['name'])
        if body['name'] == 'zz.listed':
            return 200, {'ok': True, 'value': 1}
        return status, {'error': 'QueryRefused', 'msg': msg}
    c._ctl_request = request
    return c, sent


def ask(test, c, name):
    got = []
    ticket = c.query_async(name, {}, lambda ok, error, value: got.append((ok, error, value)))
    test.assertGreater(ticket, 0)
    end = time.monotonic() + 5
    while not got and time.monotonic() < end:
        c.poll()
        time.sleep(0.005)
    test.assertEqual(len(got), 1)
    return got[0]


class TestRefused(unittest.TestCase):
    def test_the_cores_reason_once_then_kept(self):
        c, sent = stub()
        self.addCleanup(c.close)
        first = ask(self, c, 'zz.local_only')
        self.assertFalse(first[0])
        self.assertIn(SWITCH, first[1])                                # the core's reason, as the sync way says
        second = ask(self, c, 'zz.local_only')
        self.assertEqual(second, first)
        self.assertEqual(sent, ['zz.local_only'])                       # asked once per login, then kept

    def test_unknown_name_the_cores_text(self):
        c, sent = stub(msg="unknown query 'zz.none'")
        self.addCleanup(c.close)
        self.assertIn('unknown query', ask(self, c, 'zz.none')[1])
        ask(self, c, 'zz.none')
        self.assertEqual(sent, ['zz.none'])

    def test_busy_or_broken_is_not_kept(self):
        for status in (429, 500, 503):
            with self.subTest(status=status):
                c, sent = stub(status=status, msg='busy')
                self.addCleanup(c.close)
                ask(self, c, 'zz.x')
                ask(self, c, 'zz.x')
                self.assertEqual(sent, ['zz.x', 'zz.x'])               # only a refusal (403/404) is the answer

    def test_step_up_never_kept(self):
        """ SECURITY>WEB-96 SOLL 1: ends by the admin's password - asked again each time """
        c, sent = stub(msg='step-up needed')
        self.addCleanup(c.close)
        real = c._ctl_request
        c._ctl_request = lambda gen, way, body, sent_matters=False, **_kw: (
            real(gen, way, body)[0], {'error': 'StepUpRequired', 'msg': 'the password once more'})
        ask(self, c, 'zz.reveal_me')
        ask(self, c, 'zz.reveal_me')
        self.assertEqual(sent, ['zz.reveal_me', 'zz.reveal_me'])

    def test_switch_refusal_forgotten_after_a_while(self):
        """ SOLL 2: the switch 'remote system' may go on while logged in - its refusal kept REFUSED_FOR_S only;
        'unknown query' and core-only for the login """
        c, sent = stub()
        self.addCleanup(c.close)
        ask(self, c, 'zz.local_only')
        ask(self, c, 'zz.local_only')
        self.assertEqual(sent, ['zz.local_only'])
        text, until = c._refused['zz.local_only']
        self.assertIsNotNone(until)
        c._refused['zz.local_only'] = (text, time.monotonic() - 1)     # its time is over
        ask(self, c, 'zz.local_only')
        self.assertEqual(sent, ['zz.local_only', 'zz.local_only'])
        for msg in ("unknown query 'zz.u'", "zz.c: only at the core's computer"):
            c2, _ = stub(msg=msg)
            self.addCleanup(c2.close)
            ask(self, c2, 'zz.u')
            self.assertIsNone(c2._refused['zz.u'][1], msg)

    def test_listed_names_always_sent(self):
        c, sent = stub()
        self.addCleanup(c.close)
        self.assertEqual(ask(self, c, 'zz.listed'), (True, '', 1))
        ask(self, c, 'zz.listed')
        self.assertEqual(sent, ['zz.listed', 'zz.listed'])

    def test_bounded(self):
        c, sent = stub()
        self.addCleanup(c.close)
        c._refused = {f'zz.n{i}': ('x', None) for i in range(nc.REFUSED_KEEP)}
        self.assertEqual(c.query_async('zz.more', {}, lambda *a: None), 0)   # full: refused here as before
        self.assertEqual(c.query_async('', {}, lambda *a: None), 0)
        self.assertEqual(sent, [])


if __name__ == '__main__':
    unittest.main()
