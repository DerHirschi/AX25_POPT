"""
KOORDINATION>CORE-337 DG83-7 (decided), doc/protokolle/digipeater.md 5.2: our APRS digi call as the next unrepeated
path element is repeated by the APRS digi (explicitly addressed). When the L2 digi is active for the same call, the
frame goes out only once: the APRS digi's copy, never both.
- aprs_ax25frame_rx tells the port whether the APRS digi repeated the frame (True / None);
- the port's receive path leaves a UI the APRS digi repeated to nobody else (real AX25Port, tests/digi_sim.py).
Bank and fakes only. Calls MD<n>xxx.
"""
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from digi_sim import CALL_A, DIGI, DigiSim
from portgroup_sim import decode
from tw_digi_helpers import ctl_u, raw_frame

ME = f'{DIGI}-1'


class TestAprsTellsThePort(unittest.TestCase):

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[])))
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]
        self.me = self.main._digi._mycall

    def test_explicit_own_call_repeated_and_reported(self):
        self.assertIs(self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APRS', [self.me], '>one')), True)
        self.assertEqual([s['add_str'] for s in self.port.sent], [f'APRS {self.me}*'])

    def test_not_repeated_reported_as_none(self):
        self.assertIsNone(self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APRS', ['MD4XYZ', 'WIDE2-2'], '>two')))
        self.assertEqual(self.port.sent, [])


class TestOneCopyOnly(unittest.TestCase):
    """ the L2 digi of the same call is active: a UI via our call goes out once """

    def _sent(self, aprs_repeats):
        with DigiSim(a_connects=False) as sim:
            port = sim.ports[sim.mh_port]
            aprs = []

            def ui_handler(ax25_frame):
                aprs.append(ax25_frame)
                return aprs_repeats         # True: the APRS digi sent its copy
            port._rx_UI_handler = ui_handler
            sent = []
            for p in sim.ports.values():
                p.tx_out = lambda fr, ch=0: sent.append(bytes(fr.data_bytes))
            port.rx_handler(decode(raw_frame(CALL_A, 'APRS', [ME], (), ctl_u('UI', pf=False), 0xF0, b'>hi')))
            sim.run_for(10)
            self.assertEqual(len(aprs), 1)
            return sent

    def test_aprs_copy_only(self):
        self.assertEqual(self._sent(True), [])

    def test_l2_digi_when_aprs_does_not_repeat(self):
        self.assertEqual(len(self._sent(False)), 1)


if __name__ == '__main__':
    unittest.main()
