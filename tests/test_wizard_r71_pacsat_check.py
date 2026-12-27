"""
R71 M4 (audit R70, KOORDINATION>PLAN-WIZARD-38): 'Check the setup' says when the PACSAT server or the hole requests
are on but cannot work - server without a port, on a port without a baud rate (ax25/ax25_ft/pacsat/pb_link.baud:
it never sends there) or on a gone port, server without a file in data/ft_pacsat/out/ (only when the count is
known), an invalid send window (cfg.ft_cfg.hours_ok of DEV-FileTransfer, FILETRANSFER>PLAN-WIZARD-1: it then
means never), requests without a port or without reception. Off says nothing. The files are counted by
ax25/ax25_ft/pacsat/pb_tx.out_files (regular files only) in check_popt_cfg, never at import time.
Example values: calls MD<n>xxx, ports from 10093.
"""
import os
import tempfile
import unittest
from unittest import mock

from core.wizard import setup_check

PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC'], 'parm_baud': 1200},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': [], 'parm_baud': 0},
    2: {'parm_PortName': 'Funk2', 'parm_PortTyp': 'KISSSER', 'parm_StationCalls': ['MD1ABC']},
}
PB_KEYS = ('wz_ck_pb_tx_noport', 'wz_ck_pb_tx_nobaud', 'wz_ck_pb_tx_port_gone', 'wz_ck_pb_tx_nofiles',
           'wz_ck_pb_tx_hours', 'wz_ck_pb_req_noport', 'wz_ck_pb_req_no_rx')


def _hours_ok(spec):
    """ stand-in for cfg.ft_cfg.hours_ok of DEV-FileTransfer (R71): '' or a valid 'HH-HH' """
    import re
    spec = str(spec or '').strip()
    return not spec or bool(re.match(r'^([01]?[0-9]|2[0-3])-([01]?[0-9]|2[0-4])$', spec))


def _ft(**kw):
    from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
    cfg = getNew_ft_cfg()
    cfg.update(kw)
    return normalize_ft_cfg(cfg)


def _pb(ft, files=None):
    return [(f.level, f.text_key, f.args, f.fix) for f in setup_check._check_pacsat(ft, PORTS, files)]


