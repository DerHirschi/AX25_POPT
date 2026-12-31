"""
TESTWACHE-207 (KOORDINATION check of the "ghost link"): a frame of a link that has ended (a late I frame or RR
after the DISC/UA, as a delayed or repeated frame on the air) must not open a channel at the PoPT server. AX.25
2.0/2.2 (disconnected state): an I or S command with P=1 gets DM with F=1, any other frame is dropped; only SABM
opens a link. Mock-up form only (the frames are made by hand, tests/tools/ax25_mock_peer.py).
"""
import time
import unittest

from cli_states_harness import PairCase, BOX_CALL, NODE_CALL, T


class LateFrame(PairCase):
    USERS = {'MD1TLA': {}, 'MD1TLB': {}, 'MD1TLC': {}, 'MD1TLD': {}}
    FORM = 'mock'

    def _ended(self, call, dest=NODE_CALL, by_server=False):
        s = self.pair.connect(call, dest)
        if by_server:
            s.send('Q')
            self.assertTrue(s.wait_gone(), 'the server did not end the link')
        else:
            s.disc()
        self.assertTrue(self.pair.srv_gone(call), self.pair.srv_clis())
        return s.link.lk

    def _no_channel(self, call, secs=3.0):
        """ no connection of call at S within secs (polled) """
        end = time.monotonic() + secs
        while time.monotonic() < end:
            got = [c for c in self.pair.srv_clis() if call in (c['dest'].split('-')[0], c['own'].split('-')[0])]
            if got:
                return got
            time.sleep(0.05)
        return []

    def test_i_frame_poll_after_user_disc(self):
        lk = self._ended('MD1TLA')
        at = time.monotonic()
        lk.raw(0x10, True, bytes([0xF0]) + b'late text\r')        # I N(S)=0 N(R)=0 P=1
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late I frame: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLA'), [])

    def test_i_frame_no_poll_after_user_disc(self):
        lk = self._ended('MD1TLB')
        lk.raw(0x02, True, bytes([0xF0]) + b'late text\r')        # I N(S)=1 N(R)=0 P=0
        self.assertEqual(self._no_channel('MD1TLB'), [])

    def test_rr_poll_after_user_disc(self):
        lk = self._ended('MD1TLC')
        at = time.monotonic()
        lk.raw(0x11, True)                                         # RR N(R)=0 P=1
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late RR: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLC'), [])

    def test_i_frame_after_server_end(self):
        lk = self._ended('MD1TLD', BOX_CALL, by_server=True)
        at = time.monotonic()
        lk.raw(0x10, True, bytes([0xF0]) + b'late text\r')
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late I frame: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLD'), [])


if __name__ == '__main__':
    unittest.main()
