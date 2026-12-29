"""KOORDINATION>BBS-226 (Security 770, P176): bbs.mailsrv_state readable over the remote GUI - admin, read only,
the address values masked as in netrep (bind '***'); a local client gets the state as it is. The other mail
server names stay local only. Invented values only (RFC 5737, ports 10093+n)."""
import threading
import unittest
from types import SimpleNamespace

from test_ui_port_s2_facade import fake_core

from core.ui_port import QUERIES, LocalClient
from core.ui_port.client import NetSession
from core.ui_port.plain import thaw

import bbs.bbs_ui_port_mailsrv  # noqa: F401  (registers the names)

STATE = {'pop3': {'running': True, 'problem': '', 'on': True, 'bind': '192.0.2.10', 'port': 10094, 'clients': 1,
                  'logged_in': 1, 'tls': False, 'tls_reason': 'tls_no_cert', 'allow_plain': False,
                  'security': False, 'radio': {'state': 'off', 'reason': 'server_off', 'port': 0}},
         'nntp': {'running': False, 'problem': 'bind_failed', 'on': True, 'bind': 'mail.example.org', 'port': 10095,
                  'clients': 0, 'logged_in': 0, 'tls': False, 'tls_reason': '', 'allow_plain': False,
                  'security': False, 'radio': {'state': 'off', 'reason': 'server_off', 'port': 0}},
         'smtp': {'running': True, 'problem': '', 'on': True, 'bind': '0.0.0.0', 'port': 10096, 'clients': 0,
                  'logged_in': 0, 'tls': True, 'tls_reason': '', 'allow_plain': False, 'security': True,
                  'radio': {'state': 'off', 'reason': 'server_off', 'port': 0}}}


class TestMailsrvStateRemote(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # the query runs in the test thread
        mgr = SimpleNamespace(state=lambda: {k: dict(v, radio=dict(v['radio'])) for k, v in STATE.items()})
        self.core.get_bbs = lambda: SimpleNamespace(mail_servers=lambda: mgr)

    def test_released_for_the_network_admin_only(self):
        q = QUERIES['bbs.mailsrv_state']
        self.assertFalse(q.local_only)
        self.assertEqual(q.role, 'admin')
        for name in ('bbs.mailsrv_cfg', 'bbs.mailsrv_users'):
            self.assertTrue(QUERIES[name].local_only, name)

    def test_local_as_it_is(self):
        self.assertEqual(thaw(LocalClient(self.core).query('bbs.mailsrv_state')), STATE)

    def test_remote_addresses_masked_rest_kept(self):
        got = thaw(NetSession(self.core, 'admin').query('bbs.mailsrv_state'))
        self.assertEqual({name: got[name]['bind'] for name in STATE}, {'pop3': '***', 'nntp': '***', 'smtp': '***'})
        for name in STATE:
            self.assertEqual({k: v for k, v in got[name].items() if k != 'bind'},
                             {k: v for k, v in STATE[name].items() if k != 'bind'}, name)
        self.assertNotIn('192.0.2.10', str(got))
        self.assertNotIn('example.org', str(got))

    def test_below_admin_refused(self):
        for role in ('viewer', 'operator'):
            with self.assertRaises(Exception, msg=role):
                NetSession(self.core, role).query('bbs.mailsrv_state')

    def test_unknown_client_masked(self):
        from bbs.bbs_ui_port_mailsrv import _mailsrv_state
        self.assertEqual(_mailsrv_state(self.core, 'no-such-client')['pop3']['bind'], '***')
        self.assertEqual(_mailsrv_state(self.core)['pop3']['bind'], '***')       # no client given: masked too


if __name__ == '__main__':
    unittest.main()