class TestServer(unittest.TestCase):
    W, I = setup_check.LEVEL_WARN, setup_check.LEVEL_INFO

    def test_factory_and_off_say_nothing(self):
        self.assertEqual(_pb(_ft(), 0), [])
        self.assertEqual(_pb(_ft(pb_tx_ports=[1, 7], pb_req_ports=[]), 0), [])         # off: ports do not matter

    def test_on_without_port(self):
        self.assertEqual(_pb(_ft(pb_tx_enabled=True), 0),
                         [(self.W, 'wz_ck_pb_tx_noport', (), setup_check.FIX_FILES)])   # no file hint without port

    def test_port_without_baud_or_gone(self):
        self.assertEqual(_pb(_ft(pb_tx_enabled=True, pb_tx_ports=[0]), 3), [])          # 1200 Bd: fine
        self.assertEqual(_pb(_ft(pb_tx_enabled=True, pb_tx_ports=[0, 1, 2, 7]), 3),
                         [(self.W, 'wz_ck_pb_tx_nobaud', (1, 'AXIP'), setup_check.FIX_SETTINGS),
                          (self.W, 'wz_ck_pb_tx_nobaud', (2, 'Funk2'), setup_check.FIX_SETTINGS),
                          (self.W, 'wz_ck_pb_tx_port_gone', (7,), setup_check.FIX_FILES)])

    def test_baud_as_pb_link_reads_it(self):
        for baud, said in ((1200, False), ('9600', False), (0, True), ('', True), (None, True), ('x', True),
                           (-1, True)):
            ports = {0: dict(PORTS[0], parm_baud=baud)}
            keys = [f.text_key for f in setup_check._check_pacsat(_ft(pb_tx_enabled=True, pb_tx_ports=[0]),
                                                                   ports, 1)]
            self.assertEqual('wz_ck_pb_tx_nobaud' in keys, said, baud)

    def test_invalid_send_window(self):
        from cfg import ft_cfg
        raw = dict(_ft(pb_tx_enabled=True, pb_tx_ports=[0]))
        with mock.patch.object(ft_cfg, 'hours_ok', _hours_ok, create=True):
            for spec, said in (('', False), ('22-6', False), ('0-24', False), ('22:00-06:00', True),
                               ('22-6 Uhr', True), ('25-3', True)):
                keys = [f.text_key for f in setup_check._check_pacsat(dict(raw, pb_tx_hours=spec), PORTS, 1)]
                self.assertEqual('wz_ck_pb_tx_hours' in keys, said, spec)
            # server off: the window does not matter
            off = dict(_ft(), pb_tx_hours='22:00-06:00')
            self.assertEqual(setup_check._check_pacsat(off, PORTS, 1), [])
        # the real hours_ok, once it is in cfg.ft_cfg: the same answers as the stand-in
        if hasattr(ft_cfg, 'hours_ok'):
            for spec in ('', '22-6', '0-24', '22:00-06:00', '25-3', '7'):
                self.assertEqual(bool(ft_cfg.hours_ok(spec)), _hours_ok(spec), spec)

    def test_without_hours_ok_nothing_is_said(self):
        from cfg import ft_cfg
        with mock.patch.dict('sys.modules'):
            saved = getattr(ft_cfg, 'hours_ok', None)
            if saved is not None:
                delattr(ft_cfg, 'hours_ok')
            try:
                raw = dict(_ft(pb_tx_enabled=True, pb_tx_ports=[0]), pb_tx_hours='22:00-06:00')
                self.assertEqual(setup_check._check_pacsat(raw, PORTS, 1), [])
            finally:
                if saved is not None:
                    ft_cfg.hours_ok = saved

    def test_no_files(self):
        on = _ft(pb_tx_enabled=True, pb_tx_ports=[0])
        self.assertEqual(_pb(on, 0), [(self.I, 'wz_ck_pb_tx_nofiles', (), setup_check.FIX_FILES)])
        self.assertEqual(_pb(on, 2), [])
        self.assertEqual(_pb(on, None), [])                                              # not known: nothing


class TestRequests(unittest.TestCase):

    def test_requests_without_port_or_reception(self):
        self.assertEqual([k for _l, k, _a, _f in _pb(_ft(pb_req_enabled=True))],
                         ['wz_ck_pb_req_noport', 'wz_ck_pb_req_no_rx'])
        self.assertEqual([k for _l, k, _a, _f in _pb(_ft(pb_req_enabled=True, pb_req_ports=[0]))],
                         ['wz_ck_pb_req_no_rx'])
        self.assertEqual(_pb(_ft(pb_req_enabled=True, pb_req_ports=[0], pb_rx_enabled=True, pb_rx_ports=[0])),
                         [])

    def test_only_true_counts(self):
        raw = {'pb_tx_enabled': 'yes', 'pb_req_enabled': 1, 'pb_tx_ports': [], 'pb_req_ports': []}
        self.assertEqual(setup_check._check_pacsat(raw, PORTS, 0), [])


