"""
SECURITY>WEB-82: the remote GUI keeps no secret answer - the client hands the station's 'secret' mark on.

  * the station marks every answer of a query: 'secret' True (reveal, or plain for an admin on a safe transport,
    P137) or False - never missing;
  * NetClient.query_marked -> (value, secret); query_async(marked=True): done gets (value, secret);
  * fail closed: an answer without the mark (an older core), a job answer, an unknown form: secret True.

Counter check: on 060947b21 the station sends no mark for an ordinary answer and the client has neither
query_marked nor marked (every test here fails). Calls MD<n>xxx, loopback only.
"""
import unittest
from unittest import mock

from core.ui_port.net import client as nc
from test_gui_net_client_r71 import ADMIN, Base, wait_for


class TestMark(Base):
    def test_sync_not_secret(self):
        c, _events, _ = self.logged_in()
        value, secret = c.query_marked('channels')
        self.assertIsInstance(value, (list, tuple, dict))
        self.assertIs(secret, False)

    def test_sync_admin_plain_is_secret(self):
        c, _events, _ = self.logged_in(call=ADMIN)      # loopback without clear_net: an admin gets it plain (P137)
        _value, secret = c.query_marked('channels')
        self.assertIs(secret, True)

    def test_sync_without_mark_fails_closed(self):
        c, _events, _ = self.logged_in()
        with mock.patch.object(nc.NetClient, '_ctl_request', lambda *_a, **_k: (200, {'ok': True, 'value': 5})):
            self.assertEqual(c.query_marked('channels'), (5, True))
        with mock.patch.object(nc.NetClient, '_ctl_request', lambda *_a, **_k: (200, {'ok': True, 'value': 5,
                                                                                       'secret': 'no'})):
            self.assertEqual(c.query_marked('channels'), (5, True))
        with mock.patch.object(nc.NetClient, '_ctl_request', lambda *_a, **_k: (200, {'ok': True, 'job_id': 7})):
            self.assertEqual(c.query_marked('channels'), (7, True))

    def test_async_marked(self):
        c, _events, _ = self.logged_in()
        got = []
        self.assertGreater(c.query_async('channels', {}, lambda *a: got.append(a), marked=True), 0)
        wait_for(self, c, lambda: got)
        ok, error, (value, secret) = got[0]
        self.assertEqual((ok, error, secret), (True, '', False))
        self.assertIsInstance(value, (list, tuple, dict))
        self.assertEqual(c._open_marks, {})

    def test_async_admin_marked_secret(self):
        c, _events, _ = self.logged_in(call=ADMIN)
        got = []
        c.query_async('channels', {}, lambda *a: got.append(a), marked=True)
        wait_for(self, c, lambda: got)
        self.assertIs(got[0][2][1], True)

    def test_async_without_mark_fails_closed(self):
        c, _events, _ = self.logged_in()
        got = []
        with mock.patch.object(nc.NetClient, '_ctl_request', lambda *_a, **_k: (200, {'ok': True, 'value': 5})):
            c.query_async('channels', {}, lambda *a: got.append(a), marked=True)
            wait_for(self, c, lambda: got)
        self.assertEqual(got[0], (True, '', (5, True)))

    def test_async_unmarked_unchanged(self):
        c, _events, _ = self.logged_in()
        got = []
        c.query_async('channels', {}, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertIsInstance(got[0][2], (list, tuple, dict))       # the value itself, as before
        self.assertEqual(c._open_marks, {})

    def test_async_failure_passes_through(self):
        c, _events, _ = self.logged_in()
        got = []
        with mock.patch.object(nc.NetClient, '_ctl_request',
                               lambda *_a, **_k: (403, {'error': 'QueryRefused', 'msg': 'no'})):
            c.query_async('channels', {}, lambda *a: got.append(a), marked=True)
            wait_for(self, c, lambda: got)
        self.assertEqual(got[0][0], False)
        self.assertIsNone(got[0][2])
        self.assertEqual(c._open_marks, {})


if __name__ == '__main__':
    unittest.main()
