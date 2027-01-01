"""AX83-6 (KOORDINATION>CORE-343): a DAMA slave with an active master may not send unasked, so a T1 expiry while it
waits for the master's poll is none - no poll of ours, no RC (n2) used up. When the master is lost, T1 counts again.

The state machine asks the connection class (AX25Conn._dama_slave_now, the port's DAMA master). Here a small stand-in
connection in S5 with frames outstanding and T1 run out.
"""
import time
import unittest

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3 import ax25_L3_StateTab as state_tab


class _Conn:
    """ the parts of AX25Conn the S5 cron reads on a T1 expiry """
    master_active = True

    def __init__(self):
        now = time.time()
        self.n2, self.parm_N2 = 0, 5
        self.t1, self.t2, self.t3 = now - 1, now - 1, now + 100
        self.tx_buf_unACK = {0: object()}
        self.polls = []
        self.l3_state_id = 5
        self.is_RNR = False

    def _dama_slave_now(self):
        return self.master_active

    def t1_hold(self):
        return False

    def send_RR(self, pf_bit=False, cmd_bit=False):
        self.polls.append(('RR', pf_bit, cmd_bit))

    def send_RNR(self, pf_bit=False, cmd_bit=False):
        self.polls.append(('RNR', pf_bit, cmd_bit))

    def set_T1(self, stop=False):
        self.t1 = 0 if stop else time.time() + 10

    def __getattr__(self, name):        # everything else the state may touch: a no-op
        return lambda *a, **k: None


class TestDamaT1Rests(unittest.TestCase):
    def _s5(self, master_active):
        conn = _Conn()
        conn.master_active = master_active
        st = state_tab.S5Ready(conn)
        st._change_state = lambda new: setattr(conn, 'l3_state_id', new)
        return conn, st

    def test_master_active_t1_rests(self):
        conn, st = self._s5(True)
        for _ in range(5):
            st.cron()
        self.assertEqual(conn.n2, 0, conn.polls)
        self.assertEqual(conn.polls, [])
        self.assertEqual(conn.l3_state_id, 5)

    def test_master_lost_t1_counts(self):
        conn, st = self._s5(False)
        st.cron()
        self.assertEqual(conn.n2, 1, conn.polls)
        self.assertEqual(conn.polls, [('RR', True, True)])
        self.assertEqual(conn.l3_state_id, 7)


if __name__ == '__main__':
    unittest.main()
