"""Fehlerjagd R42 B2 (DEV-TNC): TNC2 emulator in KISS mode, client change.

A client sent a half KISS frame and went away; the first FEND of the next client ended that fragment and
it went on air as a cut frame. A client change now starts a new KISS stream.
"""
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu.kissmode import KissHandler
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_KISS
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS
from tests.test_tnc_emu_kiss import kiss, raw_frame


class TestKissClientChange(unittest.TestCase):
    def setUp(self):
        self.frames = []
        self.handler = KissHandler(self.frames.append)
        self.session = TncSession(FakeAdapter(), {}, clock=lambda: FIXED_TS, kiss_handler=self.handler)
        self.session.client_connected(True)
        self.session.feed(b'\x1b@K\r')
        self.assertEqual(self.session.mode, MODE_KISS)
        self.session.take_output()

    def test_half_frame_of_old_client_is_dropped(self):
        frame = raw_frame(payload=b'hello world, complete frame')
        self.session.feed(b'\xc0\x00' + frame[:20])            # old client: half a frame, then gone
        self.session.client_connected(False)
        self.session.client_connected(True)
        self.session.feed(kiss(frame))
        self.assertEqual(self.frames, [frame])

    def test_reconnect_without_disconnect_event_also_resets(self):
        frame = raw_frame()
        self.session.feed(b'\xc0\x00' + frame[:10])
        self.session.client_connected(True)                     # new client seen directly
        self.session.feed(kiss(frame))
        self.assertEqual(self.frames, [frame])

    def test_same_client_split_frame_still_works(self):
        frame = raw_frame()
        data = kiss(frame)
        self.session.feed(data[:7])
        self.session.feed(data[7:])
        self.assertEqual(self.frames, [frame])

    def test_still_kiss_mode_after_client_change(self):
        self.session.client_connected(False)
        self.session.client_connected(True)
        self.assertEqual(self.session.mode, MODE_KISS)


if __name__ == '__main__':
    unittest.main()
