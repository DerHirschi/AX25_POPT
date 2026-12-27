"""
R72 PRIO 107 bug hunt: mqtt_cfg.host allows an IPv6 address in brackets as in a URL ('[2001:db8::1]', RFC 3849
documentation prefix); the socket layer takes it only without them, so the connect failed as a network error
without a hint. The paho adapter now connects to the bare address; the stored setting stays as the sysop wrote it.
No paho (a fake client), no socket.
"""
import unittest

from mqtt_client import paho_adapter as A
from tests.test_mqtt_k8_ca_file_r72 import FakeClient, adapter


class Host(FakeClient):
    def connect(self, host, port, keepalive):
        self.calls.append(('connect', host, port))
        raise ConnectionRefusedError()


class BareHost(unittest.TestCase):
    def test_bare_host(self):
        for given, bare in (('[2001:db8::1]', '2001:db8::1'), ('2001:db8::1', '2001:db8::1'), (' [::1] ', '::1'),
                            ('192.0.2.10', '192.0.2.10'), ('broker.example', 'broker.example'), ('[]', '[]'),
                            ('[2001:db8::1', '[2001:db8::1'), (None, ''), ('', '')):
            self.assertEqual(A.bare_host(given), bare, given)

    def test_connect_gets_the_bare_address(self):
        client = Host()
        result = adapter(client).connect('[2001:db8::1]', 1883, False, '', '', '', 'popt/md1abc/availability',
                                         clock=lambda: 0.0)
        self.assertEqual(result, (A.RES_NET, 'ConnectionRefusedError'))
        self.assertIn(('connect', '2001:db8::1', 1883), client.calls)


if __name__ == '__main__':
    unittest.main()
