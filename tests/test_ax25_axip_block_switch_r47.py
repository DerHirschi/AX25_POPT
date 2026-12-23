"""
R47 (Testwache R46-J1, KOORDINATION>AX25-72): the AXIP block and its switch parm_axip_watch_block.

No block state is built while the switch is off. Turning it off ends a block at once (INFO, security event end);
turning it on starts clean: a block needs the full parm_axip_block_after from then and FAILS_NEEDED new confirmed
failed attempts, and it is announced (WARNING, event start). Before, a block built while off dropped frames at once
after the switch was turned on, without WARNING and event, and an old block went on silently after off/on.
The first two tests come from DEV-Testwache (berichte/tests_r46/test_proto_axip_block_switch_r46.py).
Clock of its own; addresses RFC 5737, calls invented (MD<n>xxx).
"""
import logging
import unittest

from ax25.ax25_ports import axip_watch as aw
from test_ax25_axip_block_r46 import _BlockBase
from test_ax25_axip_watch_p44 import PEER, CALL


class TestSwitchOnLater(_BlockBase):
    def setUp(self):
        super().setUp()
        self.events = []
        self.w._on_block = lambda ip, calls, what, dropped: self.events.append(what)

    def _c_long_enough_with_switch_off(self):
        self.block = False
        self.closed()
        self.hold(self.w.block_after_s + 60)                # C long enough, but the switch is off: no block announced
        self.assertEqual(self.events, [])

    def _blocks_again(self):
        """ new confirmed failed attempts and the full time from now: blocked, announced """
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True, linked=True)
        self.hold(self.w.block_after_s + 60)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))

    # --- Testwache R46-J1
    def test_switch_on_later_drops_nothing_unannounced(self):
        """ switch turned on after C ran long enough while off: either the block starts now with WARNING and event,
            or no frame is dropped """
        self._c_long_enough_with_switch_off()
        self.block = True
        self.at(aw.BLOCK_ANSWER_S + 10)                     # a connect attempt, nothing from the peer for 40 s
        allowed = self.w.tx_allowed(PEER)
        if not allowed:
            self.assertIn('start', self.events, 'frames dropped by a block that was never announced '
                                                '(no WARNING, no security event start)')

    def test_switch_off_then_on_again_no_silent_resume(self):
        """ the spec: turning the switch off ends a block at once; on again, a new block needs the full time """
        self.block = True
        self.blocked()
        self.block = False
        self.at(5)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.block = True                                   # on again a minute later
        self.at(aw.BLOCK_ANSWER_S + 10)
        allowed = self.w.tx_allowed(PEER)
        if not allowed:
            self.assertGreaterEqual(self.events.count('start'), 2,
                                    'block resumed after off/on without a new start (WARNING, event)')

    # --- strict
    def test_no_block_state_while_off(self):
        self._c_long_enough_with_switch_off()
        self.assertIsNone(self.w._peers[PEER[0]].block_until)
        self.assertFalse(self.w._peers[PEER[0]].block_used)

    def test_switch_on_later_sends_then_blocks_announced_after_the_full_time(self):
        self._c_long_enough_with_switch_off()
        self.block = True
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertFalse(self.w.unreachable(ip=PEER[0]))
        self.hold(self.w.block_after_s - 120)               # old failed attempts do not count: still no block
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self._blocks_again()
        self.assertEqual(self.events, ['start'])
        self.assertEqual(len([w for w in self.warnings() if 'parm_axip_watch_block' in w]), 1)

    def test_switch_off_ends_the_block_with_info_and_event(self):
        self.block = True
        self.blocked()
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))
        self.block = False
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertEqual(self.events, ['start', 'end'])
        infos = [line for line in self.log.lines(logging.INFO) if 'switch' in line or 'off' in line]
        self.assertTrue(any('block lifted' in line and '1 frames dropped' in line for line in infos), infos)

    def test_off_on_needs_a_new_block_with_a_new_start(self):
        self.block = True
        self.blocked()
        self.block = False
        self.at(5)
        self.block = True
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertFalse(self.w.unreachable(ip=PEER[0]))
        self._blocks_again()
        self.assertEqual(self.events, ['start', 'end', 'start'])

    def test_switch_on_from_the_start_blocks_as_before(self):
        """ the first look at the switch is no turning on: a block from the start works as before """
        self.block = True
        self.blocked()
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))
        self.assertEqual(self.events, ['start'])
        self.assertIn(CALL, self.w._peers[PEER[0]].calls)


if __name__ == '__main__':
    unittest.main()
