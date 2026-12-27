"""
R70 L5 (audit R69, KOORDINATION>PLAN-WIZARD-35).

With SECURITY>PLAN-WIZARD-5: 'Check the setup' warns when the remote GUI listens outside loopback ('', 0.0.0.0
and names count as open, the test of web.web_cfg.is_loopback), one warning when system access (gui.remote_system)
is on too, the listener that does not start without TLS, system access with the listener on (warning) or off
(hint); only True counts, as core.ui_port.net_admin.remote_system_on; never an error; the port only, never the
address. Example values: calls MD<n>xxx, addresses RFC 5737 / 3849, ports from 10093.
"""
import unittest

from core.wizard import setup_check

PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
}


def _web(**gui):
    return {'gui': dict({'enabled': False, 'host': '127.0.0.1', 'port': 10093}, **gui)}


TLS = dict(tls_cert='/etc/popt/cert.pem', tls_key='/etc/popt/key.pem')


def _rgui(web):
    return [(f.level, f.text_key, f.args, f.fix) for f in setup_check._check_remote_gui(web)]


class TestRemoteGui(unittest.TestCase):
    W, I, FIX = setup_check.LEVEL_WARN, setup_check.LEVEL_INFO, setup_check.FIX_RGUI

    def test_open_on_the_network(self):
        for host in ('192.0.2.5', '0.0.0.0', '::', '', 'popt.example', '2001:db8::1', None):
            self.assertEqual(_rgui(_web(enabled=True, host=host, **TLS)),
                             [(self.W, 'wz_ck_rgui_open', (10093,), self.FIX)], host)

    def test_address_never_in_the_finding(self):
        for f in setup_check._check_remote_gui(_web(enabled=True, host='198.51.100.7', remote_system=True)):
            self.assertNotIn('198.51.100.7', repr(f.args))
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_rgui_open', 'wz_ck_rgui_open_system', 'wz_ck_rgui_no_tls'):
            for text in STR_TABLE_WIZARD[key]:
                self.assertEqual(text.count('{}'), 1, text)
                text.format(10093)

    def test_loopback_as_the_listener(self):
        from web.web_cfg import is_loopback
        for host in ('127.0.0.1', '127.0.1.1', 'localhost', 'LOCALHOST', '::1', '[::1]', '', '0.0.0.0', '::',
                     '192.0.2.5', 'popt.example', ' 127.0.0.1 ', None, 7):
            self.assertEqual(setup_check._loopback(host), is_loopback(host), host)

    def test_loopback_or_off_says_nothing(self):
        for host in ('127.0.0.1', '127.0.1.1', 'localhost', '::1', '[::1]'):
            self.assertEqual(_rgui(_web(enabled=True, host=host)), [], host)
        self.assertEqual(_rgui(_web(enabled=False, host='192.0.2.5')), [])
        self.assertEqual(_rgui(_web(enabled='yes', host='192.0.2.5')), [])           # only True is on
        self.assertEqual(_rgui(None), [])
        self.assertEqual(_rgui({'gui': 'x'}), [])

    def test_open_without_tls_warns(self):
        """ N199: it starts without TLS in the home network - the warning on clear text, with system access also
        the warning of system access on the network (no longer the info 'takes effect once it runs') """
        self.assertEqual(_rgui(_web(enabled=True, host='192.0.2.5')),
                         [(self.W, 'wz_ck_rgui_no_tls', (10093,), self.FIX)])
        self.assertEqual(_rgui(_web(enabled=True, host='192.0.2.5', tls_cert='/c')),       # both files
                         [(self.W, 'wz_ck_rgui_no_tls', (10093,), self.FIX)])
        self.assertEqual(_rgui(_web(enabled=True, host='192.0.2.5', remote_system=True)),
                         [(self.W, 'wz_ck_rgui_no_tls', (10093,), self.FIX),
                          (self.W, 'wz_ck_rgui_open_system', (10093,), self.FIX)])

    def test_remote_system(self):
        self.assertEqual(_rgui(_web(enabled=True, remote_system=True)),
                         [(self.W, 'wz_ck_rgui_system', (), self.FIX)])
        self.assertEqual(_rgui(_web(enabled=False, remote_system=True)),
                         [(self.I, 'wz_ck_rgui_system_off', (), self.FIX)])
        self.assertEqual(_rgui(_web(enabled=False, host='192.0.2.5', remote_system=True)),
                         [(self.I, 'wz_ck_rgui_system_off', (), self.FIX)])
        for value in (False, 1, 'true', None):
            self.assertEqual(_rgui(_web(enabled=True, remote_system=value)), [], value)

    def test_open_and_system_one_warning(self):
        self.assertEqual(_rgui(_web(enabled=True, host='192.0.2.5', remote_system=True, **TLS)),
                         [(self.W, 'wz_ck_rgui_open_system', (10093,), self.FIX)])

    def test_never_an_error(self):
        for web in (_web(enabled=True, host='192.0.2.5', remote_system=True), _web(enabled=True, host='::'),
                    _web(enabled=True, host='192.0.2.5', remote_system=True, **TLS)):
            self.assertNotIn(setup_check.LEVEL_ERROR, [lvl for lvl, _k, _a, _f in _rgui(web)])

    def test_check_setup_takes_the_web_cfg(self):
        stations = {'MD1ABC': {'stat_parm_cli': 'USER'}}
        keys = [f.text_key for f in setup_check.check_setup(stations, PORTS, [], 'JO62QM',
                                                            web_cfg=_web(enabled=True, host='192.0.2.5', **TLS))]
        self.assertIn('wz_ck_rgui_open', keys)
        keys = [f.text_key for f in setup_check.check_setup(stations, PORTS, [], 'JO62QM')]
        self.assertNotIn('wz_ck_rgui_open', keys)

    def test_check_popt_cfg_reads_get_web_cfg(self):
        from cfg.web_cfg import normalize_web_cfg

        class Cfg:
            def get_guiPARM_main_param_by_key(self, _k):
                return True

            def get_CFG_aprs_ais(self):
                return {}

            def get_CFG_aprs_igate(self):
                return {}

            def get_BBS_cfg(self):
                return {}

            def get_ft_cfg(self):
                return {}

            def get_CFG_by_key(self, _k):
                return {}

            def get_stat_CFGs(self):
                return {'MD1ABC': {'stat_parm_cli': 'USER'}}

            def get_port_CFGs(self):
                return PORTS

            def get_Beacon_tasks(self):
                return []

            def get_guiCFG_locator(self):
                return 'JO62QM'

            def get_web_cfg(self):
                return normalize_web_cfg({'gui': {'enabled': True, 'host': '192.0.2.5', 'port': 10093,
                                                  'tls_cert': '/x', 'tls_key': '/y', 'remote_system': True}})
        keys = [f.text_key for f in setup_check.check_popt_cfg(Cfg(), uds_partners=None)]
        self.assertIn('wz_ck_rgui_open_system', keys)

    def test_texts_and_fix_button(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_rgui_open', 'wz_ck_rgui_open_system', 'wz_ck_rgui_no_tls', 'wz_ck_rgui_system',
                    'wz_ck_rgui_system_off', 'wz_sc_fix_' + setup_check.FIX_RGUI):
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            self.assertTrue(all(STR_TABLE_WIZARD[key]), key)

    def test_fix_opens_the_remote_gui_page(self):
        from gui.wizard import center_app
        seen = []

        class Win:
            def show_tab(self, tab):
                seen.append(tab)
                return True

        class Manager:
            def open_settings_window(self, key):
                seen.append(key)
                return Win()

            def get_settings_windows(self):
                return []

        class Main:
            toplevel_manager = Manager()
        self.assertIsNotNone(center_app._open_assistant_shown(Main(), setup_check.FIX_RGUI))
        self.assertEqual(seen, ['all_sett', 'remote_gui_settings'])
        from gui.settings import guiSettingsMain
        with open(guiSettingsMain.__file__, encoding='utf-8') as f:
            self.assertIn("'remote_gui_settings'", f.read())


