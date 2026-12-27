"""
R71 (PRIO 93, N128, KOORDINATION): 'Check the setup' looks at the own APRS bulletins (aprs_ais 'aprs_bln_tx',
doc/protokolle/aprs_bulletins.md 7.1). With the master switch on, an active sysop line that never goes out is said:
bad id or text (cfg.schema.aprs_bln.normalize_line drops it), interval outside 4.1 (the factory value applies), no
port, a port that does not exist; user bulletins (ABTX) allowed without a released port. With the master switch off,
one hint that active lines wait. Inactive lines and the factory say nothing. Never an error. The fix button opens
the APRS settings on the page 'Bulletins (send)'.
Example values: calls MD<n>xxx, ports from 10093 where a network port is meant.
"""
import unittest
from unittest import mock

from core.wizard import setup_check

PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
}
BLN_KEYS = ('wz_ck_bln_bad', 'wz_ck_bln_interval', 'wz_ck_bln_noport', 'wz_ck_bln_port_gone',
            'wz_ck_bln_user_noport', 'wz_ck_bln_off')


def _line(**kw):
    line = {'id': '1', 'group': '', 'text': 'Net tonight 20:00 on 438.000', 'ports': [0], 'interval_min': 30,
            'duration_min': 240, 'active': True}
    line.update(kw)
    return line


def _ais(lines, master=True, **kw):
    cfg = {'aprs_bln_tx_active': master, 'aprs_bln_tx': lines, 'aprs_bln_user_tx': False, 'aprs_bln_user_ports': [],
           'aprs_bln_user_allow': [], 'aprs_bln_user_block': [], 'aprs_beacons': {}}
    cfg.update(kw)
    return cfg


def _bln(ais):
    return [(f.level, f.text_key, f.args, f.fix) for f in setup_check._check_aprs_bulletins(ais, PORTS)]


class TestLines(unittest.TestCase):
    W, I, FIX = setup_check.LEVEL_WARN, setup_check.LEVEL_INFO, setup_check.FIX_APRS_BLN

    def test_factory_and_good_lines_say_nothing(self):
        from cfg.schema.aprs_bln import CFG_DEFAULTS
        self.assertEqual(_bln(dict(CFG_DEFAULTS)), [])
        self.assertEqual(_bln({}), [])
        self.assertEqual(_bln(None), [])
        self.assertEqual(_bln(_ais([_line(), _line(id='A', interval_min=60, duration_min=2880, ports=[0, 1]),
                                    _line(id='2', group='CLUB')])), [])

    def test_bad_id_or_text(self):
        for line in (_line(text=''), _line(text='x' * 68), _line(text='pipe | here'), _line(id='?'),
                     _line(id='BLN'), _line(id='A', group='CLUB')):
            with self.subTest(line=line):
                self.assertEqual([k for _l, k, _a, _f in _bln(_ais([line]))], ['wz_ck_bln_bad'])
        self.assertEqual(_bln(_ais([_line(text='')])), [(self.W, 'wz_ck_bln_bad', ('BLN1',), self.FIX)])
        self.assertEqual(_bln(_ais([_line(id='2', group='CLUB', text='')]))[0][2], ('BLN2CLUB',))

    def test_label_never_carries_control_characters(self):
        args = _bln(_ais([_line(id='\x1b[2J', text='')]))[0][2]
        self.assertTrue(all(0x21 <= ord(ch) <= 0x7E for ch in args[0]), args)
        self.assertLessEqual(len(args[0]), 9)
        self.assertEqual(_bln(_ais([_line(id='', text='')]))[0][2], ('?',))

    def test_interval_outside_the_limits(self):
        self.assertEqual(_bln(_ais([_line(interval_min=5)])),
                         [(self.W, 'wz_ck_bln_interval', ('BLN1', 30), self.FIX)])
        self.assertEqual(_bln(_ais([_line(id='A', interval_min=10)])),          # announcements: 30-1440
                         [(self.W, 'wz_ck_bln_interval', ('BLNA', 60), self.FIX)])
        self.assertEqual(_bln(_ais([_line(interval_min='30')])),
                         [(self.W, 'wz_ck_bln_interval', ('BLN1', 30), self.FIX)])
        line = _line()
        del line['interval_min']                                                 # not given: the factory, silently
        self.assertEqual(_bln(_ais([line])), [])

    def test_no_port_or_gone_port(self):
        self.assertEqual(_bln(_ais([_line(ports=[])])), [(self.W, 'wz_ck_bln_noport', ('BLN1',), self.FIX)])
        self.assertEqual(_bln(_ais([_line(ports=['I-NET'])])),                  # never APRS-IS (N128)
                         [(self.W, 'wz_ck_bln_noport', ('BLN1',), self.FIX)])
        self.assertEqual(_bln(_ais([_line(ports=[0, 7])])),
                         [(self.W, 'wz_ck_bln_port_gone', ('BLN1', 7), self.FIX)])

    def test_inactive_lines_say_nothing(self):
        self.assertEqual(_bln(_ais([_line(active=False, text='', ports=[])])), [])
        self.assertEqual(_bln(_ais([_line(active='yes', ports=[])])), [])       # only True is on

    def test_master_off(self):
        self.assertEqual(_bln(_ais([_line(), _line(id='2'), _line(id='3', active=False)], master=False)),
                         [(self.I, 'wz_ck_bln_off', (2,), self.FIX)])
        self.assertEqual(_bln(_ais([_line(text='', ports=[])], master=False)),   # off: no line warning
                         [(self.I, 'wz_ck_bln_off', (1,), self.FIX)])
        self.assertEqual(_bln(_ais([_line(active=False)], master=False)), [])
        self.assertEqual(_bln(_ais([_line()], master='true')), [(self.I, 'wz_ck_bln_off', (1,), self.FIX)])

    def test_user_bulletins_without_port(self):
        self.assertEqual(_bln(_ais([], aprs_bln_user_tx=True)),
                         [(self.W, 'wz_ck_bln_user_noport', (), self.FIX)])
        self.assertEqual(_bln(_ais([], aprs_bln_user_tx=True, aprs_bln_user_ports=[0])), [])
        self.assertEqual(_bln(_ais([], master=False, aprs_bln_user_tx=True)), [])

    def test_never_an_error(self):
        result = _bln(_ais([_line(text=''), _line(id='2', ports=[]), _line(id='3', interval_min=1, ports=[9])],
                           aprs_bln_user_tx=True))
        self.assertEqual({lvl for lvl, _k, _a, _f in result}, {self.W})

    def test_same_reading_as_the_core(self):
        """ the line the check passes is the line normalize_cfg keeps (the core's reading of the config) """
        from cfg.schema.aprs_bln import normalize_cfg
        lines = [_line(), _line(id='2', text=''), _line(id='3', interval_min=5), _line(id='4', ports=[])]
        clean, _bad = normalize_cfg(_ais(lines))
        kept = {('BLN' + ln['id'] + ln['group']) for ln in clean['aprs_bln_tx']}
        bad = {a[0] for _l, k, a, _f in _bln(_ais(lines)) if k == 'wz_ck_bln_bad'}
        self.assertEqual(kept & bad, set())
        self.assertEqual(kept | bad, {'BLN1', 'BLN2', 'BLN3', 'BLN4'})


