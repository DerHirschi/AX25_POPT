""" Own Meshtastic driver without the library (MS2) against a fake node: start-up, RX, TX, heartbeat,
reboot and loss, TCP, and the same MeshLink as the library driver. """
import time
import unittest

from ax25.ax25_ports.mesh import meshtastic_proto as mt
from ax25.ax25_ports.mesh.config import BROADCAST_ID, CONN_TCP, PORTNUM_PRIVATE, PORTNUM_TEXT
from ax25.ax25_ports.mesh.link import CONNECTED, MeshLink, normalize_packet
from ax25.ax25_ports.mesh.meshtastic_stream import MeshtasticError, MeshtasticStreamDriver
from meshtastic_fake import wait_for
from meshtastic_stream_fake import FakeMeshtasticNode, MY_NUM, PEER_NUM

TARGET = dict(conn=CONN_TCP, host='192.0.2.10', port=10093)
ENVELOPE = b'\xf5\x11' + b'AX25-frame-bytes'


class StreamCase(unittest.TestCase):
    def open(self, fake=None, **kw):
        self.fake = fake or FakeMeshtasticNode()
        self.driver = MeshtasticStreamDriver(transport_factory=lambda target, timeout: self.fake.transport(),
                                             config_timeout=kw.pop('config_timeout', 2.0), **kw)
        self.received, self.lost = [], []
        dev = self.driver.open(TARGET, 1.0)
        self.addCleanup(dev.close)
        self.driver.subscribe(lambda packet, interface=None: self.received.append((packet, interface)),
                              lambda interface=None: self.lost.append(interface))
        return dev


class TestStartUp(StreamCase):
    def test_config_dump(self):
        dev = self.open()
        self.assertEqual(self.driver.my_node_id(dev), f'!{MY_NUM:08x}')
        self.assertEqual(self.fake.received, ['want_config'])
        status = self.driver.device_status()
        self.assertEqual((status['node_infos'], status['other'], status['bad']), (3, 1, 0))
        self.assertGreater(status['debug_bytes'], 0)             # boot log between the frames

    def test_no_answer_times_out_and_closes(self):
        fake = FakeMeshtasticNode()
        fake.silent = True
        started = time.monotonic()
        with self.assertRaises(MeshtasticError):
            self.open(fake, config_timeout=0.3)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertTrue(fake.closed.is_set())


