"""DEV-Meshtastic M1: port configuration and link layer (fake driver, the library is not needed)."""
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_ports.mesh import link as mesh_link
from ax25.ax25_ports.mesh.config import (
    getNew_mesh_cfg, normalize_mesh_cfg, validate_mesh_cfg, link_target, portnum_of,
    PORTNUM_PRIVATE, PORTNUM_TEXT, CONN_SERIAL, CONN_TCP, DEFAULT_TCP_PORT,
)
from ax25.ax25_ports.mesh.link import MeshLink, normalize_packet, node_id_of, LibDriver, CONNECTED, STOPPED
from meshtastic_fake import FakeDriver, lib_packet, wait_for, MY_ID, PEER_ID

TARGET = dict(conn=CONN_TCP, host='192.0.2.10', port=10093)


def fast_cfg(**kw):
    cfg = dict(tx_gap=0.0, reconnect_min=0.01, reconnect_max=0.05, tx_queue=16, rx_queue=64)
    cfg.update(kw)
    return cfg


class TestMeshConfig(unittest.TestCase):
    def test_defaults_have_no_target(self):
        cfg = getNew_mesh_cfg()
        self.assertEqual(cfg['conn'], CONN_TCP)
        self.assertEqual(cfg['ax25_portnum'], 'private')
        self.assertFalse(cfg['bridge_console'] or cfg['bridge_converse'])
        self.assertNotIn('host', cfg)

    def test_unknown_node_never_in_bridge_nodes(self):
        cfg = normalize_mesh_cfg(dict(bridge_nodes={'!00000000': 'MD1AAA', '!0000abcd': 'MD2AAA'}))
        self.assertEqual(cfg['bridge_nodes'], {'!0000abcd': 'MD2AAA'})

    def test_normalize_clamps_and_never_raises(self):
        cfg = normalize_mesh_cfg(dict(hop_limit=99, channel_index=-3, tx_gap='x', conn='BLE', mode='connected',
                                      ax25_portnum='raw', reconnect_min=30, reconnect_max=5))
        self.assertEqual((cfg['hop_limit'], cfg['channel_index']), (7, 0))
        self.assertEqual(cfg['tx_gap'], 2.0)
        self.assertEqual((cfg['conn'], cfg['mode'], cfg['ax25_portnum']), (CONN_TCP, 'ui', 'private'))
        self.assertEqual(cfg['reconnect_max'], 30)
        self.assertEqual(normalize_mesh_cfg(None), getNew_mesh_cfg())
        self.assertEqual(normalize_mesh_cfg(dict(tx_gap=float('nan')))['tx_gap'], 2.0)

    def test_validate(self):
        cfg = getNew_mesh_cfg()
        self.assertEqual(validate_mesh_cfg(cfg, ('192.0.2.10', 10093)), [])
        self.assertIn(('parm_PortParm', 'mesh_err_target'), validate_mesh_cfg(cfg, ('', 0)))
        self.assertIn(('parm_PortParm', 'mesh_err_tcp_port'), validate_mesh_cfg(cfg, ('192.0.2.10', 0)))
        cfg['hop_limit'] = 9
        self.assertIn(('hop_limit', 'mesh_err_range'), validate_mesh_cfg(cfg))
        cfg = dict(getNew_mesh_cfg(), conn=CONN_SERIAL)
        self.assertEqual(validate_mesh_cfg(cfg, ('/dev/ttyFAKE0', 0)), [])

    def test_link_target(self):
        self.assertEqual(link_target(getNew_mesh_cfg(), ('192.0.2.10', 0)),
                         dict(conn=CONN_TCP, host='192.0.2.10', port=DEFAULT_TCP_PORT))
        self.assertEqual(link_target(dict(conn=CONN_SERIAL), ('/dev/ttyFAKE0', 0)),
                         dict(conn=CONN_SERIAL, device='/dev/ttyFAKE0'))
        self.assertEqual(link_target(getNew_mesh_cfg(), ('', 10093)), {})
        self.assertEqual(link_target(getNew_mesh_cfg(), None), {})

    def test_portnum_of(self):
        self.assertEqual(portnum_of('PRIVATE_APP'), PORTNUM_PRIVATE)
        self.assertEqual(portnum_of('TEXT_MESSAGE_APP'), PORTNUM_TEXT)
        self.assertEqual(portnum_of(256), 256)
        self.assertEqual(portnum_of('256'), 256)
        self.assertEqual(portnum_of('POSITION_APP'), -1)
        self.assertEqual(portnum_of(None), -1)


