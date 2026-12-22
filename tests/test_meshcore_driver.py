"""
MeshCore driver with a fake companion device: handshake, push/answer ordering, sync, TX, loss, MeshLink.
"""
import threading
import time
import unittest

from ax25.ax25_ports.mesh import meshcore_proto as mp
from ax25.ax25_ports.mesh.config import BROADCAST_ID, CONN_TCP, PORTNUM_PRIVATE, PORTNUM_TEXT
from ax25.ax25_ports.mesh.link import CONNECTED, MeshLink
from ax25.ax25_ports.mesh.meshcore_driver import (
    MeshCoreDriver, MeshCoreError, MeshCoreTimeout, UNKNOWN_NODE, node_of_name,
)
from meshcore_fake import FakeMeshCore
from meshtastic_fake import wait_for

TARGET = dict(conn=CONN_TCP, host='192.0.2.10', port=10093)
ENVELOPE = b'\xf5\x11' + b'AX25-frame-bytes'
CHANNEL_MSG = (bytes((mp.RESP_CHANNEL_MSG_V3, 0, 0, 0, 0, 1, 0)) + bytes(4) + b'MD2XYZ: unexpected')


def make_driver(fake, **kwargs):
    kwargs.setdefault('command_timeout', 1.0)
    kwargs.setdefault('sync_poll', 0.2)
    return MeshCoreDriver(transport_factory=lambda target, timeout: fake.transport(), clock=lambda: 1_700_000_000,
                          **kwargs)


class DriverCase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMeshCore()
        self.driver = make_driver(self.fake)
        self.received = []
        self.lost = []

    def tearDown(self):
        dev = self.driver._dev
        if dev is not None:
            dev.close()

    def open(self):
        dev = self.driver.open(TARGET, 2.0)
        self.driver.subscribe(lambda packet, interface=None: self.received.append((packet, interface)),
                              lambda interface=None: self.lost.append(interface))
        return dev


