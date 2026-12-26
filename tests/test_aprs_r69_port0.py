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
            with self.subTest(kw=kw), self.assertLogs('PoPT', logging.WARNING):     # throttled per call
                self.assertFalse(self.main.send_APRS_as_UI(self.pack(**{'from': f'MD{n}OWN'}, **kw)))
        self.assertEqual(self.port.sent, [])

    def test_message_answer_on_port_0(self):
        """ F1 in the message path: an answer to a message received on port 0 (int) is not refused """
        with mock.patch.object(self.main, 'send_it', return_value=True) as send:
            self.main.aprs_sms.send_aprs_text_msg({'addresse': 'MD2AAA', 'from': 'MD9OWN', 'path': [],
                                                  'port_id': 0}, 'hallo')
        self.assertTrue(send.called)
        self.assertEqual(port_id_of(send.call_args[0][0]['port_id']), 0)


class TestBeaconTask(unittest.TestCase):
    """ L5: the beacon's position; never 0 N 0 E """

    def _sent(self, ais_cfg, gui_loc=''):
        from schedule.tasks.APRSbeaconTask import APRSbeaconTask
        ais = mock.Mock(spec=['send_it', 'count_stat'])
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = ais
        task = APRSbeaconTask(handler, {'be_text': 'x', 'be_ports': [0], 'be_from': 'MD9OWN', 'be_via': '',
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
            self.assertEqual(self._sent({'ais_lat': 0.0, 'ais_lon': 0.0, 'ais_loc': 'xx'}), [])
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

    def start(self, ports):
        return self.tasker._start_aprs_BeaconTask({'be_enabled': True, 'be_from': 'MD9OWN', 'be_ports': ports})

    def test_text_ports_of_old_configs(self):
        self.assertIsNone(self.start(['0']))
        self.assertEqual(self.made, [[0]])

    def test_aprs_is_port_kept(self):
        self.start([0, APRS_INET_PORT_ID])
        self.assertEqual(self.made, [[0, APRS_INET_PORT_ID]])

    def test_gone_port_still_no_ports(self):
        self.assertEqual(self.start(['5']), 'no_ports')
        self.assertEqual(self.made, [])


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
            res = subprocess.run([sys.executable, os.path.join(REPO, 'tests', 'aprs_r69_e2e_run.py'), phase,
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
