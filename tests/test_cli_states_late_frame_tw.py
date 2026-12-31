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
    USERS = {'MD1TLA': {}, 'MD1TLB': {}, 'MD1TLC': {}, 'MD1TLD': {}, 'MD1TLE': {}, 'MD1TLF': {}}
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

    def _no_channel(self, call, secs=3.0, log=True):
        """ no connection of call at S within secs (polled), and in the log of S no second channel of the call
        (a channel of a few ms shows there only: '*** Disconnected fm <call>' once, of the real link) """
        end = time.monotonic() + secs
        n_log = None
        while time.monotonic() < end:
            got = [c for c in self.pair.srv_clis() if call in (c['dest'].split('-')[0], c['own'].split('-')[0])]
            if got:
                return got
            time.sleep(0.05)
        if not log:
            return []
        n_log = self.pair.s.log().count('Disconnected fm %s ' % call) + self.pair.s.log().count('Disconnected to %s ' % call)
        if n_log > 1:
            return ['%d channel ends of %s in the log of S' % (n_log, call)]
        return []

    @unittest.expectedFailure   # KNOWN GCV-54 (B207-5): a late frame opens a channel on CH 0
    def test_i_frame_poll_after_user_disc(self):
        lk = self._ended('MD1TLA')
        at = time.monotonic()
        lk.raw(0x10, True, bytes([0xF0]) + b'late text\r')        # I N(S)=0 N(R)=0 P=1
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late I frame: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLA'), [])

    @unittest.expectedFailure   # KNOWN GCV-54 (B207-5): a late frame opens a channel on CH 0
    def test_i_frame_no_poll_after_user_disc(self):
        lk = self._ended('MD1TLB')
        lk.raw(0x02, True, bytes([0xF0]) + b'late text\r')        # I N(S)=1 N(R)=0 P=0
        self.assertEqual(self._no_channel('MD1TLB'), [])

    @unittest.expectedFailure   # KNOWN GCV-54 (B207-5): a late frame opens a channel on CH 0
    def test_rr_poll_after_user_disc(self):
        lk = self._ended('MD1TLC')
        at = time.monotonic()
        lk.raw(0x11, True)                                         # RR N(R)=0 P=1
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late RR: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLC'), [])

    @unittest.expectedFailure   # KNOWN GCV-54 (B207-5): a late frame opens a channel on CH 0
    def test_disc_after_user_disc(self):
        """ a repeated DISC (the UA was lost): DM, no channel """
        lk = self._ended('MD1TLE')
        at = time.monotonic()
        lk.raw(0x53, True)                                         # DISC P=1
        self.assertTrue(lk.wait_event('DM', at, T) or lk.wait_event('UA', at, 1), 'no answer: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLE'), [])

    def test_burst_while_disc_in_flight(self):
        """ the user sends DISC while the server still sends a long answer; I frames of the user in flight right
        behind the DISC (as with a delay on the way) - one channel end only, no new channel """
        s = self.pair.connect('MD1TLF', NODE_CALL)
        lk = s.link.lk
        s.send('HELP ALL')
        s.expect(r'Help|HELP')
        with lk.cv:
            lk.state = 'disc'
            lk._tx(0x53, True)                                     # DISC P=1
            for ns in range(3):
                lk._tx((lk.vr << 5) | ((lk.vs + ns) % 8) << 1, True, bytes([0xF0]) + b'in flight\r')
            lk.t1_at = time.monotonic() + lk.t1
        lk.cv.acquire()
        lk.cv.wait_for(lambda: lk.state == 'closed', T)
        lk.cv.release()
        self.assertTrue(self.pair.srv_gone('MD1TLF'), self.pair.srv_clis())
        # whether the I frames come before or after the DISC is handled is a race: after it, it is GCV-54 (the
        # tests above); here only: no channel stays
        self.assertEqual(self._no_channel('MD1TLF', log=False), [])

    @unittest.expectedFailure   # KNOWN GCV-54 (B207-5): a late frame opens a channel on CH 0
    def test_i_frame_after_server_end(self):
        lk = self._ended('MD1TLD', BOX_CALL, by_server=True)
        at = time.monotonic()
        lk.raw(0x10, True, bytes([0xF0]) + b'late text\r')
        self.assertTrue(lk.wait_event('DM', at, T), 'no DM to the late I frame: %r' % lk.events)
        self.assertEqual(self._no_channel('MD1TLD'), [])


if __name__ == '__main__':
    unittest.main()
