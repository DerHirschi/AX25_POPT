"""
PRIO 58e FWDNEG side A: FwdNegLink on an outgoing connection (greeting, PoPT SID, lines, disconnect) against a
real NegB, and bbs_main.fwdneg_start (no digipeaters, secret, busy). Calls and passwords invented (MD<n>xxx).
"""
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs import bbs_fwdneg as fn
from bbs import bbs_fwdneg_link as fl
from bbs.bbs_main import BBS
from tests.test_bbs_fwdneg import A, B, PW, env_b, offer_a


class Conn:
    def __init__(self):
        self.sent = []
        self.disco = 0
        self.bbs_connection = None

    def send_data(self, data):
        self.sent.append(bytes(data))

    def conn_disco(self):
        self.disco += 1

    def take(self):
        text = b''.join(self.sent).decode('ASCII')
        self.sent.clear()
        return [x for x in text.split('\r') if x]


class Bbs:
    def __init__(self):
        self.drafts = []
        self.released = []

    def fwdneg_draft(self, draft):
        self.drafts.append(draft)

    def _fwdneg_a_release(self, call):
        self.released.append(call)


class TestLink(unittest.TestCase):

    def link(self, secret=('AUTH', PW)):
        self.conn, self.bbs = Conn(), Bbs()
        self.logged = []
        neg = fn.NegA(B, offer_a(), secret, now=time.time())
        return fl.FwdNegLink(self.bbs, self.conn, neg, log=self.logged.append)

    def run_with_b(self, link, env=None, greeting=b'MD2BBS PoPT\r[PoPTBOX-2.127.58-BFMH$]\rMD2BBS> '):
        b = fn.NegB(A, env or env_b(), now=time.time())
        link.connection_rx(greeting[:9])            # greeting in pieces
        link.connection_rx(greeting[9:])
        first = True
        to_b = self.conn.take()
        while to_b:
            out = []
            for line in to_b:
                out += b.start(line, time.time()) if first else b.feed(line, time.time())
                first = False
            for line in out:                        # one frame per line, like small packets
                link.connection_rx((line + '\r').encode())
            to_b = self.conn.take()
        return b

    def test_accept(self):
        link = self.link()
        b = self.run_with_b(link)
        self.assertEqual((link.neg.state, b.state), (fn.S_DONE, fn.S_DONE))
        self.assertEqual(len(self.bbs.drafts), 1)
        self.assertEqual(self.bbs.drafts[0]['side'], 'A')
        self.assertEqual(self.conn.disco, 1)
        self.assertEqual(self.bbs.released, [B])
        self.assertTrue(any('done' in x for x in self.logged))
        self.assertFalse(any(PW in x for x in self.logged))

    def test_foreign_box_nothing_sent(self):
        link = self.link()
        link.connection_rx(b'[FBB-7.0.10-AB1FHMRX$]\rMD2BBS> ')
        self.assertEqual(self.conn.take(), [])
        with mock.patch('bbs.bbs_fwdneg_link.time.time', return_value=time.time() + fl.GREETING_WAIT_S + 1):
            link.connection_cron()
        self.assertEqual(self.conn.take(), [])
        self.assertEqual(self.conn.disco, 1)
        self.assertEqual(self.bbs.drafts, [])

    def test_unknown_command_answer(self):
        link = self.link()
        link.connection_rx(b'[PoPTBOX-2.120.1-BFMH$]\r')
        self.assertEqual(self.conn.take(), ['FWDNEG 1'])
        link.connection_rx(b'*** Unknown command\r')
        self.assertEqual(self.conn.take(), [])
        self.assertEqual(self.conn.disco, 1)

    def test_refused(self):
        link = self.link()
        env = env_b()
        env['enabled'] = False
        self.run_with_b(link, env=env)
        self.assertEqual(link.neg.reason, fn.R_OFF)
        self.assertEqual((self.bbs.drafts, self.conn.disco), ([], 1))

    def test_lost_connection(self):
        link = self.link()
        link.connection_rx(b'[PoPTBOX-2.127.58-BFMH$]\r')
        link.end_conn()
        link.end_conn()
        self.assertEqual(self.bbs.released, [B])
        self.assertEqual(self.bbs.drafts, [])
        link.connection_rx(b'NEG HELLO 1 1234567890\r')     # after the end: ignored
        self.assertEqual(self.conn.take(), ['FWDNEG 1'])

    def test_step_timeout(self):
        link = self.link()
        link.connection_rx(b'[PoPTBOX-2.127.58-BFMH$]\r')
        self.conn.take()
        with mock.patch('bbs.bbs_fwdneg_link.time.time', return_value=time.time() + fn.STEP_S + 5):
            link.connection_cron()
        self.assertEqual(self.conn.take(), ['NEG NO timeout'])
        self.assertEqual(self.conn.disco, 1)


class TestStart(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def box(self, entries=None, conn=None):
        b = BBS.__new__(BBS)
        b._logTag = 't: '
        b._pms_cfg = {'user': A, 'regio': '#AB.DEU.EU'}
        b._own_bbs_address = 'MD1BBS.#AB.DEU.EU'
        b.get_userDB = lambda: SimpleNamespace(get_entry=lambda call, add_new=False: (entries or {}).get(call))
        cm = mock.Mock()
        cm.new_outgoing_connection.return_value = (conn, 'ok') if conn is not None else (False, 'Error: Invalid Port')
        b._port_handler = SimpleNamespace(connection_manager=cm)
        return b, cm

    def test_start_without_digis(self):
        conn = Conn()
        b, cm = self.box(entries={B: SimpleNamespace(TYP='BBS', bbs_pw=PW)}, conn=conn)
        self.assertEqual(b.fwdneg_start(B + '-1'), (True, 'connecting'))
        kw = cm.new_outgoing_connection.call_args[1]
        self.assertEqual((kw['dest_call'], kw['own_call'], kw['via_calls'], kw['exclusive']), (B, A, [], True))
        self.assertIsInstance(conn.bbs_connection, fl.FwdNegLink)
        self.assertEqual(b.fwdneg_start(B), (False, 'busy'))
        conn.bbs_connection.end_conn()
        self.assertEqual(b.fwdneg_start(B)[0], True)

    def test_no_secret(self):
        b, cm = self.box(conn=Conn())
        self.assertEqual(b.fwdneg_start(B), (False, 'no S&F password for this BBS'))
        self.assertEqual(b.fwdneg_start(B, 'CODE', ''), (False, 'no code'))
        self.assertEqual(b.fwdneg_start(A, 'CODE', 'X'), (False, 'no call'))
        cm.new_outgoing_connection.assert_not_called()

    def test_code_and_no_connection(self):
        b, cm = self.box(conn=None)
        ok, msg = b.fwdneg_start(B, 'CODE', 'ab12cd34')
        self.assertFalse(ok)
        self.assertIn('Invalid Port', msg)
        self.assertEqual(b._fwdneg_shared()['a_running'], set())      # freed again


if __name__ == '__main__':
    unittest.main()
