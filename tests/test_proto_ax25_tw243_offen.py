"""TW-243 (blind): AX.25 points the coordination has not decided yet - noted, not run in the full suite.

Each test carries the expectation of the norm (AX.25 2.2, 1998; TNN 1.79mh05 state tables where named) and is
skipped unless POPT_TW243_OFFEN (or POPT_FUNK_TW243_OFFEN, for suite.sh) is set (reason: undecided,
coordination). Run them with POPT_FUNK_TW243_OFFEN=1 suite.sh -v tests.test_proto_ax25_tw243_offen.
- DM answers with F = P (2.2 4.3.3.? / SDL: "DM F=P"), audit 3; PoPT sends F = 1 always (tests/test_ax25_sabme_dm).
- DISC while we call (S2, 2.2 "awaiting connection"): DM with F = P and the call ends, audit 7.
- TEST command: TEST response with the same information field, F = P (2.2 4.3.3.8), audit 6.
- UI command with P: an answer with F = 1 (2.2 SDL: connected -> RR/RNR F=1, disconnected -> DM F=1), audit 8.
- S16 T1/T3: the new state. The TNN table (A3) says S11; both stations are still busy and A waits for the final,
  which is S13 (as S10 T1 -> S13). Question to the coordination: S11 (table as printed) or S13?
Calls MD<n>xxx.
"""
import os
import unittest

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.test_ax25_l2_two_station_sim import Sim, SimConn
from tests.test_proto_ax25_tw243_rej_busy import _Base as _RejBase
from tests.tw243_ax25_helpers import TapLink, raw_frame, decode

# POPT_FUNK_TW243_OFFEN: the same switch for runs on the test hosts (suite.sh passes only POPT_FUNK_* there)
OFFEN = unittest.skipUnless(os.environ.get('POPT_TW243_OFFEN') or os.environ.get('POPT_FUNK_TW243_OFFEN'),
                            'undecided (coordination)')


def _free_station_answer(raw, eax_mode='off'):
    """ a free station (S1, like AX25Conn(rx=True)) gets one frame; its answers as [dict] """
    with Sim(with_b=False):
        conn = SimConn('MD1AAA', 'MD2BBB', incoming=True)
        conn._port_cfg['parm_eax_mode'] = eax_mode
        conn.set_T1()
        conn.set_T3()
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        conn.handle_rx(frame)
        out = []
        for f in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send):
            f.encode_ax25frame()
            out.append(decode(bytes(f.data_bytes)))
        return out


@OFFEN
class TestDmFinalIsPoll(unittest.TestCase):
    def test_sabme_without_p_gets_dm_f0(self):
        out = _free_station_answer(raw_frame('SABME', pf=False, cmd=True))
        self.assertEqual([(c['flag'], c['pf']) for c in out], [('DM', False)])

    def test_sabme_with_p_gets_dm_f1(self):
        out = _free_station_answer(raw_frame('SABME', pf=True, cmd=True))
        self.assertEqual([(c['flag'], c['pf']) for c in out], [('DM', True)])


@OFFEN
class TestDiscWhileCalling(unittest.TestCase):
    def test_disc_in_s2_gets_dm_and_ends_the_call(self):
        for pf in (True, False):
            with self.subTest(p=pf):
                link = TapLink(axip=False, baud=1200)
                try:
                    self.assertTrue(link.until(lambda: 'SABM' in link.kinds(), 5))
                    m = link.mark()
                    link.send('DISC', pf=pf)
                    self.assertTrue(link.until(lambda: 'DM' in link.kinds(m), 3), link.kinds(m))
                    dm = [c for _t, c in link.sent(m) if c['ctl_flag'] == 'DM'][0]
                    self.assertEqual(dm['ctl_pf'], pf)
                    link.run(link.t1 * 3)
                    self.assertNotIn('SABM', link.kinds(m))
                    self.assertTrue(link.ended())
                finally:
                    link.close()


@OFFEN
class TestTestCommand(unittest.TestCase):
    def test_test_answered_with_same_info(self):
        link = TapLink(axip=True, baud=1200)
        try:
            link.connect()
            m = link.rmark()
            link.send_raw(raw_frame('TEST', pf=True, cmd=True, payload=b'MD2BBB test 123'))
            link.run(2)
            tests = [c for _t, c in link.rsent(m) if c['flag'] == 'TEST']
            self.assertTrue(tests, [c['flag'] for _t, c in link.rsent(m)])
            self.assertEqual((tests[0]['cmd'], tests[0]['pf'], tests[0]['payload']), (False, True, b'MD2BBB test 123'))
            self.assertFalse(link.ended())
        finally:
            link.close()


@OFFEN
class TestUiWithPoll(unittest.TestCase):
    def test_connected_answers_with_final(self):
        link = TapLink(axip=True, baud=1200)
        try:
            link.connect()
            m = link.rmark()
            link.send_raw(raw_frame('UI', pf=True, cmd=True, payload=b'hello'))
            link.run(2)
            fin = [c for _t, c in link.rsent(m) if c['pf'] and not c['cmd']]
            self.assertTrue(fin and fin[0]['flag'] in ('RR', 'RNR'), [c['flag'] for _t, c in link.rsent(m)])
        finally:
            link.close()

    def test_free_station_answers_dm_f1(self):
        out = _free_station_answer(raw_frame('UI', pf=True, cmd=True, payload=b'hello'), eax_mode='accept')
        self.assertEqual([(c['flag'], c['pf'], c['cmd']) for c in out], [('DM', True, False)])


@OFFEN
class TestS16TimerState(_RejBase):
    def test_s16_t1_goes_to_s13(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s16(link)
                m = link.mark()
                self.first_poll(link, m, link.t1 * 3)
                self.assertEqual(link.a.l3_state_id, 13, link.desc)


if __name__ == '__main__':
    unittest.main()