class TestWiring(unittest.TestCase):

    def test_check_setup_and_popt_cfg(self):
        ais = _ais([_line(ports=[])])
        keys = [f.text_key for f in setup_check.check_setup({'MD1ABC': {'stat_parm_cli': 'USER'}}, PORTS, [],
                                                            'JO62QM', aprs_ais=ais)]
        self.assertIn('wz_ck_bln_noport', keys)
        cfg = mock.Mock()
        cfg.get_guiPARM_main_param_by_key.return_value = True
        cfg.get_CFG_aprs_ais.return_value = ais
        cfg.get_CFG_aprs_igate.return_value = {}
        cfg.get_BBS_cfg.return_value = {}
        cfg.get_ft_cfg.return_value = {}
        cfg.get_CFG_by_key.return_value = {}
        cfg.get_web_cfg.return_value = {}
        cfg.get_stat_CFGs.return_value = {'MD1ABC': {'stat_parm_cli': 'USER'}}
        cfg.get_port_CFGs.return_value = PORTS
        cfg.get_Beacon_tasks.return_value = []
        cfg.get_guiCFG_locator.return_value = 'JO62QM'
        self.assertIn('wz_ck_bln_noport', [f.text_key for f in setup_check.check_popt_cfg(cfg, uds_partners=None)])

    def test_fix_opens_the_bulletin_page(self):
        from gui.wizard import aprs_app, center_app
        with mock.patch.object(aprs_app, 'open_aprs_bulletins', return_value='page') as opener:
            self.assertEqual(center_app._open_assistant_shown(object(), setup_check.FIX_APRS_BLN), 'page')
        opener.assert_called_once()

    def test_texts(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        args = {'wz_ck_bln_bad': ('BLN1',), 'wz_ck_bln_interval': ('BLN1', 30), 'wz_ck_bln_noport': ('BLN1',),
                'wz_ck_bln_port_gone': ('BLN1', 7), 'wz_ck_bln_user_noport': (), 'wz_ck_bln_off': (2,)}
        for key in BLN_KEYS + ('wz_sc_fix_' + setup_check.FIX_APRS_BLN,):
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            for text in STR_TABLE_WIZARD[key]:
                self.assertTrue(text, key)
                if key in args:
                    shown = text.format(*args[key])
                    self.assertNotIn('{', shown.replace('| ~ {', ''), shown)
        for text in STR_TABLE_WIZARD['wz_ck_bln_bad']:
            self.assertIn('| ~ {', text.format('BLN1'))


class TestCenterFits(unittest.TestCase):
    """ the bulletin hints fit the setup center as the other hints do (every language, every ttk theme, normal and
    10 % larger fonts, nothing or each row chosen) """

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
                  + setup_check._check_aprs_bulletins(_ais([_line(id='2', group='CLUB', text=''),
                                                            _line(id='3', interval_min=1, ports=[0, 7]),
                                                            _line(id='4', ports=[])], aprs_bln_user_tx=True), PORTS)
                  + setup_check._check_aprs_bulletins(_ais([_line()], master=False), PORTS))
        self.assertEqual({f.text_key for f in result if f.text_key.startswith('wz_ck_bln_')}, set(BLN_KEYS))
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
