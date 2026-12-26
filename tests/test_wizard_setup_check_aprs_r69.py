"""
R69 L7 (DEV-APRS/berichte/BEFUND_R69_APRS_NEULING.md, with L2-L6): 'Check the setup' looks at the own APRS beacons.
A beacon that is on but cannot go out gets a hint - no port, interval 0, no symbol, no position (0/0 and no valid
locator), the global beacon switch off, only AXIP ports with no target; a beacon set up but off gets an info. Rules
agreed with DEV-APRS (APRS>PLAN-WIZARD-4/-5: I-NET is a port, the position falls back to the locator). Nothing is
changed or sent. Counter-checks: a good beacon (as the APRS assistant saves it) gives no hint. Example values: calls MD<n>xxx, ports from 10093.
"""
import copy
import unittest
from unittest import mock

from core.wizard import setup_check
from core.wizard.setup_check import check_setup

STATIONS = {'MD1ABC': {'stat_parm_cli': 'USER'}}
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 8001),
        'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093),
        'parm_StationCalls': ['MD1ABC'], 'parm_axip_Multicast': False},
}
# as core/wizard/aprs_wizard.apply saves it (ports as numbers, port 0 is a port)
GOOD = dict(be_from='MD1ABC', be_enabled=True, be_ports=[0], be_symbol='/-', be_text='PoPT',
            be_scheduler_cfg={'repeat_min': 30, 'set_interval': True})
POSITION = {'ais_lat': 52.27, 'ais_lon': 13.38}
APRS_KEYS = ('wz_ck_aprs_no_port', 'wz_ck_aprs_interval', 'wz_ck_aprs_no_symbol', 'wz_ck_aprs_pos_zero',
             'wz_ck_aprs_axip', 'wz_ck_beacon_switch_off', 'wz_ck_aprs_off')


def _ais(*beacons, **values):
    ais = dict(POSITION, aprs_beacons={b.get('be_from', 'NOCALL') + str(i): b for i, b in enumerate(beacons)})
    ais.update(values)
    return ais


def _aprs(findings):
    return [(f.text_key, f.args) for f in findings if f.text_key in APRS_KEYS]


def _run(*beacons, ports=PORTS, switch=True, routing_on=False, locator='JO62QM', **ais_values):
    return check_setup(STATIONS, copy.deepcopy(ports), [], locator, switch, _ais(*beacons, **ais_values),
                       routing_on=routing_on)


class TestGoodAndOff(unittest.TestCase):
    def test_good_beacon_no_hint(self):
        self.assertEqual(check_setup(STATIONS, PORTS, [], 'JO62QM', True, _ais(GOOD)), [])

    def test_ports_as_text_count_too(self):        # as the APRS settings save them today (F2): '0' is port 0
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=['0']))), [])

    def test_off_only_the_info(self):              # counter-check: the planner runs neither, only 'off' is said
        bad = dict(be_ports=[], be_symbol='', be_scheduler_cfg={'repeat_min': 0, 'set_interval': True})
        self.assertEqual(_aprs(_run(dict(GOOD, be_enabled=False, **bad), ais_lat=0.0, ais_lon=0.0, switch=False,
                                    locator='')), [('wz_ck_aprs_off', ('MD1ABC',))])
        finding = [f for f in _run(dict(GOOD, be_enabled=False)) if f.text_key == 'wz_ck_aprs_off'][0]
        self.assertEqual(finding.level, setup_check.LEVEL_INFO)
        self.assertEqual(_aprs(_run(dict(GOOD, be_from='NOCALL', **bad), ais_lat=0.0, ais_lon=0.0, switch=False,
                                    locator='')), [])

    def test_inet_is_a_port(self):                 # DEV-APRS: APRS-IS counts, also alone
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=['I-NET']))), [])
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=[1, 'I-NET']))), [])        # no AXIP hint either

    def test_no_aprs_config_no_hint(self):
        self.assertEqual(_aprs(check_setup(STATIONS, PORTS, [], 'JO62QM', True, None)), [])
        self.assertEqual(_aprs(check_setup(STATIONS, PORTS, [], 'JO62QM', True, {'aprs_beacons': 'x'})), [])


