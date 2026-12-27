"""
SECURITY>KOORDINATION-540 K9 (R72 PRIO 107): the paho adapter's _on_message cuts topic and payload at once to one
over the limits of the command gate (TOPIC_MAX, PAYLOAD_MAX), so a big payload is never held in the inbox (up to
INBOX_MAX messages per loop turn) and the gate still drops and counts it (DROP_SIZE). No paho, no socket.
"""
import unittest
from types import SimpleNamespace

from mqtt_client import commands as K
from tests.test_mqtt_k8_ca_file_r72 import FakeClient, adapter
from tests.test_mqtt_service_r72 import Clock


class CutAtOnce(unittest.TestCase):
    def setUp(self):
        self.a = adapter(FakeClient())
        self.a._inbox, self.a.inbox_dropped = [], 0

    def test_big_payload_and_topic_cut(self):
        big = b'x' * (1024 * 1024)
        self.a._on_message(None, None, SimpleNamespace(topic='popt/md1abc/cmd/notify', payload=big, retain=False))
        self.a._on_message(None, None, SimpleNamespace(topic='t' * 5000, payload=b'1', retain=True))
        (t1, p1, r1), (t2, p2, r2) = self.a.messages()
        self.assertEqual((len(p1), r1), (K.PAYLOAD_MAX + 1, False))
        self.assertEqual((len(t2), p2, r2), (K.TOPIC_MAX + 1, b'1', True))

    def test_small_unchanged_and_the_gate_drops_the_cut_one(self):
        ok = b'y' * K.PAYLOAD_MAX
        self.a._on_message(None, None, SimpleNamespace(topic='popt/md1abc/cmd/notify', payload=ok, retain=False))
        self.a._on_message(None, None, SimpleNamespace(topic='popt/md1abc/cmd/notify', payload=ok + b'zz', retain=False))
        (_t, p1, _r), (topic, p2, retain) = self.a.messages()
        self.assertEqual(p1, ok)
        from cfg import log_helpers
        log_helpers._THROTTLE.reset(('mqtt', 'cmd_drop', K.DROP_SIZE))
        self.addCleanup(log_helpers._THROTTLE.reset, ('mqtt', 'cmd_drop', K.DROP_SIZE))
        gate = K.CommandGate('popt/md1abc', Clock(), notify=lambda text: None)
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.assertEqual(gate.handle(topic, p2, retain), K.DROP_SIZE)

    def test_none_payload(self):
        self.a._on_message(None, None, SimpleNamespace(topic=None, payload=None, retain=None))
        self.assertEqual(self.a.messages(), [('', b'', False)])


if __name__ == '__main__':
    unittest.main()
