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

    def request(gen, way, body, sent_matters=False):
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

    def test_listed_names_always_sent(self):
        c, sent = stub()
        self.addCleanup(c.close)
        self.assertEqual(ask(self, c, 'zz.listed'), (True, '', 1))
        ask(self, c, 'zz.listed')
        self.assertEqual(sent, ['zz.listed', 'zz.listed'])

    def test_bounded(self):
        c, sent = stub()
        self.addCleanup(c.close)
        c._refused = {f'zz.n{i}': 'x' for i in range(nc.REFUSED_KEEP)}
        self.assertEqual(c.query_async('zz.more', {}, lambda *a: None), 0)   # full: refused here as before
        self.assertEqual(c.query_async('', {}, lambda *a: None), 0)
        self.assertEqual(sent, [])


if __name__ == '__main__':
    unittest.main()
