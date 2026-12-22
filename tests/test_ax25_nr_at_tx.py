"""
N(R) of I and S frames = V(R) when the frame goes out (AX.25 2.0 2.3.2.1.2, 2.2 4.2.4.4).

Live test TEST03 22.12. (KOORDINATION>AX25-50 probe, TNN 1.79, modulo 128): PoPT sent RR26 and in the same burst
I frames with N(R) 24, after a link reset RR2 and then I frames with N(R) 0. _send_I fills the window at once and
writes N(R) then; the port sends after T2 and its TX turn, and frames that came in meanwhile raised V(R). N(R) went
back below the RR just sent; TNN answered 'FRMR Z: invalid N(R)', after every link reset again (a reset loop,
~1 per second until the path was cut).

Now the port sets N(R) = V(R) right before encoding (AX25Port._nr_at_tx -> AX25Conn.nr_at_tx), in the normal TX
path and in the RX wait bypass. Real AX25Conn pair (tests/test_ax25_l2_two_station_sim.py), the real
AX25Port._tx_connection_buf on a port stand-in.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_l3.eax_config import eax_peers_clear
from tests.test_ax25_l2_two_station_sim import Sim, _data
from tests.log_assert import assert_no_logs


def _ctl(frame, modulo):
    """ N(R) from the encoded octets (no digis: control at offset 14) """
    raw = bytes(frame.data_bytes)
    if modulo == 128 and frame.ctl_byte.flag in ('I', 'RR', 'RNR', 'REJ'):
        return raw[15] >> 1
    return raw[14] >> 5


class TestNrAtTx(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _held_burst(self, modulo):
        """ A holds its frames (no port TX) while B's I frames come in: A's I frames were built with an older
            V(R). Returns A, the frames A's port sends now and A's V(R) """
        with Sim(maxframe=7, baud=9600) as sim:
            if modulo == 128:
                sim.a._port_cfg['parm_eax_mode'] = 'only'
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            self.assertEqual(sim.a.modulo, modulo)
            real_port_tx = sim._port_tx
            hold = {'A': True}

            def port_tx(src, conn, dst):
                if src == 'A' and hold['A']:
                    return                          # A's port has no TX turn yet
                real_port_tx(src, conn, dst)
            sim._port_tx = port_tx
            sim.a.tx_raw += _data(600, 1)
            sim.b.tx_raw += _data(600, 2)
            self.assertTrue(sim.run_until(
                lambda: any(f.ctl_byte.flag == 'I' and f.ctl_byte.nr != sim.a.vr for f in sim.a.tx_buf_2send),
                max_ticks=sim.tick + 3000))
            sent = []
            port = SimpleNamespace(connections={'x': sim.a}, port_id=0,
                                   _dama_may_send=lambda conn, buf: True, _dama_m_may_send=lambda conn, buf: True,
                                   tx=lambda frame: sent.append(frame))
            sim.a.t2 = 0
            with assert_no_logs(self, 'PoPT', level='ERROR'):
                self.assertTrue(AX25Port._tx_connection_buf(port))
            return sent, int(sim.a.vr)

    def test_modulo_128(self):
        sent, vr = self._held_burst(128)
        kinds = [f.ctl_byte.flag for f in sent]
        self.assertIn('I', kinds)
        for frame in sent:
            if frame.ctl_byte.flag in ('I', 'RR', 'RNR', 'REJ'):
                self.assertEqual(_ctl(frame, 128), vr, frame.ctl_byte.mon_str)
                self.assertEqual(frame.ctl_byte.nr, vr)

    def test_modulo_8(self):
        """ the same on a 2.0 link: an N(R) below the last RR is invalid there too (2.0 2.4.4.3) """
        sent, vr = self._held_burst(8)
        self.assertIn('I', [f.ctl_byte.flag for f in sent])
        for frame in sent:
            if frame.ctl_byte.flag in ('I', 'RR', 'RNR', 'REJ'):
                self.assertEqual(_ctl(frame, 8), vr % 8, frame.ctl_byte.mon_str)
                self.assertTrue(frame.ctl_byte.mon_str.startswith(f'{frame.ctl_byte.flag}{vr % 8}')
                                or frame.ctl_byte.flag == 'RNR', frame.ctl_byte.mon_str)

    def test_stand_in_without_vr_sends_as_built(self):
        """ test stand-ins of other modules (no V(R)): the frame goes as built, no error """
        frame = SimpleNamespace(ctl_byte=SimpleNamespace(flag='I', nr=3))
        AX25Port._nr_at_tx(SimpleNamespace(), frame)
        self.assertEqual(frame.ctl_byte.nr, 3)


if __name__ == '__main__':
    unittest.main()
