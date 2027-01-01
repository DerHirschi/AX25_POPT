"""
A12 (KOORDINATION>CORE-271, the user's decision N172): the remote GUI shows the monitor as the local GUI would.
From the net the query 'monitor' is admin only (operator and viewer refused before it runs), one audit line
'monitor_read' per login (a count, no content), AXIP addresses '***' unless the admin is on TLS or loopback
(secret_gate.standing). The event mon_new likewise admin. Locally as before, no audit. Addresses RFC 5737.
"""
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import roles
from core.ui_port import net_chan as N
from core.ui_port import streams as S
from core.ui_port.clients import registry
from tests.log_assert import assert_no_logs

FRAME = bytes.fromhex('9a88629a8a90e09a886482868aa161')


class Monitor(unittest.TestCase):
    def setUp(self):
        from tests.test_ui_port_s2_facade import fake_core
        from core.ui_port.client import LocalClient, NetSession
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        p = mock.patch.object(N, '_peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        self.audits = []
        sec = SimpleNamespace(audit=lambda *a, **kw: self.audits.append((a, kw)))
        p = mock.patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)
        self.local = LocalClient(self.core)
        self.admin = NetSession(self.core, 'admin', 'MD3ADM')
        self.op = NetSession(self.core, 'operator', 'MD2OPS')
        self.viewer = NetSession(self.core, 'viewer', 'MD4VIE')
        self.local.query('monitor')                         # switches the stream on
        st = S.streams(self.core)
        st.feed_monitor({'port': 1, 'tx': False, 'ax25_raw': FRAME, 'axip_add': ('192.0.2.9', 10093)})
        st.feed_monitor({'port': 2, 'tx': True, 'ax25_raw': FRAME})

    def axip(self, client):
        return [e['axip'] for e in client.query('monitor', since=0)['entries']]

    def test_local_as_before_no_audit(self):
        self.assertEqual(self.axip(self.local), [['192.0.2.9', 10093], None])
        self.assertEqual(self.audits, [])

    def test_operator_and_viewer_refused(self):
        from core.ui_port.queries import QueryRefused
        for who in (self.op, self.viewer):
            with self.subTest(role=who), assert_no_logs(self, 'PoPT', 'WARNING'):
                with self.assertRaisesRegex(QueryRefused, 'needs role'):
                    who.query('monitor', since=0)
        self.assertEqual(self.audits, [])
        self.assertEqual(roles.KIND_ROLE['mon_new'], 'admin')     # the event as the query

    def test_admin_masked_and_one_audit_per_login(self):
        got = self.admin.query('monitor', since=0)
        self.assertEqual([e['port'] for e in got['entries']], [1, 2])
        self.assertEqual([e['raw'] for e in got['entries']], [FRAME.hex()] * 2)    # the frames as local
        self.assertNotIn('192.0.2.9', json.dumps(got))
        self.admin.query('monitor', since=0)
        self.assertEqual(len(self.audits), 1)
        (service, action), kw = self.audits[0]
        self.assertEqual((service, action, kw['by'], kw['n']), ('gui', 'monitor_read', 'MD3ADM', 2))
        self.assertNotIn(FRAME.hex(), json.dumps(kw))
        from core.ui_port.client import NetSession
        NetSession(self.core, 'admin', 'MD3ADM').query('monitor', since=0)        # a new login: its own line
        self.assertEqual(len(self.audits), 2)

    def test_nothing_read_no_audit(self):
        self.admin.query('monitor', since=S.streams(self.core).mon.seq)     # nothing new
        self.assertEqual(self.audits, [])

    def test_safe_admin_sees_what_local_sees(self):
        registry(self.core).get(self.admin.client_id).plain = True     # TLS or loopback
        self.assertEqual(self.admin.query('monitor', since=0), self.local.query('monitor', since=0))


if __name__ == '__main__':
    unittest.main()