class TestDriver(DriverCase):
    def test_handshake(self):
        dev = self.open()
        self.assertEqual(self.fake.commands[:2], [mp.CMD_DEVICE_QUERY, mp.CMD_APP_START])
        self.assertEqual(dev.node_name, 'MD1ABC node')
        self.assertEqual(dev.fw_ver, 14)
        self.assertEqual(MeshCoreDriver.my_node_id(dev), node_of_name('MD1ABC node'))
        self.assertTrue(wait_for(lambda: mp.CMD_SYNC_NEXT_MESSAGE in self.fake.commands))  # initial sync

    def test_pushes_between_command_and_answer(self):
        dev = self.open()       # the fake sends a 0x88 push before every answer
        self.assertGreater(dev.stats['pushes'], 1)
        self.assertEqual(dev.stats['stray'], 0)

    def test_garbage_in_stream(self):
        self.fake.garbage(b'\r\nboot: hello\r\n')
        dev = self.open()
        self.assertEqual(dev.node_name, 'MD1ABC node')
        self.assertTrue(wait_for(lambda: dev.stats['garbage'] > 0))

    def test_rx_channel_data(self):
        dev = self.open()
        self.fake.channel_data(ENVELOPE, channel=0)
        self.assertTrue(wait_for(lambda: self.received))
        packet, iface = self.received[0]
        self.assertIs(iface, dev)
        self.assertEqual(packet['decoded'], dict(portnum=PORTNUM_PRIVATE, payload=ENVELOPE))  # seq byte gone
        self.assertEqual((packet['fromId'], packet['toId'], packet['channel']), (UNKNOWN_NODE, BROADCAST_ID, 0))
        self.assertEqual((packet['hopStart'], packet['hopLimit']), (1, 0))

    def test_rx_other_data_type_ignored(self):
        self.open()
        self.fake.channel_data(ENVELOPE, data_type=0xFF01)
        self.fake.channel_data(ENVELOPE)
        self.assertTrue(wait_for(lambda: self.received))
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.driver.stats['rx_other_type'], 1)

    def test_rx_channel_text_and_names(self):
        dev = self.open()
        self.fake.channel_text('MD2XYZ', 'Hallo ä')
        self.fake.channel_text('nobody-prefix', 'x', notify=False)
        self.fake.offline[-1] = self.fake.offline[-1][:11] + b'plain text'
        self.fake.channel_text('MD3QQQ', 'zwei')
        self.assertTrue(wait_for(lambda: len(self.received) == 3))
        texts = [(p['fromId'], p['decoded']['payload']) for p, _i in self.received]
        self.assertEqual(texts, [(node_of_name('MD2XYZ'), 'Hallo ä'.encode('utf-8')),
                                 (UNKNOWN_NODE, b'plain text'),
                                 (node_of_name('MD3QQQ'), b'zwei')])
        self.assertEqual(self.received[0][0]['decoded']['portnum'], PORTNUM_TEXT)

    def test_direct_messages_ignored(self):
        dev = self.open()
        self.fake.direct_text()
        self.fake.channel_text('MD2XYZ', 'after')
        self.assertTrue(wait_for(lambda: self.received))
        self.assertEqual(dev.stats['direct_ignored'], 1)
        self.assertEqual(len(self.received), 1)

    def test_fallback_poll_without_push(self):
        self.open()
        self.fake.channel_text('MD2XYZ', 'no push', notify=False)
        self.assertTrue(wait_for(lambda: self.received, timeout=2.0))

    def test_full_device_queue_fetched_in_rounds(self):
        self.open()
        for number in range(16):
            self.fake.channel_text('MD2XYZ', f'n{number}', notify=False)
        self.fake.channel_text('MD2XYZ', 'last')
        self.assertTrue(wait_for(lambda: len(self.received) == 16))
        self.assertEqual(self.received[-1][0]['decoded']['payload'], b'last')   # oldest dropped by firmware

    def test_send_data_with_sequence(self):
        dev = self.open()
        self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 1, 3, False)
        self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 1, 3, False)
        self.assertEqual(self.fake.sent, [('data', 1, mp.DATA_TYPE_POPT, b'\x01' + ENVELOPE),
                                          ('data', 1, mp.DATA_TYPE_POPT, b'\x02' + ENVELOPE)])

    def test_send_text(self):
        dev = self.open()
        self.driver.send(dev, 'Hallo Mesh'.encode('utf-8'), PORTNUM_TEXT, BROADCAST_ID, 0, 3, False)
        self.assertEqual(self.fake.sent, [('text', 0, 'Hallo Mesh')])

    def test_message_during_send_is_no_answer(self):
        """ R18 N2: a message frame arriving while a send command waits is delivered, not taken as answer. """
        dev = self.open()
        self.assertTrue(wait_for(lambda: mp.CMD_SYNC_NEXT_MESSAGE in self.fake.commands))
        original = self.fake._answer

        def answer_with_message_first(body):
            if body == bytes((mp.RESP_OK,)):
                self.fake._out.put(b'>' + bytes((len(CHANNEL_MSG), 0)) + CHANNEL_MSG)
            original(body)
        self.fake._answer = answer_with_message_first
        self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.assertEqual(self.driver.stats['tx_error'], 0)
        self.assertTrue(wait_for(lambda: self.received))
        self.assertEqual(self.received[0][0]['decoded']['payload'], b'unexpected')

    def test_direct_send_refused(self):
        dev = self.open()
        self.driver.send(dev, b'x', PORTNUM_TEXT, '!0000abcd', 0, 3, False)
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.driver.stats['tx_refused'], 1)

    def test_device_error_is_not_a_connection_loss(self):
        dev = self.open()
        self.fake.refuse = 3
        with self.assertLogs('PoPT', level='WARNING'):
            self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 9, 3, False)
        self.assertEqual(self.driver.stats['tx_error'], 2)
        self.assertFalse(dev.lost.is_set())

    def test_timeout_is_a_loss(self):
        dev = self.open()
        self.fake.silent = True
        with self.assertRaises(MeshCoreTimeout):
            self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.assertTrue(dev.lost.is_set())
        self.assertEqual(self.lost, [dev])
        with self.assertRaises(MeshCoreError):
            dev.command(mp.cmd_sync_next())

    def test_eof_reports_loss(self):
        dev = self.open()
        self.fake.drop_connection()
        self.assertTrue(wait_for(lambda: self.lost == [dev]))

    def test_handshake_timeout_closes(self):
        self.fake.silent = True
        with self.assertRaises(MeshCoreTimeout):
            self.driver.open(TARGET, 1.0)
        self.assertTrue(self.fake.closed.is_set())

    def test_one_command_at_a_time(self):
        dev = self.open()
        errors = []

        def sender():
            try:
                for _ in range(20):
                    self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
            except Exception as ex:      # pragma: no cover
                errors.append(ex)
        threads = [threading.Thread(target=sender) for _ in range(3)]
        for thread in threads:
            thread.start()
        for number in range(10):
            self.fake.channel_text('MD2XYZ', f'n{number}')
        for thread in threads:
            thread.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(len(self.fake.sent), 60)
        self.assertTrue(wait_for(lambda: len(self.received) == 10))


