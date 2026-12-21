"""
DEV-Logs LOGS>AX25-6 (log check R25, F1-F3): lines of the digi that come with every frame of a caller while the
config is wrong (no sending port for the digi SSID) or that foreign stations can cause, at most once a minute per
digi and port. The counters go on counting.
"""
import logging
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Digi
from cfg import log_helpers
from digi_sim import DigiSim, SimConn, CALL_A, CALL_C


def _lines(log, level, text):
    return [c for c in log.log.call_args_list if c.args[0] == level and text in c.args[1]]


class TestDigiLogThrottle(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()),
                   mock.patch.object(ax25Digi, 'logger')]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.log = ax25Digi.logger

    def test_sabm_without_sending_port_logged_once(self):
        with DigiSim(digi_ssid=0) as sim:          # SSID 0, rule 'ssid': port 0 does not exist
            sim.run_for(30)
            for _ in range(2):                      # A gets DM and tries again
                sim.a = SimConn(CALL_A, CALL_C, incoming=False, **sim.conn_kw)
                sim.a.via_calls = [sim.digi_call]
                sim.run_for(30)
            frames = sim.ports[1].digi_snapshot()['frames']
        self.assertEqual(frames['no_port'], 3)
        self.assertEqual(len(_lines(self.log, logging.ERROR, 'no onward link')), 1)
        self.assertEqual(len(_lines(self.log, logging.INFO, 'failed (no sending port')), 1)

    def test_ui_without_sending_port_logged_once(self):
        with DigiSim(digi_ssid=0, a_connects=False) as sim:
            for _ in range(3):
                sim.send_from_a('UI')
                sim.run_for(5)
            frames = sim.ports[1].digi_snapshot()['frames']
        self.assertEqual(frames['no_port'], 3)
        self.assertEqual(len(_lines(self.log, logging.WARNING, 'UI: no sending port')), 1)


if __name__ == '__main__':
    unittest.main()