class TestHints(unittest.TestCase):
    def test_on_without_port(self):
        for ports in ([], None, [7], ['x']):
            with self.subTest(ports=ports):
                self.assertEqual(_aprs(_run(dict(GOOD, be_ports=ports))), [('wz_ck_aprs_no_port', ('MD1ABC',))])
        finding = [f for f in _run(dict(GOOD, be_ports=[])) if f.text_key == 'wz_ck_aprs_no_port'][0]
        self.assertEqual((finding.level, finding.fix), (setup_check.LEVEL_ERROR, setup_check.FIX_APRS))

    def test_interval_zero(self):
        self.assertEqual(_aprs(_run(dict(GOOD, be_scheduler_cfg={'repeat_min': 0, 'set_interval': True}))),
                         [('wz_ck_aprs_interval', ('MD1ABC',))])
        self.assertEqual(_aprs(_run(dict(GOOD, be_scheduler_cfg={}))), [('wz_ck_aprs_interval', ('MD1ABC',))])
        # counter-check: planned by time of day, not by interval
        self.assertEqual(_aprs(_run(dict(GOOD, be_scheduler_cfg={'repeat_min': 0, 'set_interval': False}))), [])

    def test_no_symbol(self):
        self.assertEqual(_aprs(_run(dict(GOOD, be_symbol=''))), [('wz_ck_aprs_no_symbol', ('MD1ABC',))])

    def test_no_position_once(self):
        two = dict(GOOD, be_from='MD1ABC-9')
        self.assertEqual(_aprs(_run(GOOD, two, ais_lat=0.0, ais_lon=0.0, locator='')), [('wz_ck_aprs_pos_zero', ())])
        self.assertEqual(_aprs(_run(GOOD, ais_lat=None, ais_lon='', locator='JO6')), [('wz_ck_aprs_pos_zero', ())])
        # counter-checks: on the meridian; the locator (own or ais_loc) gives the position (DEV-APRS L5)
        self.assertEqual(_aprs(_run(GOOD, ais_lat=0.0, ais_lon=13.38, locator='')), [])
        self.assertEqual(_aprs(_run(GOOD, ais_lat=0.0, ais_lon=0.0, locator='JO62QM')), [])
        self.assertEqual(_aprs(_run(GOOD, ais_lat=0.0, ais_lon=0.0, locator='', ais_loc='JO62QM')), [])

    def test_global_switch_off(self):
        self.assertEqual(_aprs(_run(GOOD, switch=False)), [('wz_ck_beacon_switch_off', ())])
        self.assertEqual(_aprs(_run(GOOD, switch=True)), [])

    def test_axip_without_target(self):
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=[1]))), [('wz_ck_aprs_axip', ('MD1ABC',))])
        # counter-checks: a second port that is no AXIP port, multicast, routing links
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=[0, 1]))), [])
        multicast = copy.deepcopy(PORTS)
        multicast[1]['parm_axip_Multicast'] = True
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=[1]), ports=multicast)), [])
        self.assertEqual(_aprs(_run(dict(GOOD, be_ports=[1]), routing_on=True)), [])

    def test_errors_first_and_texts(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        out = _run(dict(GOOD, be_ports=[], be_symbol='', be_scheduler_cfg={'repeat_min': 0}), ais_lat=0, ais_lon=0,
                   locator='')
        self.assertEqual({k for k, _a in _aprs(out)},
                         {'wz_ck_aprs_no_port', 'wz_ck_aprs_no_symbol', 'wz_ck_aprs_interval', 'wz_ck_aprs_pos_zero'})
        levels = [f.level for f in out]
        self.assertEqual(levels, sorted(levels, key=setup_check.LEVELS.index))
        for f in out:
            row = STR_TABLE_WIZARD[f.text_key]
            self.assertEqual(len(row), 11)
            for text in row:
                self.assertEqual(text.count('{}'), len(f.args), f.text_key)
            if f.fix:
                self.assertEqual(len(STR_TABLE_WIZARD['wz_sc_fix_' + f.fix]), 11)

    def test_nothing_changed(self):
        ais = _ais(dict(GOOD, be_ports=[], be_symbol=''), ais_lat=0.0, ais_lon=0.0)
        before = copy.deepcopy(ais)
        check_setup(STATIONS, PORTS, [], 'JO62QM', False, ais)
        self.assertEqual(ais, before)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_translated(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_aprs_no_port', 'wz_ck_aprs_interval', 'wz_ck_aprs_no_symbol', 'wz_ck_aprs_pos_zero',
                    'wz_ck_aprs_axip', 'wz_ck_aprs_off', 'wz_sc_fix_aprs'):
            row = STR_TABLE_WIZARD[key]
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))
                self.assertEqual([i for i, t in enumerate(row) if i > 1 and t == row[1]], [])     # not English copied


class TestFromConfig(unittest.TestCase):
    def cfg(self, routing):
        cfg = mock.Mock()
        cfg.get_guiPARM_main_param_by_key.return_value = True
        cfg.get_CFG_aprs_ais.return_value = _ais(dict(GOOD, be_ports=[1]))
        cfg.get_CFG_aprs_igate.return_value = {}
        cfg.get_BBS_cfg.return_value = {}
        cfg.get_ft_cfg.return_value = {}
        cfg.get_CFG_by_key.side_effect = lambda key: routing if key == 'routing' else {}
        cfg.get_stat_CFGs.return_value = STATIONS
        cfg.get_port_CFGs.return_value = copy.deepcopy(PORTS)
        cfg.get_Beacon_tasks.return_value = []
        cfg.get_guiCFG_locator.return_value = 'JO62QM'
        return cfg

    def test_reads_routing_switch(self):
        self.assertEqual(_aprs(setup_check.check_popt_cfg(self.cfg({'enabled': False}))),
                         [('wz_ck_aprs_axip', ('MD1ABC',))])
        self.assertEqual(_aprs(setup_check.check_popt_cfg(self.cfg({'enabled': True}))), [])



class TestCenterFits(unittest.TestCase):
    """ the setup center shows each hint in full below the list (and its fix button) without a cut: every
    language, every ttk theme, normal and 10 % larger fonts, the window as on 1280x720, nothing or each row
    chosen. Found here: the window needed 661 of 660 px at +10 % in classic, a two-line hint cut the tiles; the fix
    button now sits beside the list, the hint has the full width, tile titles wrap (gui/wizard/center_app.py). """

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
        result = (check_setup({}, {}, [], '')
                  + _run(dict(GOOD, be_ports=[], be_symbol='', be_scheduler_cfg={'repeat_min': 0}), switch=False,
                         ais_lat=0, ais_lon=0, locator='') + _run(dict(GOOD, be_ports=[1]))
                  + _run(dict(GOOD, be_enabled=False)))
        self.assertEqual({k for k, _a in _aprs(result)}, set(APRS_KEYS))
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
