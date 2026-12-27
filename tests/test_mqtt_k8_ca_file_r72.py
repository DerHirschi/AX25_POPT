"""
SECURITY>KOORDINATION-540 K8 (R72 PRIO 107): an own CA file (mqtt_cfg.tls_ca) that is missing or that paho / ssl
cannot read is a TLS failure - result RES_TLS, so the link reports mqtt_tls_fail and takes the TLS wait - and not a
network error. No paho (a fake client), no socket.
"""
import os
import shutil
import tempfile
import unittest

from mqtt_client import mqtt_link as L
from mqtt_client import paho_adapter as A
from tests.test_mqtt_service_r72 import Clock, FakeAdapter, FakeMqtt, Fresh, cfg


class FakeClient:
    def __init__(self, tls_error=None):
        self.calls, self.tls_error = [], tls_error

    def username_pw_set(self, *a):
        self.calls.append('user')

    def tls_set(self, **kw):
        self.calls.append('tls_set')
        if self.tls_error is not None:
            raise self.tls_error

    def tls_insecure_set(self, value):
        self.calls.append(('insecure', value))

    def will_set(self, *a, **kw):
        self.calls.append('will')

    def connect(self, *a):
        self.calls.append('connect')
        raise ConnectionRefusedError()


def adapter(client):
    a = object.__new__(A.PahoAdapter)          # the methods only, no paho
    a._client, a._connack, a._up, a._peer = client, None, False, ''
    return a


class CaFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='mqtt_ca_')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def connect(self, client, tls=True, ca=''):
        return adapter(client).connect('broker.example', 8883, tls, ca, '', '', 'popt/md1abc/availability',
                                       clock=lambda: 0.0)

    def test_missing_ca_file_is_tls_before_anything_is_sent(self):
        client = FakeClient()
        self.assertEqual(self.connect(client, ca=os.path.join(self.tmp, 'nicht_da.pem')), (A.RES_TLS, A.CA_MISSING))
        self.assertNotIn('connect', client.calls)
        self.assertNotIn('tls_set', client.calls)

    def test_unreadable_ca_file_is_tls(self):
        path = os.path.join(self.tmp, 'ca.pem')
        with open(path, 'w') as f:
            f.write('kein Zertifikat')
        client = FakeClient(tls_error=PermissionError(13, 'denied'))
        self.assertEqual(self.connect(client, ca=path), (A.RES_TLS, 'PermissionError'))
        self.assertNotIn('connect', client.calls)

    def test_a_directory_is_no_ca_file(self):
        self.assertEqual(self.connect(FakeClient(), ca=self.tmp), (A.RES_TLS, A.CA_MISSING))

    def test_system_cas_and_plain_unchanged(self):
        client = FakeClient()
        self.assertEqual(self.connect(client), (A.RES_NET, 'ConnectionRefusedError'))
        self.assertIn(('insecure', False), client.calls)
        client = FakeClient()
        self.assertEqual(self.connect(client, tls=False, ca='/gibt/es/nicht'), (A.RES_NET, 'ConnectionRefusedError'))
        self.assertNotIn('tls_set', client.calls)


class CaAdapter(FakeAdapter):
    def connect(self, *a, **kw):
        self.log.append(('connect',))
        return A.RES_TLS, A.CA_MISSING


class CaMqtt(FakeMqtt):
    def __call__(self, client_id):
        adapter = CaAdapter(self.plan, self.log)
        self.adapters.append(adapter)
        return adapter


class LinkReports(Fresh):
    def test_missing_ca_reports_tls_fail_and_waits(self):
        events, clock = [], Clock()
        link = L.MqttLink(cfg(tls=True, port=8883, tls_ca='/x/ca.pem'), 'popt/md1abc', 'popt-md1abc', CaMqtt(),
                          clock, lambda: 0.5, on_event=lambda kind, ip, detail: events.append((kind, detail)))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            link.step()
        self.assertEqual(link.state, L.STATE_TLS_FAILED)
        self.assertEqual([k for k, _d in events], ['mqtt_tls_fail'])
        self.assertEqual(events[0][1]['err'], A.CA_MISSING)
        self.assertNotIn('/x/ca.pem', repr(events))
        self.assertGreaterEqual(link.next_try - clock.t, L.TLS_WAIT_MIN_S)


if __name__ == '__main__':
    unittest.main()