class TestFromConfig(unittest.TestCase):

    def _cfg(self, ft):
        cfg = mock.Mock()
        cfg.get_guiPARM_main_param_by_key.return_value = True
        cfg.get_CFG_aprs_ais.return_value = {}
        cfg.get_CFG_aprs_igate.return_value = {}
        cfg.get_BBS_cfg.return_value = {}
        cfg.get_ft_cfg.return_value = ft
        cfg.get_CFG_by_key.return_value = {}
        cfg.get_web_cfg.return_value = {}
        cfg.get_stat_CFGs.return_value = {'MD1ABC': {'stat_parm_cli': 'USER'}}
        cfg.get_port_CFGs.return_value = PORTS
        cfg.get_Beacon_tasks.return_value = []
        cfg.get_guiCFG_locator.return_value = 'JO62QM'
        return cfg

    def _keys(self, ft, root):
        from ax25.ax25_ft.pacsat import pb_tx
        with mock.patch.object(pb_tx, 'ROOT', root):
            return [f.text_key for f in setup_check.check_popt_cfg(self._cfg(ft), uds_partners=None)]

    def test_out_folder_counted(self):
        on = _ft(pb_tx_enabled=True, pb_tx_ports=[0])
        with tempfile.TemporaryDirectory() as root:
            self.assertIn('wz_ck_pb_tx_nofiles', self._keys(on, root))                 # no out folder yet
            os.makedirs(os.path.join(root, 'out'))
            with open(os.path.join(root, 'out', '.hidden'), 'w') as f:
                f.write('x')
            os.makedirs(os.path.join(root, 'out', 'sub'))
            self.assertIn('wz_ck_pb_tx_nofiles', self._keys(on, root))                 # no regular file
            with open(os.path.join(root, 'out', 'hello.txt'), 'w') as f:
                f.write('73')
            self.assertNotIn('wz_ck_pb_tx_nofiles', self._keys(on, root))

    def test_server_off_never_reads_the_folder(self):
        from ax25.ax25_ft.pacsat import pb_tx
        with mock.patch.object(pb_tx, 'out_files', side_effect=AssertionError('read')):
            keys = [f.text_key for f in setup_check.check_popt_cfg(self._cfg(_ft()), uds_partners=None)]
        self.assertFalse(set(keys) & set(PB_KEYS))

    def test_read_error_says_nothing(self):
        from ax25.ax25_ft.pacsat import pb_tx
        with mock.patch.object(pb_tx, 'out_files', side_effect=OSError('gone')):
            keys = [f.text_key for f in setup_check.check_popt_cfg(
                self._cfg(_ft(pb_tx_enabled=True, pb_tx_ports=[0])), uds_partners=None)]
        self.assertNotIn('wz_ck_pb_tx_nofiles', keys)

    def test_check_setup_takes_the_ft_cfg(self):
        keys = [f.text_key for f in setup_check.check_setup({'MD1ABC': {'stat_parm_cli': 'USER'}}, PORTS, [], 'JO62QM',
                                                            ft_cfg=_ft(pb_tx_enabled=True, pb_tx_ports=[1]),
                                                            pb_out_files=0)]
        self.assertIn('wz_ck_pb_tx_nobaud', keys)
        self.assertIn('wz_ck_pb_tx_nofiles', keys)


class TestTexts(unittest.TestCase):

    def test_eleven_languages_and_args(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        args = {'wz_ck_pb_tx_nobaud': 2, 'wz_ck_pb_tx_port_gone': 1}
        for key in PB_KEYS:
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            for text in STR_TABLE_WIZARD[key]:
                self.assertTrue(text, key)
                self.assertEqual(text.count('{}'), args.get(key, 0), text)


class TestCenterFits(unittest.TestCase):
    """ the PACSAT hints fit the setup center as the R69/R70 hints do (every language, every ttk theme, normal and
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
        from cfg import ft_cfg
        with mock.patch.object(ft_cfg, 'hours_ok', _hours_ok, create=True):
            result = (setup_check.check_setup({}, {}, [], '')
                      + setup_check._check_pacsat(dict(_ft(pb_tx_enabled=True, pb_tx_ports=[0, 1, 7]),
                                                       pb_tx_hours='22:00-06:00'), PORTS, 0)
                      + setup_check._check_pacsat(_ft(pb_tx_enabled=True, pb_req_enabled=True), PORTS, 0))
        self.assertEqual({f.text_key for f in result if f.area == 'ft'}, set(PB_KEYS))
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
