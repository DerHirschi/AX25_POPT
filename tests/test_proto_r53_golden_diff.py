"""
DEV-Testwache R53: the golden snapshot of the L2 state machine (tests/ax25_l3_state_tab_golden.json) against
doc/protokolle/AX25_PEER_RESET.md. R53 changed exactly the 192 entries 'S05..S16 a|b rx SABM|SABME pf=* cmd=*'
(12 states x 2 variants x 8): 'peer_reset_loop' was inserted right before 'link_reset_by_peer', nothing else
(checked against ai-dev d74c2501d by the Testwache: git diff, compared per key with json; unchanged from
cd0834d2d to 85d0e724d - bundle limit and DAMA slave are not in the snapshot, its connection records the calls).
Here, on the current snapshot:
- 'peer_reset_loop' appears in those 192 entries and nowhere else, always right before link_reset_by_peer
  (spec 3.1: counted on every SABM/SABME in states 5-16, before the reset; spec 4: not in state 2);
- the branch the snapshot cannot show (its recording connection returns None): peer_reset_loop() True gives
  in every state 5-16 for SABM and SABME: no UA, no reset, I and S frames dropped, DISC, T1, state 4 (spec 3.5).
"""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import ax25_L3_StateTab as state_tab
from tests.test_ax25_l3_state_tab_golden import GOLDEN, NOW, RecordingConn, _frame

STATES = range(5, 17)
FLAGS = ('SABM', 'SABME')


def _changed_keys():
    return {f'S{s:02d} {v} rx {flag} pf={pf} cmd={cmd}'
            for s in STATES for v in ('a', 'b') for flag in FLAGS for pf in (0, 1) for cmd in (0, 1)}


class TestSnapshot(unittest.TestCase):

    def setUp(self):
        with open(GOLDEN, encoding='utf-8') as f:
            self.snap = json.load(f)

    def test_only_the_sabm_entries_of_states_5_to_16(self):
        keys = _changed_keys()
        self.assertEqual(len(keys), 192)
        having = {k for k, v in self.snap.items() if 'peer_reset_loop' in v}
        self.assertEqual(having, keys)

    def test_counted_before_the_reset(self):
        for key in sorted(_changed_keys()):
            parts = self.snap[key].split(' ')
            i = parts.index('peer_reset_loop')
            self.assertTrue(parts[i + 1].startswith('link_reset_by_peer('), (key, self.snap[key]))
            modulo = 128 if ' SABME ' in key else 8
            self.assertTrue(parts[i + 1].startswith(f'link_reset_by_peer({modulo},'), (key, self.snap[key]))

    def test_state_2_unchanged(self):
        """ spec 4: our own link reset (S2) is not counted """
        for key, value in self.snap.items():
            if key.startswith('S02 ') or key.startswith('S01 ') or key.startswith('S04 '):
                self.assertNotIn('peer_reset_loop', value, key)


class _GiveUp(RecordingConn):
    """ the recording connection, but peer_reset_loop() says: give up; buffers with real-looking frames """

    def __init__(self, state_id, variant):
        super().__init__(state_id, variant)
        self.tx_buf_ctl = [self._f('RR'), self._f('UA')]
        self.tx_buf_2send = [self._f('I'), self._f('RNR'), self._f('UI'), self._f('REJ'), self._f('XID')]

    @staticmethod
    def _f(flag):
        return SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag))

    def peer_reset_loop(self):
        self.calls.append(['peer_reset_loop'])
        return True


class TestGiveUpBranch(unittest.TestCase):

    def test_disc_in_every_connected_state(self):
        with mock.patch.object(state_tab, 'time', SimpleNamespace(time=lambda: NOW)):
            for state in STATES:
                for flag in FLAGS:
                    for pf in (False, True):
                        with self.subTest(state=state, flag=flag, pf=pf):
                            conn = _GiveUp(state, 'a')
                            conn.exec.state_rx_handle(_frame(flag, pf, True))
                            names = [c[0] for c in conn.calls]
                            self.assertIn('peer_reset_loop', names)
                            self.assertNotIn('link_reset_by_peer', names)
                            self.assertNotIn('send_UA', names)
                            self.assertIn('send_DISC', names)
                            self.assertIn('set_T1', names)
                            self.assertLess(names.index('send_DISC'), names.index('set_T1'))
                            self.assertEqual(conn.state, 4)
                            self.assertEqual(conn.tx_buf_ctl, [])
                            self.assertEqual([f.ctl_byte.flag for f in conn.tx_buf_2send], ['UI', 'XID'])


if __name__ == '__main__':
    unittest.main()
