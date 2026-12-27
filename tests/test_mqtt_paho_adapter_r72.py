"""
PRIO 107 step 2: mqtt_client/paho_adapter.py against the real paho-mqtt 2.1 (skipped without it: ws, vps and the
Pis have no paho; runs in the coordination's .venv). No broker: a closed loopback port (ab 10094, 10093 is the
test watch's) and the callbacks called the way paho VERSION2 calls them.
"""
import inspect
import ssl
import unittest

from mqtt_client import paho_adapter as A
from mqtt_client.paho_check import PAHO_OK, paho_state

PAHO_2_1 = paho_state() == PAHO_OK
CLOSED_PORT = 10097


class TestWithoutPaho(unittest.TestCase):
    def test_classify_and_code(self):
        self.assertEqual(A.classify_error(ssl.SSLError()), (A.RES_TLS, 'SSLError'))
        self.assertEqual(A.classify_error(ssl.CertificateError())[0], A.RES_TLS)
        self.assertEqual(A.classify_error(ConnectionRefusedError()), (A.RES_NET, 'ConnectionRefusedError'))
        self.assertEqual((A._code(5), A._code(None), A._code('x')), (5, -1, -1))
        self.assertEqual(A.AUTH_CODES, frozenset((4, 5, 134, 135)))


@unittest.skipUnless(PAHO_2_1, 'paho-mqtt 2.1 not installed')
class TestPaho(unittest.TestCase):
    def test_version2_callback_signatures(self):
        import paho.mqtt.client as mqtt
        adapter = A.PahoAdapter('popt-test')
        client = adapter._client
        self.assertEqual(client._callback_api_version, mqtt.CallbackAPIVersion.VERSION2)
        # VERSION2: on_connect(client, userdata, flags, reason_code, properties), on_disconnect the same
        self.assertEqual(len(inspect.signature(adapter._on_connect).parameters), 5)
        self.assertEqual(len(inspect.signature(adapter._on_disconnect).parameters), 5)

    def test_reason_codes_of_paho(self):
        from paho.mqtt.packettypes import PacketTypes
        from paho.mqtt.reasoncodes import ReasonCode
        adapter = A.PahoAdapter('popt-test')
        for value, up in ((0, True), (134, False), (135, False)):
            adapter._on_connect(None, None, None, ReasonCode(PacketTypes.CONNACK, identifier=value), None)
            self.assertEqual((adapter._connack, adapter._up), (value, up))
        self.assertIn(134, A.AUTH_CODES)

    def test_messages_and_subscribe_without_connection(self):
        import paho.mqtt.client as mqtt
        adapter = A.PahoAdapter('popt-test')
        self.assertEqual(len(inspect.signature(adapter._on_message).parameters), 3)      # VERSION2 on_message
        msg = mqtt.MQTTMessage(topic=b'popt/t/cmd/rule/x')
        msg.payload, msg.retain = b'1', True
        adapter._on_message(None, None, msg)
        self.assertEqual(adapter.messages(), [('popt/t/cmd/rule/x', b'1', True)])
        self.assertEqual(adapter.messages(), [])
        for _ in range(A.INBOX_MAX + 5):
            adapter._on_message(None, None, msg)
        self.assertEqual(len(adapter.messages()), A.INBOX_MAX)
        self.assertEqual((adapter.take_dropped(), adapter.take_dropped()), (5, 0))
        self.assertFalse(adapter.subscribe('popt/t/cmd/#'))          # not connected: False, never raises

    def test_closed_port_is_net_never_raises(self):
        adapter = A.PahoAdapter('popt-test')
        result = adapter.connect('127.0.0.1', CLOSED_PORT, False, '', 'md1abc', 'x', 'popt/t/availability')
        self.assertEqual(result[0], A.RES_NET)
        self.assertFalse(adapter.loop(0.01))
        self.assertFalse(adapter.publish('popt/t/x', 'y'))
        adapter.disconnect()

    def test_bad_ca_file_is_tls_or_net(self):
        adapter = A.PahoAdapter('popt-test')
        result = adapter.connect('127.0.0.1', CLOSED_PORT, True, '/nonexistent/ca.pem', '', '', 'p/availability')
        self.assertIn(result[0], (A.RES_TLS, A.RES_NET))


if __name__ == '__main__':
    unittest.main()