class TestNormalizePacket(unittest.TestCase):
    def test_private_broadcast(self):
        pkt = normalize_packet(lib_packet(b'\x01\x02'), rx_time=5.0)
        self.assertEqual((pkt.portnum, pkt.payload, pkt.from_id, pkt.to_id), (256, b'\x01\x02', PEER_ID, '^all'))
        self.assertTrue(pkt.broadcast)
        self.assertEqual((pkt.hops, pkt.rx_time), (1, 5.0))

    def test_direct_text_and_ids_from_numbers(self):
        raw = lib_packet(b'hallo', portnum='TEXT_MESSAGE_APP', to_id=MY_ID)
        del raw['fromId'], raw['toId']
        pkt = normalize_packet(raw)
        self.assertEqual((pkt.portnum, pkt.from_id, pkt.to_id, pkt.broadcast), (1, PEER_ID, MY_ID, False))

    def test_unreadable(self):
        self.assertIsNone(normalize_packet({'fromId': PEER_ID}))             # encrypted for someone else
        self.assertIsNone(normalize_packet('garbage'))
        raw = lib_packet(b'x')
        raw['decoded']['payload'] = 12
        self.assertIsNone(normalize_packet(raw))
        raw = lib_packet(b'x')
        del raw['fromId'], raw['from']
        self.assertIsNone(normalize_packet(raw))

    def test_no_hop_info(self):
        raw = lib_packet(b'x')
        del raw['hopStart']
        self.assertEqual(normalize_packet(raw).hops, -1)

    def test_node_id_of(self):
        self.assertEqual(node_id_of(0xabcd), '!0000abcd')
        self.assertEqual(node_id_of('!0000abcd'), '!0000abcd')
        self.assertEqual(node_id_of('abcd'), '')
        self.assertEqual(node_id_of(True), '')
        self.assertEqual(node_id_of(-1), '')


class TestLibraryOptional(unittest.TestCase):
    def test_missing_library_reported(self):
        with mock.patch.object(mesh_link.importlib.util, 'find_spec', return_value=None):
            ok, reason = mesh_link.library_available()
        self.assertFalse(ok)
        self.assertIn('meshtastic', reason)

    def test_present_library(self):
        with mock.patch.object(mesh_link.importlib.util, 'find_spec', return_value=object()):
            self.assertEqual(mesh_link.library_available(), (True, ''))

    def test_lib_driver_send_without_hop_limit(self):
        calls = []

        class OldIface:
            def sendData(self, payload, destinationId, portNum, wantAck, channelIndex):
                calls.append((payload, destinationId, portNum, wantAck, channelIndex))

        LibDriver.send(OldIface(), b'x', 256, '^all', 2, 3, False)
        self.assertEqual(calls, [(b'x', '^all', 256, False, 2)])

    def test_lib_driver_node_id_fallback(self):
        class Iface:
            myInfo = type('I', (), {'my_node_num': 0xa001})()

            def getMyNodeInfo(self):
                raise RuntimeError('no db')

        self.assertEqual(LibDriver.my_node_id(Iface()), MY_ID)


class LinkCase(unittest.TestCase):
    def make(self, driver=None, clock=time.monotonic, **cfg):
        self.driver = driver or FakeDriver()
        self.link = MeshLink(3, TARGET, fast_cfg(**cfg), driver=self.driver, clock=clock)
        self.addCleanup(self.link.stop, 1.0)
        return self.link

    def start_connected(self, **cfg):
        link = self.make(**cfg)
        link.start()
        self.assertTrue(wait_for(lambda: link.is_connected))
        return link