class TestTraffic(StreamCase):
    def test_receive_packets(self):
        dev = self.open()
        self.fake.inject(ENVELOPE, PORTNUM_PRIVATE)
        self.fake.inject('Moin'.encode(), PORTNUM_TEXT, dest=MY_NUM, channel=1)
        self.fake.inject(b'', 1, encrypted=True)
        self.assertTrue(wait_for(lambda: len(self.received) == 2))
        (first, iface), (second, _i) = self.received
        self.assertIs(iface, dev)
        pkt = normalize_packet(first)
        self.assertEqual((pkt.portnum, pkt.payload, pkt.from_id, pkt.broadcast, pkt.hops, pkt.rx_rssi),
                         (PORTNUM_PRIVATE, ENVELOPE, f'!{PEER_NUM:08x}', True, 1, -97))
        pkt = normalize_packet(second)
        self.assertEqual((pkt.to_id, pkt.broadcast, pkt.channel), (f'!{MY_NUM:08x}', False, 1))
        self.assertTrue(wait_for(lambda: self.driver.device_status()['encrypted'] == 1))

    def test_send(self):
        dev = self.open()
        self.driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.driver.send(dev, b'hallo', PORTNUM_TEXT, f'!{PEER_NUM:08x}', 2, 5, True)
        self.assertTrue(wait_for(lambda: len(self.fake.sent) == 2))
        first, second = self.fake.sent
        self.assertEqual(first[:6], (ENVELOPE, PORTNUM_PRIVATE, mt.BROADCAST_NUM, 0, 3, False))
        self.assertEqual(second[:6], (b'hallo', PORTNUM_TEXT, PEER_NUM, 2, 5, True))
        self.assertNotEqual(first[6], second[6])
        self.assertTrue(wait_for(lambda: self.driver.device_status()['queue_free'] == 15))

    def test_bad_send_is_refused_not_raised(self):
        dev = self.open()
        self.driver.send(dev, b'x' * 300, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.driver.send(dev, b'x', PORTNUM_PRIVATE, 'MD1ABC', 0, 3, False)
        self.assertEqual(self.driver.device_status()['tx_error'], 2)
        self.assertEqual(self.fake.sent, [])

    def test_queue_refused_counted(self):
        dev = self.open()
        self.fake.queue_res = 5
        self.driver.send(dev, b'x', PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.assertTrue(wait_for(lambda: self.driver.device_status()['queue_refused'] == 1))

    def test_garbage_between_frames(self):
        self.open()
        self.fake.garbage(b'\x94\x94\xc3\xff\xffjunk')
        self.fake.put(b'\x0a\x05\x01')                          # truncated field: bad, not fatal
        self.fake.inject(ENVELOPE, PORTNUM_PRIVATE)
        self.assertTrue(wait_for(lambda: len(self.received) == 1))
        self.assertEqual(self.driver.device_status()['bad'], 1)
        self.assertEqual(self.lost, [])


class TestKeepAliveAndLoss(StreamCase):
    def test_heartbeat_when_idle(self):
        self.open(heartbeat=0.1)
        self.assertTrue(wait_for(lambda: 'heartbeat' in self.fake.received))
        self.assertGreater(self.driver.device_status()['heartbeats'], 0)

    def test_reboot_means_lost(self):
        dev = self.open()
        self.fake.reboot()
        self.assertTrue(wait_for(lambda: self.lost == [dev]))
        with self.assertRaises(MeshtasticError):
            self.driver.send(dev, b'x', PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)

    def test_connection_drop(self):
        dev = self.open()
        self.fake.drop_connection()
        self.assertTrue(wait_for(lambda: self.lost == [dev]))

    def test_close_says_goodbye(self):
        dev = self.open()
        dev.close()
        self.assertEqual(self.fake.received[-1], 'disconnect')
        self.assertEqual(self.lost, [])
        dev.close()                                             # twice: harmless


class TestTcp(unittest.TestCase):
    def test_socket_transport(self):
        fake = FakeMeshtasticNode()
        server, port = fake.serve_tcp()
        self.addCleanup(server.close)
        self.addCleanup(fake.drop_connection)
        driver = MeshtasticStreamDriver(config_timeout=3.0)
        dev = driver.open(dict(conn=CONN_TCP, host='127.0.0.1', port=port), 2.0)
        self.addCleanup(dev.close)
        self.assertEqual(driver.my_node_id(dev), f'!{MY_NUM:08x}')
        driver.send(dev, ENVELOPE, PORTNUM_PRIVATE, BROADCAST_ID, 0, 3, False)
        self.assertTrue(wait_for(lambda: fake.sent))


class TestWithMeshLink(unittest.TestCase):
    """ The same MeshLink as with the library: RX, TX, reconnect with a new device after a loss. """

    def test_link_roundtrip_and_reconnect(self):
        fakes = []

        def factory(target, timeout):
            fakes.append(FakeMeshtasticNode())
            return fakes[-1].transport()
        driver = MeshtasticStreamDriver(transport_factory=factory, config_timeout=2.0)
        link = MeshLink(4, TARGET, dict(tx_gap=0, reconnect_min=1, reconnect_max=5), driver=driver,
                        want_portnums=(PORTNUM_PRIVATE, PORTNUM_TEXT))
        link.start()
        self.addCleanup(link.stop)
        self.assertTrue(wait_for(lambda: link.state == CONNECTED))
        self.assertEqual(link.my_node_id, f'!{MY_NUM:08x}')
        fakes[0].inject(ENVELOPE, PORTNUM_PRIVATE)
        fakes[0].inject(b'other app', 67)                       # not wanted: filtered by the link
        self.assertTrue(wait_for(lambda: link.status()['rx'] == 1))
        pkt = link.receive()
        self.assertEqual((pkt.portnum, pkt.payload, pkt.from_id), (PORTNUM_PRIVATE, ENVELOPE, f'!{PEER_NUM:08x}'))
        self.assertTrue(link.send(ENVELOPE, PORTNUM_PRIVATE))
        self.assertTrue(wait_for(lambda: fakes[0].sent))
        fakes[0].reboot()
        self.assertTrue(wait_for(lambda: len(fakes) == 2 and link.state == CONNECTED, timeout=5.0))
        fakes[1].inject('wieder da'.encode(), PORTNUM_TEXT)
        self.assertTrue(wait_for(lambda: link.status()['rx'] == 2))
        self.assertEqual(link.receive().portnum, PORTNUM_TEXT)
        started = time.monotonic()
        link.stop()
        self.assertLess(time.monotonic() - started, 3.0)


if __name__ == '__main__':
    unittest.main()
