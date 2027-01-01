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
        return {'running': True, 'problem': '', 'clients': 2, 'public': False, 'loopback': True, 'rx': 5}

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
        self.assertEqual(QUERIES['aprs.srv_status'].fnc(self.core), {'running': True, 'problem': '', 'clients': 2,
                                                                     'exposure': 'local'})   # R63: server on loopback
        self.station.srv_status = lambda: {'running': False, 'problem': 'aprs.example.org:14580 failed',
                                           'host': 'aprs.example.org', 'passcode': '12345'}
        self.assertEqual(QUERIES['aprs.srv_status'].fnc(self.core), {'running': False, 'problem': 'error',
                                                                     'clients': 0, 'exposure': ''})   # no host

    def test_refused(self):
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(ValueError):
            self.cmd.fnc(self.core, ais={}, areas={'port_cfgs': {}}, reinit=False)
        self.core.get_aprs_ais = lambda: None
        with self.assertRaises(JobFailed):                                   # as before: nothing saved
            self.cmd.fnc(self.core, ais={'ais_call': 'MD9NEW'}, areas={}, reinit=True)
        self.assertEqual(self.store['writes'], [])

    # R56 (772ca65fe) counts more categories; since R58 (APRS-56 a-c) nothing of them is left here
    LEFT = {}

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
        win._save_btn()                                                     # the second save: nothing changed since
        self.assertEqual([c[0] for c in self.client.calls], ['aprs.settings_save'])    # GCV-8: no second command

    def full_store(self):
        """ GCV-8: a whole config as a station holds it, with values off the factory defaults """
        from cfg.default_config import getNew_APRS_ais_cfg, getNew_APRS_DIGI_cfg, getNew_APRS_IGate_cfg
        ais = getNew_APRS_ais_cfg()
        ais.update(ais_call='MD9OWN', be_tracer_station='MD9OWN', be_tracer_port=1, be_tracer_wide=4,
                   be_tracer_interval=7, ais_host=['192.0.2.7', 10152], ais_lat=52.25, ais_lon=13.5,
                   ais_filter='m/77', be_tracer_alarm_range=33, be_auto_tracer_duration=90)
        digi = getNew_APRS_DIGI_cfg()
        digi.update(digi_active=False, digi_dup_time=45, digi_max_hops=3)
        igate = getNew_APRS_IGate_cfg()
        igate.update(igate_active=False, igate_max_distance=55, igate_dup_time=40)
        self.store.update(aprs_ais=ais, aprs_digi=digi, aprs_igate=igate)
        return {k: dict(v) for k, v in self.store.items() if k.startswith('aprs_')}

    def test_unchanged_save_writes_nothing(self):
        """ GCV-8 (Testwache 30.12.): 'Save' without a change sends no command and writes nothing - before, the
        tracer tab wrote be_tracer_wide as text ('4' for 4) and Digi / IGate wrote their areas and a restart """
        before = self.full_store()
        win = self.window()
        win._save_btn()
        win._ok_btn()
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.store['writes'], [])
        self.assertEqual({k: v for k, v in self.store.items() if k.startswith('aprs_')}, before)
        self.assertNotIn('reinit', [c[0] for c in self.station.calls])

    def test_tracer_wide_is_a_number(self):
        """ GCV-8: a changed WIDE count goes as a number, the other areas stay unwritten """
        self.full_store()
        win = self.window()
        win._tab_list['aprs_tracer_settings']._be_wide_var.set('5')
        win._save_btn()
        args = self.client.calls[0][1]
        self.assertEqual(args['ais'], {'be_tracer_wide': 5})
        self.assertEqual(args['areas'], {})
        self.assertTrue(args['reinit'])
        self.assertEqual(self.store['aprs_ais']['be_tracer_wide'], 5)
        self.assertEqual(self.store['aprs_digi']['digi_dup_time'], 45)

    def test_position_is_not_filled_in_unasked(self):
        """ GCV-8 (Testwache): coordinates stored without a locator - the AIS tab filled the locator in on every
        'Save' (ais_loc written although nobody changed it) """
        self.full_store()
        win = self.window()
        win._save_btn()
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.store['aprs_ais']['ais_loc'], '')

    def test_types_stay_when_every_tab_saves(self):
        """ GCV-8: one field changed on the AIS and the tracer tab, then 'Save': every key of every area keeps the
        type it was stored with (tuple and list count as one) """
        before = self.full_store()
        win = self.window()
        win._tab_list['aprs_tracer_settings']._be_wide_var.set('5')
        ais_tab = [t for t in win._tab_list.values() if hasattr(t, '_ais_filter_var')][0]
        ais_tab._ais_filter_var.set('m/88')
        win._save_btn()
        self.assertEqual(self.client.calls[0][1]['ais'], {'be_tracer_wide': 5, 'ais_filter': 'm/88'})
        kind = lambda v: list if isinstance(v, tuple) else type(v)
        for area, old in before.items():
            new = self.store[area]
            self.assertEqual({k: kind(v) for k, v in new.items() if k in old},
                             {k: kind(v) for k, v in old.items() if k in new}, area)

    def test_changed_digi_keeps_its_other_keys(self):
        """ GCV-8: a changed area is written with the keys the tab does not show """
        self.full_store()
        self.store['aprs_digi']['digi_extra_mark'] = 'kept'
        win = self.window()
        win._tab_list['aprs_digi_settings']._digi_dup_time_var.set(50)
        win._save_btn()
        digi = self.client.calls[0][1]['areas']['aprs_digi']
        self.assertEqual((digi['digi_dup_time'], digi['digi_extra_mark'], digi['digi_ports']), (50, 'kept', []))
        self.assertNotIn('aprs_igate', self.client.calls[0][1]['areas'])

    def test_ok_saves_and_closes(self):
        """ N162 (user decision 25.12.): OK saves like 'Save' and closes the window """
        win = self.window()
        win._tab_list['aprs_digi_settings']._digi_active_var.set(True)
        win._ok_btn()
        self.assertEqual([c[0] for c in self.client.calls], ['aprs.settings_save'])
        self.assertTrue(self.client.calls[0][1]['areas']['aprs_digi']['digi_active'])
        self.assertEqual(self.store['aprs_digi']['digi_active'], True)
        self.assertFalse(win.winfo_exists())
        self.assertIsNone(self.main.toplevel_manager.settings_win)
        self.client.deliver(self.main)                                      # job_done after the close: no error

    def test_cancel_saves_nothing(self):
        win = self.window()
        win._tab_list['aprs_digi_settings']._digi_active_var.set(True)
        win._abort_btn()
        self.assertEqual(self.client.calls, [])
        self.assertFalse(win.winfo_exists())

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
