"""
L20 (Lücken-Audit R42 Teil 2, KOORDINATION>APRS-34): APRS-IS is switched on, but the settings cannot log in
(no call, no passcode, no server or port). Before, only the log said "Config Error" and PoPT never connected.

    - core: one monitor line (UI event 'sysmsg') and one 'ais_config_error' in the connection history,
      at most once per hour for the same reason (the watchdog tries again every minute)
    - settings tab APRS-IS: saving with APRS-IS on and a missing value shows a warning; saved as before
    - nothing is sent: _login returns before any connection, as before
"""
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, ais_cfg, aprs_cfg_patch, make_aprs_main
from core.ui_port.events import UiEvents
from test_aprs_silent_errors import _TkCase


class TestProblem(unittest.TestCase):
    def test_reasons(self):
        from ax25aprs.aprs_station import ais_config_problem
        host = ('192.0.2.1', 10093)
        self.assertEqual(ais_config_problem('MD1AAA', '12345', host), '')
        self.assertEqual(ais_config_problem('', '12345', host), 'call')
        self.assertEqual(ais_config_problem('MD1AAA', '', host), 'pass')
        self.assertEqual(ais_config_problem('MD1AAA', '12345', ('', 10093)), 'host')
        self.assertEqual(ais_config_problem('MD1AAA', '12345', ('192.0.2.1', 0)), 'host')

    def test_kind_known_to_the_statistics(self):
        from ax25aprs.aprs_stat_provider import AIS_EVENT_SEVERITY
        from ax25aprs.aprs_station import AIS_EVENT_KINDS
        from fnc.str_fnc import get_strTab
        self.assertIn('ais_config_error', AIS_EVENT_KINDS)
        self.assertEqual(AIS_EVENT_SEVERITY['ais_config_error'], 'warn')
        for lang in range(11):
            self.assertTrue(get_strTab('stat_e_aprs_ais_config_error', lang, warning=False))
            self.assertIn('{}', get_strTab('aprs_ais_cfg_err', lang, warning=False))


class TestCoreNotice(unittest.TestCase):
    def _main(self, **ais):
        store = CfgStore(ais=ais_cfg(**ais))
        p = aprs_cfg_patch(store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        handler.ui_events = UiEvents()
        main, _ = make_aprs_main(handler)
        main._ais_active = True                 # switched on; _login itself never connects here
        return main

    def test_missing_passcode_is_shown_once_per_hour(self):
        main = self._main(ais_call='MD1AAA', ais_pass='', ais_host=('192.0.2.1', 10093))
        with mock.patch('ax25aprs.aprs_station.APRS_IS') as ais:
            for _ in range(5):                  # the watchdog tries again and again
                self.assertFalse(main._login())
        ais.assert_not_called()                 # nothing built, nothing sent
        kinds = [k for _t, k in main.ais_events()]
        self.assertEqual(kinds, ['ais_config_error'])
        msgs = self._published(main)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]['target'], 'monitor')
        self.assertIn('APRS-IS', msgs[0]['text'])

    def test_port_zero_is_shown(self):
        main = self._main(ais_call='MD1AAA', ais_pass='12345', ais_host=('192.0.2.1', 0))
        with mock.patch('ax25aprs.aprs_station.APRS_IS') as ais:
            self.assertFalse(main._login())
        ais.assert_not_called()
        self.assertEqual([k for _t, k in main.ais_events()], ['ais_config_error'])
        self.assertEqual(len(self._published(main)), 1)

    def test_passcode_never_in_the_notice(self):
        main = self._main(ais_call='', ais_pass='S3CRETPC', ais_host=('192.0.2.1', 10093))
        with mock.patch('ax25aprs.aprs_station.APRS_IS'):
            main._login()
        for msg in self._published(main):
            self.assertNotIn('S3CRETPC', msg['text'])

    def _published(self, _main):
        return [f for kind, f in self._calls if kind == 'sysmsg']

    def setUp(self):
        self._calls = []
        from ax25aprs.aprs_station import APRSmain
        orig = APRSmain._ui_publish

        def spy(this, kind, **fields):
            self._calls.append((kind, fields))
            return orig(this, kind, **fields)
        p = mock.patch('ax25aprs.aprs_station.APRSmain._ui_publish', spy)
        p.start()
        self.addCleanup(p.stop)


class TestSettings(_TkCase):
    def setUp(self):
        super().setUp()
        self.warn = self.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS.messagebox.showwarning')
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS import APRSaisSettings
        self.tab = APRSaisSettings(self.root, self.root_win)
        self.tab._ais_call_var.set('MD1AAA')
        self.tab._ais_pass_var.set('12345')
        self.tab._ais_host_var.set('192.0.2.1')
        self.tab._ais_port_var.set('10093')

    def test_on_and_complete_no_warning(self):
        self.tab._ais_run_var.set(True)
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 0)

    def test_on_without_passcode_warns_and_saves_as_before(self):
        self.tab._ais_run_var.set(True)
        self.tab._ais_pass_var.set('')
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertTrue(self.root_win.cfg['ais_active'])            # saved as before
        self.assertEqual(self.root_win.cfg['ais_pass'], '')

    def test_off_no_warning(self):
        self.tab._ais_run_var.set(False)
        self.tab._ais_call_var.set('')
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 0)


if __name__ == '__main__':
    unittest.main()
