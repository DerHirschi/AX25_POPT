"""R69 live report (coordination 26.12.): 'APRS monitor: nothing happens, the beacon does not go out' - fresh
config, port 0. F1: own packets on port 0 were dropped (falsy test of the port id). F2: the APRS settings window saved
beacon ports as text, the scheduler took them for 'no_ports'; a wizard beacon showed no port there. L2/L3: a new
beacon of the window had interval 0 and no symbol (never sent). L5: no position (0/0) - the locator, else nothing
and a warning. L1: the window says when the first beacon goes out. Fakes and a test copy only, nothing leaves the
host; calls MD<n>xxx, ports from 10093 up."""
import cli  # noqa: F401  (test convention: import cli first)
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_port_id import beacon_ports, has_port, migrate_beacon_ports, port_id_of
from cfg.popt_config import POPT_CFG

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POS = '!5130.00N/00730.00E-test'


class TestPortId(unittest.TestCase):
    def test_port_0_is_a_port(self):
        for value, want in ((0, 0), ('0', 0), (' 2 ', 2), (APRS_INET_PORT_ID, APRS_INET_PORT_ID), (None, None),
                            ('', None), ('x', None), (-1, None), ('-1', None), (True, None), (False, None)):
            with self.subTest(value=value):
                self.assertEqual(port_id_of(value), want)
                self.assertEqual(has_port(value), want is not None)

    def test_beacon_ports_one_form(self):
        self.assertEqual(beacon_ports(['0', 1, '1', APRS_INET_PORT_ID, '', None, 'x']), [0, 1, APRS_INET_PORT_ID])
        self.assertEqual(beacon_ports(None), [])
        self.assertEqual(beacon_ports('0'), [])

    def test_migrate_text_ports(self):
        store = {'aprs_beacons': {'MD1AAA': {'be_ports': ['0', '2']}, 'MD2AAA': {'be_ports': [1]}}}
        cfg = SimpleNamespace(get_CFG_aprs_ais=lambda: store, set_CFG_aprs_ais=mock.Mock())
        self.assertTrue(migrate_beacon_ports(cfg))
        saved = cfg.set_CFG_aprs_ais.call_args[0][0]['aprs_beacons']
        self.assertEqual((saved['MD1AAA']['be_ports'], saved['MD2AAA']['be_ports']), ([0, 2], [1]))
        cfg.set_CFG_aprs_ais.reset_mock()
        self.assertFalse(migrate_beacon_ports(cfg))
        cfg.set_CFG_aprs_ais.assert_not_called()


class TestSendOnPort0(unittest.TestCase):
    """ F1: the real APRSmain with a fake port 0 """

    def setUp(self):
        from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_active=False, igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def pack(self, **kw):
        pack = {'from': 'MD9OWN', 'path': [], 'raw_message_text': POS}
        pack.update(kw)
        return pack

    def test_int_port_0_goes_out(self):
        self.assertTrue(self.main.send_it(self.pack(port_id=0)))
        self.assertEqual(len(self.port.sent), 1)
        self.assertEqual(self.port.sent[0]['text'], POS.encode())

    def test_tx_port_0_goes_out(self):
        self.assertTrue(self.main.send_APRS_as_UI(self.pack(port_id='0', tx_port=0)))
        self.assertEqual(len(self.port.sent), 1)

    def test_text_port_0_still_goes_out(self):
        self.assertTrue(self.main.send_it(self.pack(port_id='0')))
        self.assertEqual(len(self.port.sent), 1)

    def test_no_port_not_sent_with_a_warning(self):
        for n, kw in enumerate(({}, {'port_id': ''}, {'port_id': None}, {'port_id': 'x'})):
            self.store.stations.append(f'MD{n}OWN')      # own calls: throttled per call
            with self.subTest(kw=kw), self.assertLogs('PoPT', logging.WARNING):
                self.assertFalse(self.main.send_APRS_as_UI(self.pack(**{'from': f'MD{n}OWN'}, **kw)))
        self.assertEqual(self.port.sent, [])

    def test_foreign_senders_share_one_warning(self):
        """ Security 432 KANN 1: digi/IGate packets of many other stations without a radio port - one key, one
        line a minute, not one per sender """
        from cfg.log_helpers import _THROTTLE
        _THROTTLE.reset(('aprs_tx_no_port', '*'))
        self.addCleanup(_THROTTLE.reset, ('aprs_tx_no_port', '*'))
        before = len(_THROTTLE._last) if hasattr(_THROTTLE, '_last') else None
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            for n in range(50):
                self.assertFalse(self.main.send_APRS_as_UI(self.pack(**{'from': f'MD5F{n:02d}'}, port_id='')))
        self.assertEqual(len([m for m in logs.output if 'no radio port' in m]), 1)
        if before is not None:
            self.assertLessEqual(len(_THROTTLE._last) - before, 1)

    def test_message_answer_on_port_0(self):
        """ F1 in the message path: an answer to a message received on port 0 (int) is not refused """
        with mock.patch.object(self.main, 'send_it', return_value=True) as send:
            self.main.aprs_sms.send_aprs_text_msg({'addresse': 'MD2AAA', 'from': 'MD9OWN', 'path': [],
                                                  'port_id': 0}, 'hallo')
        self.assertTrue(send.called)
        self.assertEqual(port_id_of(send.call_args[0][0]['port_id']), 0)


