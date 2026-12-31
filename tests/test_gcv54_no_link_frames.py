"""
GCV-54 (TESTWACHE>KOORDINATION-482, KOORDINATION>CORE-286): a frame of no link never builds a connection at the
PoPT server. AX.25 2.0/2.2, disconnected state: DISC and an I or S command with P=1 get DM F=1, everything else is
dropped; only SABM/SABME open a link (XID keeps its answer before a link, B5). The cases of the finding are in
tests/test_cli_states_late_frame_tw.py (KNOWN marks removed); here the counter-checks around them:
- a connect of the same pair right after a late frame works as usual (before: 'Same UID', SSID -1);
- an S frame without P and a late response (UA/DM) get no answer and open nothing;
- a normal connect, data and end of the same call before and after, unchanged.
Mock-up form (frames made by hand, tests/tools/ax25_mock_peer.py).
"""
import time
import unittest

from cli_states_harness import PairCase, NODE_CALL, T
import test_cli_states_late_frame_tw as late    # the module, not the class: its tests must not run here twice


class NoLinkFrames(PairCase):
    USERS = {'MD1TNA': {}, 'MD1TNB': {}, 'MD1TNC': {}, 'MD1TND': {}}
    FORM = 'mock'
    _ended = late.LateFrame._ended
    _no_channel = late.LateFrame._no_channel

    def test_connect_again_after_a_late_frame(self):
        lk = self._ended('MD1TNA')
        at = time.monotonic()
        lk.raw(0x10, True, bytes([0xF0]) + b'late text\r')        # I P=1 of the ended link
        self.assertTrue(lk.wait_event('DM', at, T), lk.events)
        s = self.pair.connect('MD1TNA', NODE_CALL)
        self.assertRegex(s.cmd('OP 5'), 'OP : ')
        got = [c for c in self.pair.srv_clis() if 'MD1TNA' in (c['dest'].split('-')[0], c['own'].split('-')[0])]
        self.assertEqual(len(got), 1, got)
        self.assertNotIn('-1', got[0]['dest'] + got[0]['own'], got)
        self.assertNotIn('Same UID', self.pair.s.log())
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TNA'))

    def test_rr_without_poll_dropped(self):
        lk = self._ended('MD1TNB')
        at = time.monotonic()
        lk.raw(0x01, True)                                         # RR N(R)=0 P=0
        self.assertFalse(lk.wait_event('DM', at, 1.5), lk.events)
        self.assertEqual(self._no_channel('MD1TNB'), [])

    def test_late_response_dropped(self):
        lk = self._ended('MD1TNC')
        at = time.monotonic()
        lk.raw(0x73, False)                                        # UA F=1 (a response)
        lk.raw(0x1F, False)                                        # DM F=1
        self.assertFalse(lk.wait_event('DM', at, 1.5), lk.events)
        self.assertEqual(self._no_channel('MD1TNC'), [])

    def test_normal_link_twice(self):
        """ counter-check: SABM still opens a link, data flows, the end is one end - twice in a row """
        for _n in range(2):
            s = self.pair.connect('MD1TND', NODE_CALL)
            self.assertRegex(s.cmd('OP 5'), 'OP : ')
            s.disc()
            self.assertTrue(self.pair.srv_gone('MD1TND'))
        self.assertEqual(self.pair.s.log().count('Disconnected fm MD1TND '), 2)


if __name__ == '__main__':
    unittest.main()
