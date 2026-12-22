"""
PLAN_PROTOKOLL P1: SABME (connect request for EAX.25, modulo 128) in a free state is answered with DM.
Since P3c only with the port key parm_eax_mode = 'off'; the default ('accept') answers UA and runs the
link modulo 128 (tests at the end).

PoPT does not do modulo 128 yet. AX.25 2.2 4.3.3.2: "If the TNC is not capable of accepting a SABME
command, it responds with a DM frame." Before, PoPT did not answer at all, so a caller that tries
v2.2 first (Dire Wolf, Linux, TNN with EAX) repeated SABME until its own fallback. The strict 2.2
SDL treats DM in "Awaiting v2.2 Connection" as a refusal; Dire Wolf and Linux fall back to SABM on
DM with F=1 (PoPT always sends F=1), a spec-strict peer would give up. Frames are real
bytes (address field AX.25 2.2 3.12; SABME 0x6F/0x7F, SABM 0x3F, DM 0x1F, UA 0x73).
"""
import unittest

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame


def addr(call: str, ssid=0, c=False, last=False) -> bytes:
    """ One address field: six shifted ASCII chars, then the SSID octet CRRSSIDx (both R bits 1) """
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + \
        bytes([(0x80 if c else 0) | 0x60 | (ssid << 1) | (1 if last else 0)])


class TestSabmeAnsweredWithDM(unittest.TestCase):

    eax_mode = 'off'

    def _answer(self, ctl: int):
        from tests.test_ax25_l2_two_station_sim import Sim, SimConn
        with Sim(with_b=False):
            conn = SimConn('MD2BBB', 'MD1AAA', incoming=True)      # like AX25Conn(rx=True): state S1
            conn._port_cfg['parm_eax_mode'] = self.eax_mode
            conn.set_T1()
            conn.set_T3()
            raw = addr('MD2BBB', 0, c=True) + addr('MD1AAA', 0, c=False, last=True) + bytes([ctl])
            frame = AX25Frame()
            frame.decode_ax25frame(raw)
            conn.handle_rx(frame)
            out = []
            for f in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send):
                f.encode_ax25frame()
                out.append(bytes(f.data_bytes))
            return conn, out

    def test_sabme_poll_gets_dm_final(self):
        conn, out = self._answer(0x7F)          # SABME, P=1
        self.assertEqual(len(out), 1)
        dm = out[0]
        self.assertEqual(dm[14], 0x1F)          # DM, F=1
        self.assertEqual(dm[:7], addr('MD1AAA', 0, c=False))       # back to the caller, response
        self.assertEqual(dm[7:14], addr('MD2BBB', 0, c=True, last=True))
        self.assertNotIn('insert', conn.events)
        self.assertNotIn('accept', conn.events)
        self.assertIn('end', conn.events)
        self.assertEqual(conn.l3_state_id, 1)

    def test_sabme_without_poll_gets_dm(self):
        _conn, out = self._answer(0x6F)         # SABME, P=0
        self.assertEqual([o[14] for o in out], [0x1F])

    def test_sabm_still_accepted(self):
        conn, out = self._answer(0x3F)          # SABM, P=1 -> UA, connection
        self.assertEqual([o[14] for o in out], [0x73])
        self.assertIn('accept', conn.events)
        self.assertEqual(conn.l3_state_id, 5)


class TestSabmeAccepted(TestSabmeAnsweredWithDM):
    """ P3c: default eax_mode 'accept' (N14 'annehmen') """
    eax_mode = 'accept'

    def test_sabme_poll_gets_dm_final(self):
        conn, out = self._answer(0x7F)          # SABME, P=1 -> UA, link modulo 128
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][14], 0x73)      # UA, F=1
        self.assertEqual(out[0][13] & 0x40, 0)  # source SSID bit 0x40 cleared: frame of a mod-128 link
        self.assertEqual(conn.events[:2], ['insert', 'accept'])
        self.assertEqual((conn.l3_state_id, conn.modulo, conn.parm_MaxFrame), (5, 128, 32))

    def test_sabme_without_poll_gets_dm(self):
        conn, out = self._answer(0x6F)          # SABME, P=0 -> UA too, F = P = 0 (R41, AX.25 2.2 6.3.1)
        self.assertEqual([o[14] for o in out], [0x63])
        self.assertEqual(conn.modulo, 128)

    def test_sabm_still_accepted(self):
        conn, out = self._answer(0x3F)
        self.assertEqual([o[14] for o in out], [0x73])
        self.assertEqual((conn.modulo, conn.parm_MaxFrame), (8, 3))


if __name__ == '__main__':
    unittest.main()
