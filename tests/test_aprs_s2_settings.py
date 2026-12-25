"""Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6), window 3: the APRS settings window reaches the core only over the
facade. 'Save' is one command, aprs.settings_save, that does in the core what the window did before, in the same
order: the station's runtime state into the config (save_conf_to_file), the keys the tabs changed over it, the
areas aprs_digi / aprs_igate / aprs_srv, the limits at once (telemetry, node table, tracks, tracer, server) and
with reinit the station's restart. The tracer tab's switch goes over cfg.set, then aprs.tracer_active.
Nothing is sent (fake station, config in memory), calls MD<n>xxx only, example IP from RFC 5737."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core
from cfg.popt_config import POPT_CFG

FILES = ['gui/aprs/guiAPRS_Settings/guiAPRS_Settings_%s.py' % n
         for n in ('Main', 'AIS', 'Beacon', 'Digi', 'IGate', 'Monitor', 'Msg', 'Server', 'Store', 'Tracer')]


class Station:
    """ the APRS station as aprs.settings_save sees it; save_conf_to_file writes a runtime key, as the tracer does """

    def __init__(self, store):
        self.store = store
        self.calls = []
        self.telemetry = SimpleNamespace(set_limits=lambda limits: self.calls.append(('telemetry', limits)))

    def save_conf_to_file(self):
        self.calls.append(('save_conf',))
        ais = dict(self.store['aprs_ais'])
        ais['be_tracer_last_run'] = 99                   # runtime state of the station, newer than the window's copy
        self.store['aprs_ais'] = ais

    def set_node_limit(self, n):
        self.calls.append(('node', n))

    def set_track_limits(self, limits):
        self.calls.append(('tracks', limits))

    def set_tracer_limits(self, *limits):
        self.calls.append(('tracer', limits))

    def srv_apply(self):
        self.calls.append(('srv', self.store['aprs_srv'].get('on')))

    def srv_status(self):
        return {'running': True, 'problem': '', 'clients': 2, 'public': False, 'rx': 5}

    def reinit(self):
        self.calls.append(('reinit', dict(self.store['aprs_ais'])))

    def set_be_tracer_active(self, on):
        self.calls.append(('tracer_active', on))


def cfg_patch(store):
    def setter(area):
        def set_(value):
            store[area] = dict(value)
            store['writes'].append(area)
        return set_
    return mock.patch.multiple(
        POPT_CFG,
        get_CFG_aprs_ais=lambda: dict(store['aprs_ais']), set_CFG_aprs_ais=setter('aprs_ais'),
        get_CFG_aprs_digi=lambda: dict(store['aprs_digi']), set_CFG_aprs_digi=setter('aprs_digi'),
        get_CFG_aprs_igate=lambda: dict(store['aprs_igate']), set_CFG_aprs_igate=setter('aprs_igate'),
        get_CFG_aprs_srv=lambda: dict(store['aprs_srv']), set_CFG_aprs_srv=setter('aprs_srv'),
        request_save=lambda: store['writes'].append('request_save'))


def new_store():
    return {'aprs_ais': {'ais_call': 'MD9OWN', 'be_tracer_station': 'MD9OWN', 'be_tracer_port': 1},
            'aprs_digi': {'digi_active': False}, 'aprs_igate': {'igate_active': False},
            'aprs_srv': {'on': False, 'bind': '127.0.0.1', 'port': 10093}, 'writes': []}


class TestSettingsSave(unittest.TestCase):
    def setUp(self):
        import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.*)
        from core.ui_port import COMMANDS
        self.store = new_store()
        p = cfg_patch(self.store)
        p.start()
        self.addCleanup(p.stop)
        self.station = Station(self.store)
        self.core = aprs_core(self.station)
        self.cmd = COMMANDS['aprs.settings_save']

    def test_role_and_local_only(self):
        self.assertEqual((self.cmd.role, self.cmd.local_only), ('admin', True))

    def test_order_changed_keys_over_the_runtime_state(self):
        self.cmd.fnc(self.core, ais={'ais_call': 'MD9NEW'}, areas={'aprs_digi': {'digi_active': True}}, reinit=True)
        self.assertEqual(self.station.calls[0], ('save_conf',))
        self.assertEqual(self.station.calls[-1][0], 'reinit')
        ais = self.station.calls[-1][1]                                     # what reinit read
        self.assertEqual((ais['ais_call'], ais['be_tracer_last_run']), ('MD9NEW', 99))   # runtime state kept
        self.assertEqual(self.store['aprs_digi'], {'digi_active': True})
        self.assertEqual(self.store['writes'], ['aprs_ais', 'aprs_digi', 'request_save'])

    def test_limits_only_when_changed(self):
        self.cmd.fnc(self.core, ais={}, areas={}, reinit=False)
        self.assertEqual(self.station.calls, [('save_conf',)])            # nothing changed: nothing applied
        self.cmd.fnc(self.core, ais={'aprs_telem_max_reports': 10, 'aprs_node_max': 1000,
                                     'be_tracer_runs_max': 50, 'be_tracer_keep_days': 7,
                                     'aprs_track_points': 30}, areas={}, reinit=False)
        kinds = [c[0] for c in self.station.calls[2:]]
        self.assertEqual(kinds, ['telemetry', 'node', 'tracks', 'tracer'])
        self.assertIn(('node', 1000), self.station.calls)
        self.assertIn(('tracer', (50, 7, 500)), self.station.calls)
        self.assertEqual(self.station.calls[2][1][0], 10)

    def test_server_applied_after_its_area(self):
        self.cmd.fnc(self.core, ais={}, areas={'aprs_srv': dict(self.store['aprs_srv'], on=True)}, reinit=False)
        self.assertEqual(self.station.calls[-1], ('srv', True))           # srv_apply read the new area
        from core.ui_port import QUERIES
        self.assertEqual(QUERIES['aprs.srv_status'].fnc(self.core), {'running': True, 'problem': '', 'clients': 2})
        self.station.srv_status = lambda: {'running': False, 'problem': 'aprs.example.org:14580 failed',
                                           'host': 'aprs.example.org', 'passcode': '12345'}
        self.assertEqual(QUERIES['aprs.srv_status'].fnc(self.core), {'running': False, 'problem': 'error',
                                                                     'clients': 0})   # no host, no passcode

    def test_refused(self):
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(ValueError):
            self.cmd.fnc(self.core, ais={}, areas={'port_cfgs': {}}, reinit=False)
        self.core.get_aprs_ais = lambda: None
        with self.assertRaises(JobFailed):                                   # as before: nothing saved
            self.cmd.fnc(self.core, ais={'ais_call': 'MD9NEW'}, areas={}, reinit=True)
        self.assertEqual(self.store['writes'], [])

    # R56 (772ca65fe) counts two more categories; what is left of them, exactly, so nothing new comes in
    # (KOORDINATION>APRS-54). runtime_import: limits/defaults and pure checks of the ax25aprs runtime modules (to 0:
    # move them to Tk-free *_constant / limit modules); POPT_CFG_read: port and station config of the choices
    LEFT = {
        'guiAPRS_Settings_AIS.py': {'runtime_import': 2},       # aprs_inventory.is_filter_limited,
                                                                # aprs_station.ais_config_problem
        'guiAPRS_Settings_Beacon.py': {'POPT_CFG_read': 2,      # get_port_CFGs, get_stat_CFG_keys (choices)
                                       'runtime_import': 1},    # schedule.popt_sched (scheduler defaults)
        'guiAPRS_Settings_Monitor.py': {'runtime_import': 3},   # aprs_telemetry, aprs_runtime, aprs_track limits
        'guiAPRS_Settings_Msg.py': {'POPT_CFG_read': 1,         # get_port_CFGs (port choice)
                                    'runtime_import': 1},       # aprs_msg_store limits
        'guiAPRS_Settings_Server.py': {'runtime_import': 1},    # aprs_server.MAX_CLIENTS, cfg_from_form
        'guiAPRS_Settings_Store.py': {'runtime_import': 2},     # aprs_msg_store, aprs_tracer_model limits
    }

    def test_no_core_objects_in_the_settings(self):
        import os
        from test_ui_port_arch_s2 import scan_source
        for path in FILES:
            with open(path, encoding='utf-8') as f:
                src = f.read()
            with self.subTest(path):
                self.assertEqual(scan_source(src), self.LEFT.get(os.path.basename(path), {}))
                for name in ('get_AIS_mainGUI', 'get_aprs_ais', 'popt_handler', 'request_save'):
                    self.assertNotIn(name, src)


class TestSettingsWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from cfg.cfg_mirror import CfgMirror
        self.store = new_store()
        p = cfg_patch(self.store)
        p.start()
        self.addCleanup(p.stop)
        for target in ('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Digi.messagebox.showwarning',
                       'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_IGate.messagebox.showwarning',
                       'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store.messagebox.showwarning'):
            w = mock.patch(target)
            w.start()
            self.addCleanup(w.stop)
        self.station = Station(self.store)
        self.client = AprsUiClient(aprs_core(self.station, calls={1: ['MD9OWN']}))
        self.main = mock.MagicMock(main_win=self.root, style=ttk.Style(self.root), style_name='default')
        self.main.main_win = self.root
        self.main.ui_client = self.client
        self.main.cfg_mirror = CfgMirror(client=self.client)
        self.main.ui_collector = SimpleNamespace(job_waiters={})
        self.main.toplevel_manager = SimpleNamespace(settings_win=None)

    def window(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
        win = APRSSettingsMain(self.main)
        win.update_idletasks()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        return win

    def test_save_is_one_command_with_the_changed_keys(self):
        win = self.window()
        tabs = win._tab_list
        tabs['aprs_digi_settings']._digi_active_var.set(True)
        tabs['aprs_tracer_settings']._be_stat_var.set('MD9OWN-1')
        tabs['aprs_store_settings'].vars['be_tracer_runs_max'].set('50')
        win._save_btn()                         # the window writes nothing itself (test_no_core_objects_in_the_settings)
        names = [c[0] for c in self.client.calls]
        self.assertEqual(names, ['aprs.settings_save'])
        args = self.client.calls[0][1]
        self.assertTrue(args['reinit'])                                     # the beacon tab always asks for it
        self.assertEqual(args['ais']['be_tracer_station'], 'MD9OWN-1')      # the tracer tab's value is no longer lost
        self.assertEqual(args['ais']['be_tracer_runs_max'], 50)
        self.assertNotIn('ais_call', args['ais'])                           # unchanged keys stay the core's
        self.assertTrue(args['areas']['aprs_digi']['digi_active'])
        self.assertEqual(self.store['aprs_digi']['digi_active'], True)       # the command ran (fake client)
        self.assertEqual(self.store['aprs_ais']['be_tracer_last_run'], 99)  # the runtime state survived
        self.assertEqual(self.station.calls[0], ('save_conf',))
        self.assertEqual(self.station.calls[-1][0], 'reinit')
        self.client.deliver(self.main)                                      # after_save of the server tab
        win._save_btn()                                                     # the second save sends what changed since
        self.assertEqual(self.client.calls[-1][1]['ais'], {})

    def test_tracer_switch_waits_for_cfg_set(self):
        win = self.window()
        tab = win._tab_list['aprs_tracer_settings']
        tab._be_active_var.set(True)
        tab._chk_active()
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set'])
        self.assertTrue(self.client.calls[0][1]['value']['be_tracer_active'])
        self.client.deliver(self.main)
        self.assertEqual([c[0] for c in self.client.calls], ['cfg.set', 'aprs.tracer_active'])
        self.assertIn(('tracer_active', True), self.station.calls)

    def test_server_state_over_the_query(self):
        win = self.window()
        tab = win._tab_list['aprs_srv_settings']
        self.assertIn('2', tab._status.cget('text'))                       # two clients (aprs.srv_status)
        self.assertIn(('aprs.srv_status', {}), self.client.queries)


if __name__ == '__main__':
    unittest.main()
