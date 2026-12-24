"""
    CORE>APRS-4: the APRS tables have an upper limit (soak: the node table grew without end).
    Node table: aprs_node_max (default 20000, 1000-200000), longest unheard go first, own calls stay.
    IGate status table, tracer traces and alarm history: fixed limits.
"""
import unittest
from collections import OrderedDict
from datetime import datetime

from tests.aprs_fakes import CfgStore, ais_cfg, aprs_cfg_patch, make_aprs_main


def _pos(call):
    return {'from': call, 'to': 'APRS', 'format': 'uncompressed', 'latitude': 50.0, 'longitude': 8.0,
            'symbol_table': '/', 'symbol': '>', 'path': [], 'raw': f'{call}>APRS:!5000.00N/00800.00E>',
            'port_id': '0', 'rx_time': datetime.now()}


class TestNodeLimit(unittest.TestCase):
    def test_defaults_and_clamp(self):
        from ax25aprs.aprs_runtime import node_limits_from_text
        from cfg.default_config import getNew_APRS_ais_cfg
        self.assertEqual(getNew_APRS_ais_cfg()['aprs_node_max'], 20000)
        self.assertEqual(node_limits_from_text('30', '5')[0], {'aprs_node_keep_days': 30, 'aprs_node_max': 1000})
        values, bad = node_limits_from_text('x', '999999')
        self.assertEqual(values, {'aprs_node_keep_days': 30, 'aprs_node_max': 200000})
        self.assertEqual(bad, ['aprs_node_keep_days'])

    def test_trim_oldest_keep_own(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg(aprs_node_max=1000))):
            aprs, _handler = make_aprs_main()
            tab = aprs._aprs_node_tab
            tab.node_tab_process_rx(_pos('MD9DIG'))         # own call, heard first = oldest
            for n in range(1100):
                tab.node_tab_process_rx(_pos(f'MD1A{n:04d}'))
            nodes = tab.get_node_tab()
            self.assertEqual(len(nodes), 1000)
            self.assertIn('MD9DIG', nodes)                  # own call stays
            self.assertIn('MD1A1099', nodes)                # newest stays
            self.assertNotIn('MD1A0000', nodes)             # longest unheard went first
            aprs.set_node_limit(1000)
            self.assertEqual(len(tab.get_node_tab()), 1000)

    def test_lower_limit_trims_at_once(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg(aprs_node_max=5000))):
            aprs, _handler = make_aprs_main()
            for n in range(1500):
                aprs._aprs_node_tab.node_tab_process_rx(_pos(f'MD2B{n:04d}'))
            aprs.set_node_limit(1000)
            self.assertEqual(len(aprs._aprs_node_tab.get_node_tab()), 1000)


class TestMonitorTab(unittest.TestCase):
    def test_tab_sets_node_limit_without_reinit(self):
        import tkinter as tk
        from types import SimpleNamespace
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Monitor import APRSmonitorSettings
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        cfg, limits = {}, []
        ais = SimpleNamespace(telemetry=None, set_node_limit=limits.append)
        win = SimpleNamespace(get_aprs_cfg=lambda: cfg,
                              popt_main_gui=SimpleNamespace(get_AIS_mainGUI=lambda: ais))
        tab = APRSmonitorSettings(root, win)
        self.assertEqual((tab.keep_var.get(), tab.node_max_var.get()), ('30', '20000'))
        self.assertFalse(tab.save_config())
        self.assertEqual((cfg, limits), ({}, []))                       # unchanged: nothing written
        tab.node_max_var.set('500')                                      # below the range: 1000
        self.assertFalse(tab.save_config())                              # never a reinit (beacons)
        self.assertEqual(cfg, {'aprs_node_keep_days': 30, 'aprs_node_max': 1000})
        # Fern-GUI S2 order 5: the table is trimmed by aprs.settings_save (tests/test_aprs_s2_settings.py)
        self.assertEqual(limits, [])
        self.assertEqual(tab.node_max_var.get(), '1000')


class TestOtherTables(unittest.TestCase):
    def test_igate_table(self):
        from ax25aprs import aprs_node_tab as nt
        with aprs_cfg_patch():
            aprs, _handler = make_aprs_main()
            tab = aprs._aprs_node_tab
            for n in range(nt.APRS_MAX_IGATE_TAB + 20):
                tab._process_igate_status({'from': f'MD3C{n:04d}', 'raw': f'MD3C{n:04d}>APRS:<IGATE,MSG_CNT=1',
                                           'rx_time': datetime.now()})
            self.assertEqual(len(tab._igates_tab), nt.APRS_MAX_IGATE_TAB)
            self.assertIn(f'MD3C{nt.APRS_MAX_IGATE_TAB + 19:04d}', tab._igates_tab)

    def test_tracer_tables(self):
        from ax25aprs import aprs_tracer as tr
        tab = OrderedDict((str(n), n) for n in range(tr.TRACER_MAX_TRACES + 5))
        tr._drop_oldest(tab, tr.TRACER_MAX_TRACES)
        self.assertEqual(len(tab), tr.TRACER_MAX_TRACES)
        self.assertEqual(next(iter(tab)), '5')
        self.assertLess(tr.TRACER_MAX_TRACES, tr.TRACER_MAX_ALARM_HIST)


if __name__ == '__main__':
    unittest.main()
