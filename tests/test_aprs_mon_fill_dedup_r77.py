"""
R77 follow-up (KOORDINATION): a packet that comes while the opening fill still loads the RX buffer page by page is
shown at once - and stands in a later page of the buffer as well. It must appear once only (packet table, the
window's buffer copy). Harness of test_tw_load_tk2_p147 (map and chat fakes, facade AprsUiClient). Calls MD<n>xxx.
"""
import os
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

import tw_bloat_p147 as bl
from test_tw_load_tk2_p147 import AprsMonitorWindowTimes, _AisWin
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class FillDedup(AprsMonitorWindowTimes):
    def test_aprs_monitor_window(self):
        pass                            # the load test runs in its own module

    def test_live_packet_during_fill_once(self):
        from cfg.constant import APRS_MAX_BUFFER
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        ais = _AisWin(nodes=10, objects=0, msgs=0, buffer=APRS_MAX_BUFFER - 10)
        client = AprsUiClient(aprs_core(ais), slow_jobs=True)
        rw = aprs_gui(client, main_win=self.root, text_size=10,
                      guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {}, get_aprs_icon_tab_24=lambda: {}),
                      add_win_gc=lambda w: None, add_thread_gc=lambda t: None)
        mon = AISmonitor(rw)
        try:
            self.assertIsNotNone(mon._rx_next, 'the fill is still under way after the first page')
            live = dict(bl.aprs_packet(0), **{'from': 'MD9LIV', 'raw': 'MD9LIV>APRS:>live during the fill'})
            ais.ais_rx_buff.append(live)        # the core keeps it in its buffer (a later page) ...
            mon.pack_to_mon(dict(live))         # ... and the window gets it as a new packet
            self.step = 0.0
            end = time.perf_counter() + 30
            while (mon._rx_next is not None or mon._tasker_q_init or mon._tasker_q_prio) and \
                    time.perf_counter() < end:
                self.drain(mon, client, rw)
            self.assertIsNone(mon._rx_next)
            froms = mon._tables['packets'].column_values('from')
            self.assertEqual(froms.count('MD9LIV'), 1, 'shown twice')
            self.assertEqual(sum(1 for p in mon._rx_local if p.get('from') == 'MD9LIV'), 1)
        finally:
            mon.destroy_win()
            tk.Toplevel.destroy(mon)


if __name__ == '__main__':
    unittest.main()
