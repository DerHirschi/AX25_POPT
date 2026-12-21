""" DEV-Cleanup M4/M5/L5 (long-run report r38): an unexpected error in one frame, one MeshCore sync round or one
heartbeat must not end the helper thread silently; a reader that keeps failing declares the device lost. """
import threading
import unittest
from unittest import mock

from ax25.ax25_ports.mesh import meshcore_driver, meshtastic_proto, meshtastic_stream
from ax25.ax25_ports.mesh.config import PORTNUM_PRIVATE
from ax25.ax25_ports.mesh.thread_guard import ThreadGuard
from cfg import log_helpers
from meshtastic_fake import wait_for
from meshtastic_stream_fake import FakeMeshtasticNode
from test_meshcore_driver import DriverCase
from test_meshtastic_stream import StreamCase

ENVELOPE = b'\xf5\x11' + b'\x00' * 15


def fail_first(real, count, exc=KeyError):
    """ side_effect: the first `count` calls raise exc, then the real function """
    calls = []
    lock = threading.Lock()

    def wrapper(*args, **kwargs):
        with lock:
            calls.append(1)
            n = len(calls)
        if n <= count:
            raise exc('test')
        return real(*args, **kwargs)
    return wrapper


class GuardCase:
    def setUp(self):
        super().setUp()
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)


class TestThreadGuard(GuardCase, unittest.TestCase):
    def test_counts_resets_and_gives_up(self):
        lost, stats = [], {}
        guard = ThreadGuard('Test', lambda: lost.append(1), stats, limit=3)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertFalse(guard.failed('frame', KeyError('x')))
            self.assertFalse(guard.failed('frame', KeyError('x')))
            guard.ok('frame')
            self.assertFalse(guard.failed('frame', KeyError('x')))
            self.assertFalse(guard.failed('frame', KeyError('x')))
            self.assertTrue(guard.failed('frame', KeyError('x')))
        self.assertEqual((stats['unexpected'], lost), (5, [1]))
        self.assertIn('KeyError in frame', logs.output[0])
        self.assertEqual(len(logs.records), 2)              # throttled 'skipped' + the give-up line (own key)
        self.assertIn('3 in a row - reconnecting', logs.output[1])

    def test_no_exception_message_in_the_log(self):
        guard = ThreadGuard('Test', lambda: None, {}, limit=5)
        data = bytes((0xF5,)) + 'sec'.encode() + 'ret'.encode()    # the message would quote these bytes
        try:
            data.decode('utf-8')
        except UnicodeDecodeError as ex:
            with self.assertLogs('PoPT', level='ERROR') as logs:
                guard.failed('frame', ex)
        self.assertIn('UnicodeDecodeError in frame', logs.output[0])
        self.assertNotIn('0xf5', logs.output[0])
        self.assertNotIn('secret', logs.output[0])


class TestMeshtasticReader(GuardCase, StreamCase):
    def test_odd_frame_is_skipped_reader_goes_on(self):
        dev = self.open()
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(meshtastic_proto, 'parse_from_radio',
                                   side_effect=fail_first(meshtastic_proto.parse_from_radio, 1, IndexError)):
                self.fake.inject(ENVELOPE, PORTNUM_PRIVATE)         # this frame hits the error
                self.fake.inject(ENVELOPE, PORTNUM_PRIVATE)
                self.assertTrue(wait_for(lambda: len(self.received) == 1))
        self.assertEqual(dev.stats['unexpected'], 1)
        self.assertFalse(dev.lost.is_set())
        self.assertEqual(self.lost, [])

    def test_reader_that_keeps_failing_declares_lost(self):
        dev = self.open()
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(meshtastic_proto, 'parse_from_radio', side_effect=KeyError('broken')):
                for _ in range(25):
                    self.fake.inject(ENVELOPE, PORTNUM_PRIVATE)
                self.assertTrue(wait_for(lambda: dev.lost.is_set()))
        self.assertTrue(wait_for(lambda: self.lost))
        self.assertGreaterEqual(dev.stats['unexpected'], 20)

    def test_heartbeat_that_keeps_failing_declares_lost(self):
        dev = self.open(heartbeat=0.4)       # ticks every 0.1 s: idle ticks between the attempts must not reset
        dev._guard._limit = 3
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(meshtastic_proto, 'to_heartbeat', side_effect=RuntimeError('broken')):
                self.assertTrue(wait_for(lambda: dev.lost.is_set(), timeout=4.0))
        self.assertTrue(wait_for(lambda: self.lost))

    def test_heartbeat_survives_an_unexpected_error(self):
        dev = self.open(heartbeat=0.1)
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(meshtastic_proto, 'to_heartbeat',
                                   side_effect=fail_first(meshtastic_proto.to_heartbeat, 1, RuntimeError)):
                self.assertTrue(wait_for(lambda: dev.stats['heartbeats'] >= 1, timeout=3.0))
        self.assertEqual(dev.stats['unexpected'], 1)
        self.assertFalse(dev.lost.is_set())


class TestMeshCoreThreads(GuardCase, DriverCase):
    def test_odd_frame_is_skipped_reader_goes_on(self):
        dev = self.open()
        real_is_push, hit = meshcore_driver.mp.is_push, []

        def is_push(body):          # only the first MSG_WAITING push fails (never an answer of a running command)
            if body[:1] == bytes((meshcore_driver.mp.PUSH_MSG_WAITING,)) and not hit:
                hit.append(1)
                raise IndexError('test')
            return real_is_push(body)
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(meshcore_driver.mp, 'is_push', side_effect=is_push):
                self.fake.channel_data(ENVELOPE)
                self.assertTrue(wait_for(lambda: dev.stats['unexpected'] == 1))
                self.fake.channel_data(ENVELOPE, seq=2)
                self.assertTrue(wait_for(lambda: len(self.received) == 2, timeout=3.0))
        self.assertFalse(dev.lost.is_set())

    def test_sync_round_error_next_round_tries_again(self):
        dev = self.open()
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(dev, 'sync_round', side_effect=fail_first(dev.sync_round, 1, ValueError)):
                self.fake.channel_data(ENVELOPE)
                self.assertTrue(wait_for(lambda: self.received, timeout=3.0))
        self.assertEqual(dev.stats['unexpected'], 1)
        self.assertFalse(dev.lost.is_set())

    def test_sync_that_keeps_failing_declares_lost(self):
        dev = self.open()
        dev._guard._limit = 3
        with self.assertLogs('PoPT', level='ERROR'):
            with mock.patch.object(dev, 'sync_round', side_effect=ValueError('broken')):
                self.assertTrue(wait_for(lambda: dev.lost.is_set(), timeout=4.0))
        self.assertTrue(wait_for(lambda: self.lost))


if __name__ == '__main__':
    unittest.main()