class TestBeaconTask(unittest.TestCase):
    """ L5: the beacon's position; never 0 N 0 E """

    def _sent(self, ais_cfg, gui_loc='', call='MD9OWN'):
        from schedule.tasks.APRSbeaconTask import APRSbeaconTask
        ais = mock.Mock(spec=['send_it', 'count_stat'])
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = ais
        task = APRSbeaconTask(handler, {'be_text': 'x', 'be_ports': [0], 'be_from': call, 'be_via': '',
                                        'be_wide': 0, 'be_symbol': '/-', 'be_enabled': True})
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **kw: t), \
                mock.patch.object(POPT_CFG, 'get_CFG_aprs_ais', return_value=ais_cfg), \
                mock.patch.object(POPT_CFG, 'get_guiCFG_locator', return_value=gui_loc), \
                mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call', return_value={}):
            task.send_it()
        return [c[0][0] for c in ais.send_it.call_args_list]

    def test_lat_lon_set(self):
        sent = self._sent({'ais_lat': 51.5, 'ais_lon': 7.5})
        self.assertEqual([p['port_id'] for p in sent], [0])
        self.assertTrue(sent[0]['raw_message_text'].startswith('!5130.00N/00730.00E-'))

    def test_position_from_the_locator(self):
        for cfg, gui_loc in (({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': 'JO31NF'}, ''),
                             ({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': ''}, 'JO31NF')):
            with self.subTest(cfg=cfg, gui_loc=gui_loc):
                sent = self._sent(cfg, gui_loc)
                self.assertEqual(len(sent), 1)
                self.assertNotIn('0000.00N', sent[0]['raw_message_text'])
                self.assertIn('N/', sent[0]['raw_message_text'])

    def test_no_position_never_sent(self):
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            # a call of its own: the warning is throttled per call (other tests send as MD9OWN)
            self.assertEqual(self._sent({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': 'xx'}, call='MD7NOP'), [])
        self.assertTrue(any('no position' in m for m in logs.output))


class TestTaskerPorts(unittest.TestCase):
    """ F2: the scheduler takes text ports of old configs and keeps the APRS-IS port """

    def setUp(self):
        from schedule import popt_sched_tasker
        self.made = []
        cfg = SimpleNamespace(get_APRS_beacon_cfg=dict, get_Beacon_tasks=list, get_BBS_AutoMail_cfg=list,
                              get_guiPARM_main_param_by_key=lambda key: key == 'gui_cfg_beacon')
        for p in (mock.patch.object(popt_sched_tasker, 'POPT_CFG', cfg),
                  mock.patch.object(popt_sched_tasker, 'APRSbeaconTask',
                                    side_effect=lambda ph, conf: self.made.append(conf['be_ports']) or mock.Mock())):
            p.start()
            self.addCleanup(p.stop)
        ph = mock.Mock()
        ph.get_all_port_ids.return_value = [0, 1]
        ph.api.get_dx_mode.return_value = None
        self.tasker = popt_sched_tasker.PoPTSchedule_Tasker(ph)

    def start(self, ports, call='MD9OWN'):
        return self.tasker._start_aprs_BeaconTask({'be_enabled': True, 'be_from': call, 'be_ports': ports})

    def test_text_ports_of_old_configs(self):
        self.assertIsNone(self.start(['0']))
        self.assertEqual(self.made, [[0]])

    def test_aprs_is_port_kept(self):
        self.start([0, APRS_INET_PORT_ID])
        self.assertEqual(self.made, [[0, APRS_INET_PORT_ID]])

    def test_gone_port_still_no_ports(self):
        self.assertEqual(self.start(['5']), 'no_ports')
        self.assertEqual(self.made, [])


class TestBeaconPositionInfo(unittest.TestCase):
    """ Security 432 KANN 2: where the beacon says it is - pure helper and the window's line """

    def test_coordinate_first(self):
        from ax25aprs.aprs_beacon_pos import beacon_position_info
        self.assertEqual(beacon_position_info({'ais_lat': 51.5, 'ais_lon': 7.5, 'ais_loc': 'JO31'}, 'JO40'),
                         (51.5, 7.5, ''))

    def test_aprs_locator_then_own(self):
        from ax25aprs.aprs_beacon_pos import beacon_position_info
        lat, lon, loc = beacon_position_info({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': 'jo31mm'}, 'JO40')
        self.assertEqual(loc, 'JO31MM')
        self.assertAlmostEqual(lat, 51.52, places=1)
        lat, lon, loc = beacon_position_info({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': 'xx'}, 'JO40')
        self.assertEqual(loc, 'JO40')
        self.assertEqual(beacon_position_info({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': ''}, ''), (None, None, ''))

    def test_same_as_the_beacon_task(self):
        from ax25aprs.aprs_beacon_pos import beacon_position_info
        from schedule.tasks.APRSbeaconTask import beacon_position
        for ais, own in (({'ais_lat': 1.0, 'ais_lon': 2.0}, ''), ({'ais_loc': 'JO31MM'}, ''), ({}, 'JO40AA'), ({}, '')):
            with self.subTest(ais=ais, own=own), mock.patch.object(POPT_CFG, 'get_guiCFG_locator', return_value=own):
                self.assertEqual(beacon_position(ais), beacon_position_info(ais, own)[:2])

    def test_accuracy(self):
        from ax25aprs.aprs_beacon_pos import locator_accuracy_km
        self.assertTrue(80 < locator_accuracy_km('JO31', 51.5) < 95)       # half diagonal of 1 x 2 degrees
        self.assertTrue(2 < locator_accuracy_km('JO31MM', 51.5) < 4)
        self.assertEqual(locator_accuracy_km('J', 0), 0.0)

    def test_window_text(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import beacon_position_text
        self.assertIn('51.5000', beacon_position_text({'ais_lat': 51.5, 'ais_lon': 7.5}, '', 1))
        text = beacon_position_text({'ais_loc': ''}, 'JO31MM', 1)
        self.assertIn('JO31MM', text)
        self.assertIn('km', text)
        self.assertIn('not sent', beacon_position_text({}, '', 1))
        self.assertIn('nicht gesendet', beacon_position_text({}, '', 0))


class TestSettingsBeaconTab(unittest.TestCase):
    """ F2, L1-L3 in the real settings window (fake core over the facade, as test_aprs_s2_settings; the radio
    ports offered are 0 and 1) """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from aprs_ui_client import AprsUiClient, aprs_core
        from cfg.cfg_mirror import CfgMirror
        from test_aprs_s2_settings import Station, cfg_patch, new_store
        self.store = new_store()
        self.store['aprs_ais']['aprs_beacons'] = {
            'MD9OWN': {'be_from': 'MD9OWN', 'be_ports': [0], 'be_enabled': True, 'be_symbol': '/-', 'be_text': 'x',
                       'be_via': '', 'be_wide': 0, 'be_scheduler_cfg': {'repeat_min': 10}}}
        for p in (cfg_patch(self.store),
                  mock.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon.radio_cfg_ids', return_value=[0, 1])):
            p.start()
            self.addCleanup(p.stop)
        self.client = AprsUiClient(aprs_core(Station(self.store), calls={0: ['MD9OWN'], 1: ['MD9OWN']}))
        self.main = mock.MagicMock(main_win=self.root, style=ttk.Style(self.root), style_name='default')
        self.main.ui_client = self.client
        self.main.cfg_mirror = CfgMirror(client=self.client)
        self.main.ui_collector = SimpleNamespace(job_waiters={})
        self.main.toplevel_manager = SimpleNamespace(settings_win=None)
        self.main.guiIcon.get_aprs_icon_tab_32.return_value = {}     # no images in this test

    def window(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
        win = APRSSettingsMain(self.main)
        win.update_idletasks()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        return win, win._tab_list['beacon_settings']

    def saved_beacons(self, win):
        """ the beacons in the config after 'save' (the window sends only changed keys: unchanged stays) """
        win._save_btn()
        self.assertEqual([c[0] for c in self.client.calls if c[0] == 'aprs.settings_save'], ['aprs.settings_save'])
        return self.store['aprs_ais']['aprs_beacons']

    def test_wizard_beacon_shown_ticked_and_kept(self):
        win, tab = self.window()
        self.assertTrue(tab._tab_vars['MD9OWN']['port_vars']['0'].get())
        self.assertFalse(tab._tab_vars['MD9OWN']['port_vars']['1'].get())
        self.assertEqual(self.saved_beacons(win)['MD9OWN']['be_ports'], [0])

    def test_old_text_ports_saved_as_int(self):
        self.store['aprs_ais']['aprs_beacons']['MD9OWN']['be_ports'] = ['0']
        win, tab = self.window()
        self.assertTrue(tab._tab_vars['MD9OWN']['port_vars']['0'].get())
        self.assertFalse(tab._tab_vars['MD9OWN']['port_vars']['1'].get())
        self.assertEqual(self.saved_beacons(win)['MD9OWN']['be_ports'], [0])

    def test_several_ports_ticked_and_saved(self):
        self.store['aprs_ais']['aprs_beacons']['MD9OWN']['be_ports'] = ['0', '1']
        win, tab = self.window()
        pv = tab._tab_vars['MD9OWN']['port_vars']
        self.assertTrue(pv['0'].get() and pv['1'].get())
        self.assertEqual(self.saved_beacons(win)['MD9OWN']['be_ports'], [0, 1])

    def test_gone_port_shown_with_a_hint_and_kept(self):
        """ N178/3: port 5 is stored but not set up: a box '5 (?)', a hint, OK keeps it """
        self.store['aprs_ais']['aprs_beacons']['MD9OWN']['be_ports'] = [0, 5]
        win, tab = self.window()
        vars_ = tab._tab_vars['MD9OWN']
        self.assertTrue(vars_['port_vars']['5'].get())
        self.assertIn('5', vars_['gone_label'].cget('text'))
        self.assertEqual(self.saved_beacons(win)['MD9OWN']['be_ports'], [0, 5])

    def test_new_beacon_like_the_wizard(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import _new_beacon_cfg
        cfg = _new_beacon_cfg()
        self.assertEqual((cfg['be_scheduler_cfg']['repeat_min'], cfg['be_symbol'], cfg['be_enabled']),
                         (30, '/-', False))

    def test_first_beacon_hint(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import first_beacon_text
        win, tab = self.window()
        text = tab._tab_vars['MD9OWN']['first_label'].cget('text')
        self.assertIn('10', text)
        self.assertNotEqual(first_beacon_text({'repeat_min': 0}, 0), first_beacon_text({'repeat_min': 5}, 0))

    def test_position_line(self):
        """ Security 432 KANN 2: the tab says what position goes out (here: none set -> not sent) """
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import beacon_position_text
        win, tab = self.window()
        text = tab._tab_vars['MD9OWN']['pos_label'].cget('text')
        ais = self.store['aprs_ais']
        self.assertTrue(text)
        self.assertEqual(text, beacon_position_text(ais, '', POPT_CFG.get_guiCFG_language()))


class TestSeveralPorts(unittest.TestCase):
    """ N178/3 (user 26.12.): a beacon on any port and on several - port 0, port 2 and [0, 2] alike """

    def test_send_on_port_0_2_and_both(self):
        from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
        from schedule.tasks.APRSbeaconTask import APRSbeaconTask
        store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_active=False, igate_ports=[]))
        with aprs_cfg_patch(store):
            handler = FakeHandler(ports=(0, 1, 2), stat_calls={0: ['MD9OWN'], 2: ['MD9OWN']})
            main, _ = make_aprs_main(handler)
            handler.get_aprs_ais = lambda: main
            for ports in ([0], [2], [0, 2]):
                with self.subTest(ports=ports):
                    for port in handler.ports.values():
                        del port.sent[:]
                    task = APRSbeaconTask(handler, {'be_text': 'x', 'be_ports': ports, 'be_from': 'MD9OWN',
                                                    'be_via': '', 'be_wide': 0, 'be_symbol': '/-'})
                    with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **k: t), \
                            mock.patch.object(POPT_CFG, 'get_CFG_aprs_ais', return_value={'ais_lat': 51.5, 'ais_lon': 7.5}), \
                            mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call', return_value={}):
                        task.send_it()
                    self.assertEqual([p for p, port in sorted(handler.ports.items()) if port.sent], ports)

    def test_wizard_beacon_on_several_ports(self):
        from core.wizard import aprs_wizard
        from cfg.default_config import getNew_APRS_beacon_cfg
        from schedule.sched_defaults import getNew_schedule_config
        for ports in ([0], [2], [0, 2]):
            with self.subTest(ports=ports):
                cfg = aprs_wizard.build_beacon_cfg({'aprs_call': 'MD9OWN', 'be_ports': ports, 'be_interval': '30',
                                                    'enable_beacon': True}, getNew_APRS_beacon_cfg(),
                                                   getNew_schedule_config)
                self.assertEqual(cfg['be_ports'], ports)

    def test_wizard_offers_every_radio_port(self):
        from core.wizard import aprs_wizard
        ports = {0: {'parm_PortTyp': 'AXIP'}, 2: {'parm_PortTyp': 'KISSSER'}, 3: {'parm_PortTyp': 'TELNET'}}
        self.assertEqual(aprs_wizard.radio_ports(ports), [0, 2])


class TestTaskerGonePort(TestTaskerPorts):     # setUp of TestTaskerPorts (its tests run here once more)
    def test_gone_port_said_others_sent(self):
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            self.assertIsNone(self.start([0, 5], call='MD7GON'))      # own call: the warning is throttled per call
        self.assertEqual(self.made, [[0]])
        self.assertTrue(any('5' in m and 'not there' in m for m in logs.output))

    def test_task_name_shows_the_ports(self):
        from schedule import popt_sched_tasker as t
        name = t.PoPTSchedule_Tasker._task_name({'task_typ': 'APRS-BEACON', 'be_from': 'MD9OWN', 'be_ports': ['0', 2]})
        self.assertEqual(name, 'APRS-BEACON MD9OWN port 0,2')
        self.assertNotIn('?', name)

    def test_planner_ports_text(self):
        from schedule.plan_view import ports_text
        self.assertEqual(ports_text([0, 2, APRS_INET_PORT_ID]), 'P0,P2,APRS-IS')

    def test_migrate_says_what_is_no_port(self):
        store = {'aprs_beacons': {'MD7BAD': {'be_ports': ['0', 'Funk']}}}
        cfg = SimpleNamespace(get_CFG_aprs_ais=lambda: store, set_CFG_aprs_ais=mock.Mock())
        with self.assertLogs('PoPT', logging.WARNING):
            migrate_beacon_ports(cfg)
        self.assertEqual(cfg.set_CFG_aprs_ais.call_args[0][0]['aprs_beacons']['MD7BAD']['be_ports'], [0])


class TestFirstBeaconAfterStart(unittest.TestCase):
    """ N178/1 (user 26.12.): first APRS beacon about 1 min after the program start, then on the interval; several
    beacons apart; after saving (reinit) the interval stays """

    def setUp(self):
        from test_schedule_golden import FakeCfg, Recorder, aprs_beacon
        from schedule.sched_defaults import getNew_schedule_config
        self.start = 1798887600.0          # a fixed clock
        sched = lambda: getNew_schedule_config(intervall=10)
        self.cfg = FakeCfg(aprs={'MD1AAA': aprs_beacon('MD1AAA', sched(), be_ports=[1]),
                                 'MD2AAA': aprs_beacon('MD2AAA', sched(), be_ports=[1])})
        self.rec = Recorder(self.cfg, self.start)
        self.addCleanup(self.rec.stop)
        self.rec.tasker._port_handler.get_all_port_ids.return_value = [1]
        self.rec.tasker._port_handler.api.get_dx_mode.return_value = None

    def times(self, log):
        return [(round(t - self.start), call) for t, _kind, call in log]

    def test_first_after_a_minute_then_interval_apart(self):
        got = self.times(self.rec.run(60 + 15 + 600 + 15 + 2))
        self.assertEqual([c for _, c in got], ['MD1AAA', 'MD2AAA', 'MD1AAA', 'MD2AAA'], got)
        (t1, _), (t2, _), (t3, _), (t4, _) = got
        self.assertTrue(60 <= t1 <= 62 and 75 <= t2 <= 77, got)
        self.assertTrue(t3 - t1 >= 600 and t4 - t3 >= 10, got)        # apart, not in the same second

    def test_reinit_keeps_the_interval(self):
        self.rec.run(10)
        self.rec.tasker.reinit_aprs_beacon_tasks()
        self.assertEqual(self.rec.run(300), [])                 # not after a minute: the interval (10 min)
        got = self.times(self.rec.log)
        self.assertEqual(got, [])
        got = self.times(self.rec.run(320 + 15))
        self.assertEqual([c for _, c in got], ['MD1AAA', 'MD2AAA'], got)
        self.assertTrue(got[1][0] - got[0][0] >= 10, got)

def _free(low=10093):
    for port in range(low, 49151):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no free port')


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only (symlinked installation)')
class TestEndToEnd(unittest.TestCase):
    """ a fresh installation: first start wizard -> APRS wizard -> the beacon as a UDP datagram from port 0 """

    @classmethod
    def setUpClass(cls):
        try:
            import aprslib  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('aprslib missing')
        from test_wizard_e2e_headless import _install
        cls._tmp = tempfile.TemporaryDirectory(prefix='popt-aprs-r69-')
        _install(cls._tmp.name)
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        env.pop('DISPLAY', None)
        axip = _free()
        listen = str(_free(axip + 1))
        cls.out = {}
        for phase in 'AB':
            res = subprocess.run([sys.executable, os.path.join(REPO, 'tests', 'tools', 'aprs_r69_e2e_run.py'), phase,
                                  str(axip), listen],
                                 cwd=cls._tmp.name, env=env, capture_output=True, text=True, timeout=200)
            line = [ln for ln in res.stdout.splitlines() if ln.startswith('RESULT ')]
            cls.out[phase] = json.loads(line[-1][7:]) if line else {'fail': [f'rc={res.returncode}: {res.stderr[-2000:]}']}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_0_no_failures(self):
        self.assertEqual((self.out['A'].get('fail'), self.out['B'].get('fail')), ([], []), self.out)

    def test_wizard_beacon_reaches_port_0(self):
        b = self.out['B']
        self.assertEqual((b['port_ids'], b['beacon']['be_ports'], b['beacon']['be_enabled']), ([0], [0], True), b)
        reason, frames = b['wizard_beacon']
        self.assertEqual(reason, 'None')
        self.assertEqual(len(frames), 1, b)
        self.assertIn('=5113.75N/00707.50E-', frames[0])         # JO31NF, the position the wizard took

    def test_settings_beacon_reaches_port_0(self):
        reason, frames = self.out['B']['settings_beacon']
        self.assertEqual((reason, len(frames)), ('None', 1), self.out['B'])

    def test_counter_beacon_off_sends_nothing(self):
        self.assertEqual(self.out['B']['beacon_off'][1], [])


if __name__ == '__main__':
    unittest.main()
