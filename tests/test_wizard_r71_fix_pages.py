"""
R71 gap audit before the candidate (KOORDINATION, DEV-GUI): the fix button of the setup center opens the page that
fixes a finding.
- L1: the NET/ROM IP findings (PRIO 105) have their own fix code FIX_ROUTING: the routing window, Configuration > IP
  (they had FIX_SETTINGS: the settings window, which has no such page).
- L2 and the older settings findings: FIX_SETTINGS opens the settings window on the page of the finding's area
  (station, port, beacon, aprs, ft) instead of the page shown last.
The checks also take frozen snapshots (core.ui_port.plain.freeze: MappingProxyType / tuple), as a facade hands them.
Example values: calls MD<n>xxx, addresses from 10.0.0.x, ports from 10093.
"""
import ast
import os
import unittest
from unittest import mock

from core.ui_port.plain import freeze
from core.wizard import setup_check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NRIP_KEYS = ('wz_ck_nrip_kernel_off', 'wz_ck_nrip_bits', 'wz_ck_nrip_no_nets', 'wz_ck_nrip_wide_net',
             'wz_ck_nrip_no_port', 'wz_ck_nrip_low_port')


def _ip(kernel_on=False, bits=32, nets=(), servers=None):
    return {'kernel': {'enabled': kernel_on, 'ip': '10.0.0.2' if kernel_on else '', 'bits': bits},
            'allowed_nets': list(nets),
            'servers': servers if servers is not None else {'pop3': {'on': True, 'port': 10093}}}


def _strings(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as fh:
        src = fh.read()
    return {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


class TestNetromIpFixCode(unittest.TestCase):

    def _found(self, ip_cfg):
        return {f.text_key: f for f in setup_check._check_netrom_ip(freeze(ip_cfg))}

    def test_every_nrip_finding_opens_the_routing_window(self):
        found = {}
        found.update(self._found(_ip()))                                        # kernel off, no nets
        found.update(self._found(_ip(kernel_on=True, bits=24, nets=['10.0.0.0/7'],
                                     servers={'pop3': {'on': True, 'port': 0}, 'smtp': {'on': True, 'port': 25}})))
        self.assertEqual(sorted(found), sorted(NRIP_KEYS))
        for key, finding in found.items():
            self.assertEqual(finding.fix, setup_check.FIX_ROUTING, key)
            self.assertEqual(finding.area, 'routing', key)

    def test_frozen_snapshot_checked_like_a_dict(self):
        """ a MappingProxyType of the routing config is checked (it was not a dict: nothing was said) """
        plain = [(f.text_key, f.args) for f in setup_check._check_netrom_ip(_ip())]
        frozen = [(f.text_key, f.args) for f in setup_check._check_netrom_ip(freeze(_ip()))]
        self.assertTrue(plain)
        self.assertEqual(frozen, plain)

    def test_check_popt_cfg_with_frozen_routing(self):
        cfg = mock.Mock()
        cfg.get_CFG_by_key.return_value = freeze({'enabled': True, 'ip': _ip()})
        cfg.get_CFG_aprs_ais.return_value = {}
        cfg.get_CFG_aprs_igate.return_value = {}
        cfg.get_BBS_cfg.return_value = {}
        cfg.get_ft_cfg.return_value = {}
        cfg.get_web_cfg.return_value = None
        cfg.get_stat_CFGs.return_value = freeze({'MD2ABC': {'stat_parm_cli': 'USER'}})
        cfg.get_port_CFGs.return_value = freeze({})
        cfg.get_Beacon_tasks.return_value = freeze([])
        cfg.get_guiCFG_locator.return_value = ''
        with mock.patch.object(setup_check, 'host_ip_forward', return_value=False):
            found = {f.text_key: f.fix for f in setup_check.check_popt_cfg(cfg, beacon_switch=True)}
        self.assertEqual(found.get('wz_ck_nrip_kernel_off'), setup_check.FIX_ROUTING)
        self.assertEqual(found.get('wz_ck_no_port'), setup_check.FIX_PORT)

    def test_button_text_in_every_language(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        texts = STR_TABLE_WIZARD['wz_sc_fix_routing']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts))

    def test_hidden_node_module_left_to_the_manager(self):
        """ no wizard tile 'routing' (gui_modules.OWNER['wizard'] holds tiles only): with the module node hidden
        ToplevelManager.open_RoutingTab_win shows the module hint itself """
        from gui import gui_modules
        self.assertIsNone(gui_modules.module_of('wizard', setup_check.FIX_ROUTING))
        src = _strings('gui/guiMain/guiMain_ToplevelManager.py')
        self.assertIn('routing', src)


class TestFixTarget(unittest.TestCase):

    def test_settings_findings_name_their_page(self):
        from gui.wizard import center_app
        expect = {'station': 'stat_settings', 'port': 'port', 'beacon': 'beacon_settings', 'aprs': 'port',
                  'ft': 'port'}
        for area, page in expect.items():
            finding = setup_check.Finding(setup_check.LEVEL_WARN, 'wz_x', (), setup_check.FIX_SETTINGS, area)
            self.assertEqual(center_app.fix_target(finding), f'settings:{page}', area)

    def test_other_fixes_unchanged(self):
        from gui.wizard import center_app
        f = setup_check.Finding
        self.assertEqual(center_app.fix_target(f('warn', 'k', (), setup_check.FIX_FILES, 'ft')), 'files')
        self.assertEqual(center_app.fix_target(f('warn', 'k', (), setup_check.FIX_ROUTING, 'routing')), 'routing')
        self.assertEqual(center_app.fix_target(f('warn', 'k', (), setup_check.FIX_SETTINGS, 'other')), 'settings')
        self.assertEqual(center_app.fix_target(f('warn', 'k', (), '', 'aprs')), '')

    def test_real_findings_of_every_area(self):
        """ the findings check_setup gives for station, port, beacon, aprs and ft, from frozen input """
        from gui.wizard import center_app
        ports = {1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': ['MD2XYZ'],
                     'parm_baud': 0}}
        beacons = [{'own_call': 'MD2ABC', 'dest_call': 'BEACON', 'port_id': 9, 'text': 'x', 'is_enabled': True,
                    'repeat_time': 30, 'move_time': 0}]
        ais = {'ais_active': True, 'aprs_beacons': {'MD2ABC': {'be_enabled': True, 'be_ports': [1], 'be_symbol': '-',
                                                               'be_scheduler_cfg': {'repeat_min': 30}}}}
        result = setup_check.check_setup(freeze({'MD2ABC': {'stat_parm_cli': 'USER'}}), freeze(ports),
                                         freeze(beacons), '', True, freeze(ais), None, None, None,
                                         freeze({'pb_tx_enabled': True, 'pb_tx_ports': [1]}), False, None, 3)
        targets = {f.area: center_app.fix_target(f) for f in result if f.fix == setup_check.FIX_SETTINGS}
        for area in ('station', 'port', 'ft'):
            self.assertEqual(targets.get(area), 'settings:' + center_app.SETTINGS_PAGES[area], (area, targets))

    def test_pages_exist(self):
        """ guards a rename: the page keys are pages of the settings window, the area and the section exist """
        from gui.wizard import center_app
        pages = _strings('gui/settings/guiSettingsMain.py')
        for page in set(center_app.SETTINGS_PAGES.values()):
            self.assertIn(page, pages)
        self.assertIn(center_app.ROUTING_AREA, _strings('gui/routing/routing_window.py'))
        self.assertIn(center_app.ROUTING_PAGE, _strings('gui/routing/tab_config.py'))