class TestOverTcp(unittest.TestCase):
    def test_socket_transport(self):
        fake = FakeMeshCore()
        server, port = fake.serve_tcp()
        self.addCleanup(server.close)
        driver = MeshCoreDriver(command_timeout=2.0, sync_poll=0.2)
        received = []
        dev = driver.open(dict(conn=CONN_TCP, host='127.0.0.1', port=port), 2.0)
        self.addCleanup(dev.close)
        driver.subscribe(lambda packet, interface=None: received.append(packet), lambda interface=None: None)
        self.assertEqual(dev.node_name, 'MD1ABC node')
        fake.channel_data(ENVELOPE)
        self.assertTrue(wait_for(lambda: received))
        driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.assertEqual(fake.sent[0][3], b'\x01' + ENVELOPE)


class TestWithMeshLink(unittest.TestCase):
    """ The same MeshLink as Meshtastic: reconnect with a new device after a loss. """

    def test_link_roundtrip_and_reconnect(self):
        fakes = []

        def factory(target, timeout):
            fakes.append(FakeMeshCore())
            return fakes[-1].transport()
        driver = MeshCoreDriver(transport_factory=factory, command_timeout=1.0, sync_poll=0.2)
        link = MeshLink(4, TARGET, dict(tx_gap=0, reconnect_min=1, reconnect_max=5), driver=driver,
                        want_portnums=(PORTNUM_PRIVATE, PORTNUM_TEXT))
        link.start()
        self.addCleanup(link.stop)
        self.assertTrue(wait_for(lambda: link.state == CONNECTED))
        self.assertEqual(link.my_node_id, node_of_name('MD1ABC node'))
        fakes[0].channel_data(ENVELOPE)
        self.assertTrue(wait_for(lambda: link.status()['rx'] == 1))
        pkt = link.receive()
        self.assertEqual((pkt.portnum, pkt.payload, pkt.from_id), (PORTNUM_PRIVATE, ENVELOPE, UNKNOWN_NODE))
        self.assertTrue(link.send(ENVELOPE, PORTNUM_PRIVATE))
        self.assertTrue(wait_for(lambda: fakes[0].sent))
        fakes[0].drop_connection()
        self.assertTrue(wait_for(lambda: len(fakes) == 2 and link.state == CONNECTED, timeout=5.0))
        fakes[1].channel_text('MD2XYZ', 'wieder da')
        self.assertTrue(wait_for(lambda: link.status()['rx'] == 2))
        pkt = link.receive()
        self.assertEqual((pkt.portnum, pkt.from_id), (PORTNUM_TEXT, node_of_name('MD2XYZ')))
        started = time.monotonic()
        link.stop()
        self.assertLess(time.monotonic() - started, 3.0)

    def test_loss_before_subscribe_reconnects(self):
        """ Device gone right after the handshake (before subscribe set on_lost): the link must not stay
        'connected' to a dead device (Fehlerjagd R42, F1). """
        fakes = []

        class Driver(MeshCoreDriver):
            def subscribe(self, on_receive, on_lost):
                if len(fakes) == 1:
                    fakes[0].drop_connection()
                    assert wait_for(lambda: self._dev.lost.is_set())
                super().subscribe(on_receive, on_lost)

        def factory(target, timeout):
            fakes.append(FakeMeshCore())
            return fakes[-1].transport()
        driver = Driver(transport_factory=factory, command_timeout=1.0, sync_poll=0.2)
        link = MeshLink(4, TARGET, dict(tx_gap=0, reconnect_min=1, reconnect_max=5), driver=driver,
                        want_portnums=(PORTNUM_PRIVATE, PORTNUM_TEXT))
        link.start()
        self.addCleanup(link.stop)
        self.assertTrue(wait_for(lambda: len(fakes) == 2 and link.state == CONNECTED, timeout=6.0))
        fakes[1].channel_text('MD2XYZ', 'wieder da')
        self.assertTrue(wait_for(lambda: link.status()['rx'] == 1))


if __name__ == '__main__':
    unittest.main()
