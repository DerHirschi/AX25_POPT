"""Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6), window 1: the beacon tracer tab of the MH window
(gui/guiMH/guiAPRS_be_tracer.py) reaches the core only over the facade - query aprs.tracer_rows, port_calls,
snapshot ports, commands aprs.tracer_send / aprs.tracer_active / aprs.tracer_traces_delete, config over cfg.set.
Same table, same buttons as before; nothing is sent (fake APRS core), calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from collections import deque
from datetime import datetime
from types import SimpleNamespace

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui


class TracerAis:
    def __init__(self):
        self.traces = {}
        self.sent = 0
        self.active = []
        self.deleted = 0

    def tracer_traces_get(self):
        return {k: deque(v) for k, v in self.traces.items()}        # like the tracer: new deques, same packets

    def tracer_sendit(self):
        self.sent += 1

    def set_be_tracer_active(self, state):
        self.active.append(state)

    def tracer_traces_delete(self):
        self.deleted += 1
        self.traces = {}


def trace(call, minute, alarm=False, port_id=1):
    return {'call': call, 'port_id': port_id, 'path': ['MD3DIG*', 'WIDE2-1'], 'rtt': 1.5, 'locator': 'JO31AA',
            'distance': 12.3, 'rx_time': datetime(2026, 12, 24, 12, minute), 'tr_alarm': alarm}


class TestTracerWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ais = TracerAis()
        self.ais.traces = {'MD1AAA': [trace('MD1AAA', 1, alarm=True)], 'MD2BBB': [trace('MD2BBB', 2)]}
        self.client = AprsUiClient(aprs_core(self.ais, calls={1: ['MD9OWN', 'MD9OWN-1']}))
        self.main = aprs_gui(self.client)
        self.mh_win = SimpleNamespace(_root_win=self.main)

    def make(self):
        from gui.guiMH.guiAPRS_be_tracer import BeaconTracer
        tr = BeaconTracer(self.root, self.mh_win)
        tr._be_port_var.set('1')    # the saved tracer port need not run here (an empty choice fails as before)
        return tr

    def rows(self, tr):
        return [(tr._tree.item(i, 'values'), tr._tree.item(i, 'tags')) for i in tr._tree.get_children()]

    def test_table_last_traced_first_alarm_once(self):
        tr = self.make()
        rows = self.rows(tr)
        self.assertEqual([r[0][1] for r in rows], ['MD2BBB', 'MD1AAA'])
        self.assertEqual(rows[1][0], ('24.12.26 12:01:00', 'MD1AAA', '1', 'MD3DIG*, WIDE2-1', '1.50', 'JO31AA',
                                      '12.3'))
        self.assertEqual(rows[1][1], ('tr_alarm',))
        self.assertFalse(self.ais.traces['MD1AAA'][-1]['tr_alarm'])         # taken, as the window did
        self.assertTrue(tr.refresh())                                         # the mark is gone now
        self.assertEqual([r[1] for r in self.rows(tr)], ['', ''])
        self.assertFalse(tr.refresh())

    def test_ports_and_station_calls(self):
        tr = self.make()
        self.assertIn(('ports', {}), self.client.queries)
        self.assertTrue(any(q[0] == 'port_calls' for q in self.client.queries))
        tr._be_port_var.set('1')
        tr._chk_port()
        self.assertEqual(list(tr._be_stat_opt.cget('values')), ['MD9OWN', 'MD9OWN-1'])
        self.assertEqual(tr._be_stat_var.get(), 'MD9OWN')
        name, args = self.client.calls[-1]
        self.assertEqual((name, args['area']), ('cfg.set', 'aprs_ais'))
        self.assertEqual(args['value']['be_tracer_port'], 1)

    def test_send_saves_first_then_sends(self):
        tr = self.make()
        tr._be_via_var.set('MD3DIG WIDE1-1')
        tr._send_btn()
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set'])      # sent when the core took it
        self.assertEqual(self.client.calls[0][1]['value']['be_tracer_via'], ['MD3DIG', 'WIDE1-1'])
        self.client.deliver(self.main)
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set', 'aprs.tracer_send'])
        self.assertEqual(self.ais.sent, 1)

    def test_stale_settings_send_nothing(self):
        """ the core changed aprs_ais meanwhile (cfg.set refused as stale): no trace with the old settings """
        tr = self.make()
        tr._send_btn()
        tr._be_active_var.set(True)
        tr._chk_active()
        for job in list(self.client.results):
            self.client.results[job] = (False, 'StaleVersion: aprs_ais')
        with self.assertLogs(level='WARNING') as logs:
            self.client.deliver(self.main)
        self.assertEqual(len(logs.records), 2)
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set', 'cfg.set'])
        self.assertEqual((self.ais.sent, self.ais.active), (0, []))

    def test_activate_and_delete(self):
        tr = self.make()
        tr._be_active_var.set(True)
        tr._chk_active()
        self.client.deliver(self.main)
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set', 'aprs.tracer_active'])
        self.assertEqual(self.ais.active, [True])
        tr.delete_all_data()
        self.assertEqual(self.ais.deleted, 1)
        self.assertEqual(tr._tree.get_children(), ())

    def test_mirror_copy_untouched(self):
        tr = self.make()
        tr._send_btn()
        self.assertEqual(self.client_mirror_tampered(), [])

    def client_mirror_tampered(self):
        return self.mh_win._root_win.cfg_mirror.tampered()

    def test_without_core_connection(self):
        from gui.guiMH.guiAPRS_be_tracer import BeaconTracer
        tr = BeaconTracer(self.root, SimpleNamespace(_root_win=SimpleNamespace()))
        self.assertEqual(tr._tree.get_children(), ())
        tr._be_port_var.set('1')
        tr._send_btn()                                                       # logged, nothing raised
        self.assertEqual(self.ais.sent, 0)


class TestTracerFacade(unittest.TestCase):
    def test_roles_and_failures(self):
        import ax25aprs.aprs_ui_port  # noqa: F401
        from core.ui_port import COMMANDS, QUERIES
        from core.ui_port.jobs import JobFailed
        for name in ('aprs.tracer_send', 'aprs.tracer_active', 'aprs.tracer_traces_delete'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('operator', True), name)
        self.assertEqual(QUERIES['aprs.tracer_rows'].role, 'operator')
        core = aprs_core(None)
        with self.assertRaises(JobFailed):
            COMMANDS['aprs.tracer_send'].fnc(core)
        self.assertEqual(QUERIES['aprs.tracer_rows'].fnc(core), [])

    def test_file_has_no_direct_core_access(self):
        import os
        import test_ui_port_arch_s2 as arch
        path = os.path.join(arch.ROOT, 'gui', 'guiMH', 'guiAPRS_be_tracer.py')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(arch.scan_source(f.read(), path), {})


if __name__ == '__main__':
    unittest.main()