class TestOpeners(unittest.TestCase):

    def _gui(self, windows):
        gui = mock.MagicMock()
        gui.toplevel_manager.open_settings_window.return_value = None
        gui.toplevel_manager.get_settings_windows.return_value = windows
        return gui

    def test_settings_page_opened(self):
        from gui.wizard import center_app
        win = mock.Mock()
        win.show_tab.return_value = True
        gui = self._gui([win])
        self.assertIs(center_app._open_assistant_shown(gui, 'settings:stat_settings'), win)
        gui.toplevel_manager.open_settings_window.assert_called_once_with('all_sett')
        win.show_tab.assert_called_once_with('stat_settings')

    def test_hidden_page_opens_the_window_as_before(self):
        from gui.wizard import center_app
        win = mock.Mock()
        win.show_tab.return_value = False                   # page of a hidden module
        gui = self._gui([win])
        center_app._open_assistant_shown(gui, 'settings:beacon_settings')
        self.assertEqual(gui.toplevel_manager.open_settings_window.call_args_list,
                         [mock.call('all_sett'), mock.call('all_sett')])

    def test_routing_fix_opens_configuration_ip(self):
        from gui.wizard import center_app
        gui = mock.MagicMock()
        out = center_app._open_assistant_shown(gui, setup_check.FIX_ROUTING)
        gui.toplevel_manager.open_RoutingTab_win.assert_called_once_with('config', select='ip')
        self.assertIs(out, gui.toplevel_manager.routingTab_win)

    def test_config_tab_selects_the_section(self):
        from gui.routing.tab_config import ConfigTab
        tab = mock.Mock()
        tab._pages = {'ip': 'IPFRAME', 'params': 'P'}
        self.assertTrue(ConfigTab.select_item(tab, 'ip'))
        tab._nb.select.assert_called_once_with('IPFRAME')
        self.assertFalse(ConfigTab.select_item(tab, 'nothing'))
        self.assertEqual(tab._nb.select.call_count, 1)


class TestSetupCenterButton(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.opened = []

    def tearDown(self):
        self.root.destroy()

    def test_fix_button(self):
        from gui.wizard.center_app import SetupCenter
        result = [setup_check.Finding(setup_check.LEVEL_WARN, 'wz_ck_nrip_kernel_off', ('pop3',),
                                      setup_check.FIX_ROUTING, 'routing'),
                  setup_check.Finding(setup_check.LEVEL_WARN, 'wz_ck_station_no_port', ('MD2ABC',),
                                      setup_check.FIX_SETTINGS, 'station')]
        win = SetupCenter(self.root, lang=1, check=lambda: result, opener=self.opened.append)
        self.root.update_idletasks()
        items = list(win.tree.get_children())
        self.assertEqual(len(items), 2)
        texts = []
        for item in items:
            win.tree.selection_set(item)
            win.tree.event_generate('<<TreeviewSelect>>')
            self.root.update()
            texts.append(str(win.fix_button.cget('text')))
            win.fix()
        self.assertEqual(sorted(self.opened), ['routing', 'settings:stat_settings'])
        self.assertIn('Routing › IP', texts)
        self.assertIn('Settings', texts)


if __name__ == '__main__':
    unittest.main()