class TestMeshLink(LinkCase):
    def test_start_never_blocks(self):
        link = self.make(driver=FakeDriver(open_delay=0.5))
        t0 = time.monotonic()
        link.start()
        self.assertLess(time.monotonic() - t0, 0.2)
        self.assertNotEqual(link.state, CONNECTED)
        self.assertTrue(wait_for(lambda: link.is_connected))
        self.assertEqual(link.my_node_id, MY_ID)

    def test_reconnect_after_failed_connects(self):
        link = self.make(driver=FakeDriver(fail_times=3))
        link.start()
        self.assertTrue(wait_for(lambda: link.is_connected))
        status = link.status()
        self.assertEqual((status['connect_fail'], status['connects']), (3, 1))
        self.assertEqual(link.status()['last_error'], '')

    def test_connection_lost_reconnects_with_new_interface(self):
        link = self.start_connected()
        first = self.driver.current
        self.driver.lose()
        self.assertTrue(wait_for(lambda: len(self.driver.opened) == 2 and link.is_connected))
        self.assertTrue(first.closed)
        self.assertGreaterEqual(self.driver.unsubscribed, 1)
        # a late packet of the old interface is not accepted
        self.driver.inject(lib_packet(b'old'), iface=first)
        self.assertIsNone(link.receive())
        self.assertTrue(link.send(b'new', PORTNUM_PRIVATE))
        self.assertTrue(wait_for(lambda: self.driver.current.sent))

    def test_short_connections_keep_growing_backoff(self):
        """ R18 S2: accept-and-drop does not reset the backoff; a stable connection does. """
        clock = [0.0]
        link = self.start_connected(clock=lambda: clock[0], reconnect_min=0.05, reconnect_max=0.4)
        for expected in (0.05, 0.1, 0.2, 0.4, 0.4):
            connects = link.status()['connects']
            self.driver.lose()
            self.assertTrue(wait_for(lambda: link.status()['connects'] > connects and link.is_connected))
            self.assertEqual(link.status()['last_backoff'], expected)
        clock[0] += 61.0                         # stable for over a minute
        connects = link.status()['connects']
        self.driver.lose()
        self.assertTrue(wait_for(lambda: link.status()['connects'] > connects and link.is_connected))
        self.assertEqual(link.status()['last_backoff'], 0.05)

    def test_lost_event_of_other_interface_ignored(self):
        link = self.start_connected()
        self.driver.lose(iface=object())
        time.sleep(0.05)
        self.assertEqual(len(self.driver.opened), 1)
        self.assertTrue(link.is_connected)

    def test_send_error_reconnects(self):
        link = self.start_connected()
        self.driver.current.broken = True
        link.send(b'x', PORTNUM_PRIVATE)
        self.assertTrue(wait_for(lambda: len(self.driver.opened) == 2 and link.is_connected))
        self.assertEqual(link.status()['tx_error'], 1)

    def test_send_system_exit_reconnects(self):
        """ R19 NIT: an older library calls sys.exit() on errors - the link thread must survive it. """
        link = self.start_connected()

        def exit_send(*_args):
            raise SystemExit(1)
        self.driver.send = exit_send
        link.send(b'x', PORTNUM_PRIVATE)
        self.assertTrue(wait_for(lambda: len(self.driver.opened) == 2 and link.is_connected))
        self.assertEqual(link.status()['tx_error'], 1)

    def test_send_parameters(self):
        link = self.start_connected()
        self.assertTrue(link.send(b'\x01', PORTNUM_PRIVATE, dest=PEER_ID, channel=2, hop_limit=4))
        self.assertTrue(wait_for(lambda: self.driver.sent))
        _iface, payload, portnum, dest, channel, hops, ack, _t = self.driver.sent[0]
        self.assertEqual((payload, portnum, dest, channel, hops, ack), (b'\x01', 256, PEER_ID, 2, 4, False))

    def test_send_when_not_connected_is_dropped(self):
        link = self.make()
        self.assertFalse(link.send(b'x', PORTNUM_PRIVATE))
        self.assertEqual(link.status()['tx_drop'], 1)

    def test_tx_queue_bounded_and_never_blocks(self):
        link = self.start_connected(tx_queue=4)
        self.driver.send_delay = 0.3
        t0 = time.monotonic()
        results = [link.send(bytes([i]), PORTNUM_PRIVATE) for i in range(20)]
        self.assertLess(time.monotonic() - t0, 0.1)
        self.assertGreater(results.count(False), 10)
        self.assertEqual(link.status()['tx_drop'], results.count(False))

    def test_hourly_budget(self):
        """ R18 S3: at most tx_budget_hour packets per hour, the rest is dropped and counted. """
        clock = [1000.0]
        link = self.start_connected(tx_gap=0.0, tx_budget_hour=3, clock=lambda: clock[0])
        with self.assertLogs('PoPT', level='WARNING'):
            for _ in range(5):
                self.assertTrue(link.send(b'x', PORTNUM_PRIVATE))
            self.assertTrue(wait_for(lambda: link.status()['tx'] + link.status()['tx_budget'] == 5))
        self.assertEqual((link.status()['tx'], link.status()['tx_budget']), (3, 2))
        clock[0] += 3601.0
        self.assertTrue(link.send(b'y', PORTNUM_PRIVATE))
        self.assertTrue(wait_for(lambda: link.status()['tx'] == 4))

    def test_tx_gap(self):
        link = self.start_connected(tx_gap=0.1)
        for i in range(3):
            link.send(bytes([i]), PORTNUM_PRIVATE)
        self.assertTrue(wait_for(lambda: len(self.driver.sent) == 3))
        times = [entry[-1] for entry in self.driver.sent]
        self.assertGreaterEqual(times[1] - times[0], 0.09)
        self.assertGreaterEqual(times[2] - times[1], 0.09)

    def test_lost_connection_drops_stale_tx(self):
        link = self.start_connected(tx_gap=5.0)
        link.send(b'a', PORTNUM_PRIVATE)
        self.assertTrue(wait_for(lambda: len(self.driver.sent) == 1))
        link.send(b'b', PORTNUM_PRIVATE)       # waits for the gap
        self.driver.lose()
        self.assertTrue(wait_for(lambda: len(self.driver.opened) == 2 and link.is_connected))
        self.assertEqual(link.status()['tx_queued'], 0)

    def test_rx_filters_portnum_and_foreign_interface(self):
        link = self.start_connected()
        self.driver.inject(lib_packet(b'pos', portnum='POSITION_APP'))
        self.driver.inject(lib_packet(b'other'), iface=object())
        self.driver.inject(lib_packet(b'ax25'))
        pkt = link.receive()
        self.assertEqual(pkt.payload, b'ax25')
        self.assertIsNone(link.receive())
        self.assertEqual(link.status()['rx_foreign'], 1)

    def test_rx_queue_bounded(self):
        link = self.start_connected(rx_queue=8)
        for i in range(20):
            self.driver.inject(lib_packet(bytes([i])))
        self.assertEqual(link.status()['rx_drop'], 12)
        got = []
        while True:
            pkt = link.receive()
            if pkt is None:
                break
            got.append(pkt.payload)
        self.assertEqual(got, [bytes([i]) for i in range(8)])

    def test_parallel_rx_tx_without_loss(self):
        link = self.start_connected(rx_queue=1024, tx_queue=64)
        n_threads, per_thread = 4, 200
        received = []
        done = threading.Event()

        def producer(base):
            for i in range(per_thread):
                self.driver.inject(lib_packet(bytes([base, i % 256]), packet_id=base * 1000 + i))

        def consumer():
            while not done.is_set() or link.status()['rx_queued']:
                pkt = link.receive()
                if pkt is None:
                    time.sleep(0.0005)
                    continue
                received.append(pkt.packet_id)

        sent_ok = []

        def sender():
            for i in range(100):
                if link.send(bytes([i]), PORTNUM_PRIVATE):
                    sent_ok.append(i)
                time.sleep(0.0005)

        threads = [threading.Thread(target=producer, args=(b,)) for b in range(n_threads)]
        cons = threading.Thread(target=consumer)
        snd = threading.Thread(target=sender)
        cons.start()
        snd.start()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        done.set()
        cons.join(5)
        snd.join(5)
        self.assertEqual(sorted(received), sorted(b * 1000 + i for b in range(n_threads) for i in range(per_thread)))
        self.assertEqual(link.status()['rx_drop'], 0)
        self.assertTrue(wait_for(lambda: len(self.driver.sent) == len(sent_ok)))

    def test_stop_and_restart_uses_new_thread(self):
        link = self.start_connected()
        thread1 = link._thread
        link.stop()
        self.assertEqual(link.state, STOPPED)
        self.assertFalse(thread1.is_alive())
        self.assertTrue(self.driver.current.closed)
        link.stop()                          # twice is fine
        link.start()
        self.assertTrue(wait_for(lambda: link.is_connected))
        self.assertIsNot(link._thread, thread1)
        self.assertEqual(len(self.driver.opened), 2)

    def test_stop_during_backoff_is_quick(self):
        link = self.make(driver=FakeDriver(fail_times=100), reconnect_min=5.0, reconnect_max=5.0)
        link.start()
        self.assertTrue(wait_for(lambda: link.status()['connect_fail'] >= 1))
        t0 = time.monotonic()
        link.stop()
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_stop_with_hanging_connect_returns(self):
        link = self.make(driver=FakeDriver(open_delay=2.0))
        link.start()
        t0 = time.monotonic()
        with self.assertLogs('PoPT', level='WARNING'):
            link.stop(timeout=0.2)
        self.assertLess(time.monotonic() - t0, 1.0)
        # the late interface is closed again, never used
        self.assertTrue(wait_for(lambda: self.driver.opened and self.driver.current.closed, timeout=3.0))


if __name__ == '__main__':
    unittest.main()