class TestCenterFits(unittest.TestCase):
    """ the new remote GUI hints and their fix button fit the setup center as the R69 APRS hints do (every
    language, every ttk theme, normal and 10 % larger fonts, nothing or each row chosen) """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(lambda: self.root.destroy())
        self.root.withdraw()

    def test_detail_fits(self):
        from tkinter import ttk
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts
        from gui.wizard.center_app import SetupCenter
        result = (setup_check.check_setup({}, {}, [], '')
                  + setup_check._check_remote_gui(_web(enabled=True, host='198.51.100.200', remote_system=True))
                  + setup_check._check_remote_gui(_web(enabled=True, host='198.51.100.200', remote_system=True,
                                                       **TLS))
                  + setup_check._check_remote_gui(_web(enabled=True, host='198.51.100.200', **TLS))
                  + setup_check._check_remote_gui(_web(enabled=True, remote_system=True))
                  + setup_check._check_remote_gui(_web(enabled=False, remote_system=True)))
        self.assertEqual({f.text_key for f in result if f.area == 'web'},
                         {'wz_ck_rgui_open', 'wz_ck_rgui_open_system', 'wz_ck_rgui_no_tls', 'wz_ck_rgui_system',
                          'wz_ck_rgui_system_off'})
        style = ttk.Style(self.root)
        for factor in (1.0, 1.1):
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for theme in [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(11):
                    win = SetupCenter(self.root, lang=lang, check=lambda: result, opener=lambda name: None)
                    try:
                        win.win.geometry('980x660')
                        for iid in [None] + list(win.tree.get_children()):
                            if iid is not None:
                                win.tree.selection_set(iid)
                                win.tree.event_generate('<<TreeviewSelect>>')
                            win.win.update()
                            with self.subTest(factor=factor, theme=theme, lang=lang, row=iid):
                                self.assertEqual(overflow(win.win), [])
                    finally:
                        win.close()


if __name__ == '__main__':
    unittest.main()
