"""
TESTBBS>AX25-12 (R37, FBB on TEST03): the peer sends DISC, PoPT answered UA and right after that an own DISC.

AX.25 2.2: DISC in the connected state is answered with UA and the link is down; a disconnect request of the
upper layer while the link is down sends no frame. TNN does the same. PoPT's path: _rx_DISC -> UA, state 1 ->
end_connection() ends the BBS forward session -> its end calls conn_disco() -> state 1 went to state 4, which
sent DISC. Now conn_disco() in state 1 sends nothing.

Real AX25Port and AX25Conn of node D (tests/node_e2e_sim.py, mode 'node': A connects to D's station); what D
sends is decoded from the channel.
"""
import unittest

from node_e2e_sim import NodeSim, STATION
from portgroup_sim import decode


class _FwdEnd:
    """ BBS forward session stand-in: its end disconnects the link (bbs_fwd_connection._cleanup_and_disco) """

    def __init__(self, conn):
        self.conn = conn
        self.ended = 0

    def connection_cron(self):
        pass

    def connection_rx(self, data):
        pass

    def end_conn(self):
        self.ended += 1
        self.conn.bbs_connection = None
        self.conn.conn_disco()


class TestDiscOnlyUA(unittest.TestCase):
    def _up(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.d_conns(), max_s=60))
        sim.run_for(5)
        self.sent = []
        for port in sim.ports.values():
            old = port.tx_out
            port.tx_out = lambda fr, ch=0, old=old: (self.sent.append(decode(bytes(fr.data_bytes))), old(fr, ch))
        conn, = sim.d_conns()
        return conn

    def _d_ctl(self):
        return [fr.ctl_byte.flag for fr in self.sent if fr.from_call.call_str == STATION]

    def _peer_disc(self, sim):
        sim.a.conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=120),
                        f'left on D: {[(c.uid, c.l3_state_id) for c in sim.d_conns()]}')
        sim.run_for(30)

    def test_peer_disc_with_bbs_forward_session(self):
        with NodeSim(mode='node') as sim:
            conn = self._up(sim)
            fwd = _FwdEnd(conn)
            conn.bbs_connection = fwd
            self._peer_disc(sim)
            self.assertEqual(fwd.ended, 1)
            self.assertEqual(self._d_ctl(), ['UA'])
            self.assertEqual(sim.manager.get_all_connections(), {})
            self.assertEqual(sim.errors.lines, [])

    def test_disconnect_request_after_the_peer_disc(self):
        """ e.g. GUI or CLI: conn_disco() twice (hard) while the UA is not out yet """
        with NodeSim(mode='node') as sim:
            conn = self._up(sim)
            orig = conn.end_connection

            def end_connection(reconn=True):
                orig(reconn)
                conn.conn_disco()
                conn.conn_disco()
            conn.end_connection = end_connection
            self._peer_disc(sim)
            self.assertEqual(self._d_ctl(), ['UA'])
            self.assertEqual(sim.errors.lines, [])

    def test_own_disconnect_still_sends_disc(self):
        with NodeSim(mode='node') as sim:
            conn = self._up(sim)
            conn.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=120))
            self.assertEqual(self._d_ctl()[:1], ['DISC'])
            self.assertNotIn('UA', self._d_ctl())


if __name__ == '__main__':
    unittest.main()
