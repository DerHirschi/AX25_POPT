"""PRIO 68 BS2: BBS settings window - one save path (BBS.apply_cfg / apply_offline), error lines naming the
field, OK/Save/Cancel, tabs General and Ports as views of the models of DEV-BBS, no scrolling at 1280x720.
Calls MD<n>xxx only. Tk tests need a display (xvfb) and are skipped without."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg, getNew_BBS_Port_cfg
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from bbs_settings_link import DirectLink, open_settings_main


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


def _cfg(**kw):
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BBS', sysop='MD2XYZ', regio='#TST.DEU.EU', local_dist=['LOCAL'], single_auto_conn=True)
    cfg.update(kw)
    return cfg


class FakePoptCfg:
    """ the parts of POPT_CFG that bbs_cfg_check.prepare/apply_offline and the ports tab read """
    def __init__(self, bbs_cfg=None, ports=None):
        self.bbs_cfg = bbs_cfg or {}
        self.ports = ports if ports is not None else {0: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'TST2m'},
                                                      1: {'parm_PortTyp': 'TELNET'}}
        self.saved = None
        self.save_requests = 0

    def get_BBS_cfg(self):
        return self.bbs_cfg

    def get_port_CFGs(self):
        return self.ports

    def get_stat_CFG_keys(self):
        return ['MD3STA']

    def set_BBS_cfg(self, cfg):
        self.saved = cfg

    def request_save(self):
        self.save_requests += 1


# --------------------------------------------------------------------------- Tk-free
class TestSavePath(unittest.TestCase):
    """ BBS-116: the one save path is the command bbs.cfg_apply (bbs/bbs_ui_port_settings.py) """
    @staticmethod
    def apply(cfg, bbs):
        res = DirectLink(bbs).request('bbs.cfg_apply', cfg=cfg).poll()
        assert res[0] == 'ok', res
        return res[1]['ok'], [bss.wire_error(e) for e in res[1]['errors']], res[1]['note']

    def test_running_bbs_apply_cfg(self):
        bbs = mock.Mock()
        bbs.apply_cfg.return_value = (True, [], False)
        self.assertEqual(self.apply({'user': 'MD1BBS'}, bbs), (True, [], ''))
        bbs.apply_cfg.assert_called_once_with({'user': 'MD1BBS'})

    def test_pending_and_errors(self):
        bbs = mock.Mock()
        bbs.apply_cfg.return_value = (True, [], True)
        self.assertEqual(self.apply({}, bbs)[2], 'bbs_apply_pending')
        bbs.apply_cfg.return_value = (False, [('user', 'bbs_err_call', 'X')], False)
        self.assertEqual(self.apply({}, bbs), (False, [('user', 'bbs_err_call', 'X')], ''))
        bbs.apply_cfg.return_value = (False, [('1.conn_limit', 'bbs_err_range', (11, 1, 10))], False)
        self.assertEqual(self.apply({}, bbs)[1], [('1.conn_limit', 'bbs_err_range', (11, 1, 10))])   # args again

    def test_offline(self):
        popt = FakePoptCfg()
        with mock.patch('cfg.popt_config.POPT_CFG', popt):
            ok, errors, note = self.apply(_cfg(), None)
        self.assertTrue(ok, errors)
        self.assertEqual(note, 'bbs_apply_offline')
        self.assertEqual(popt.saved['user'], 'MD1BBS')
        self.assertEqual(popt.save_requests, 1)
        popt = FakePoptCfg()
        with mock.patch('cfg.popt_config.POPT_CFG', popt):
            ok, errors, note = self.apply(_cfg(user='NOCALL'), None)
        self.assertFalse(ok)
        self.assertIsNone(popt.saved)                                   # nothing set on an error
        self.assertEqual(errors[0][0], 'user')

    def test_tab_of_field(self):
        self.assertEqual(bss.tab_of('regio'), 'general_settings')
        self.assertEqual(bss.tab_of('0.send_limit'), 'fwd_port_settings')
        self.assertEqual(bss.tab_of('MD2BBS.port_id'), 'fwd_settings')
        self.assertEqual(bss.tab_of('MD2BBS.pn_fwd_h_out'), 'routing_settings')
        self.assertEqual(bss.first_tab([('1.conn_limit', 'bbs_err_range', 11)]), 'fwd_port_settings')
        self.assertEqual(bss.first_tab([]), '')

    def test_error_lines_name_the_field(self):
        line = bss.error_line(('MD2BBS.axip_add', 'bbs_err_axip_port', 70000), 1)
        self.assertTrue(line.startswith('MD2BBS · '), line)
        self.assertIn('70000', line)
        line = bss.error_line(('0.send_limit', 'bbs_err_range', 2000), 0)
        self.assertTrue(line.startswith('Port 0 · '), line)
        self.assertIn('2000', line)
        line = bss.error_line(('regio', 'bbs_err_regio_short', ('#X',)), 1)     # args as tuple
        self.assertIn('#X', line)
        lines = bss.error_lines([('user', 'bbs_err_call', str(i)) for i in range(12)], 1)
        self.assertEqual(len(lines), bss.MAX_LINES + 1)
        self.assertEqual(lines[-1], '+4')

    def test_texts_de_en(self):
        from fnc.str_fnc import get_strTab
        keys = ['bbs_lbl_user', 'bbs_lbl_sysop', 'bbs_lbl_regio', 'bbs_lbl_enable_fwd', 'bbs_lbl_auto_conn',
                'bbs_lbl_bin_mode', 'bbs_lbl_pn_auto_path', 'bbs_pn_auto_path_0', 'bbs_pn_auto_path_1',
                'bbs_pn_auto_path_2', 'bbs_grp_box', 'bbs_grp_fwd', 'bbs_grp_local', 'bbs_grp_block', 'bbs_grp_mid',
                'bbs_mid_now', 'bbs_mid_set', 'bbs_mid_confirm', 'bbs_mid_no_bbs', 'bbs_lbl_port',
                'bbs_lbl_block_time', 'bbs_lbl_send_limit', 'bbs_lbl_conn_limit', 'bbs_ports_none',
                'bbs_apply_pending', 'bbs_apply_offline', 'bbs_apply_errors', 'cfg_discard_changes',
                'cfg_settings_not_saved', 'bbs_lbl_web_bl_dist', 'bbs_grp_web', 'bbs_web_bl_dist_empty']
        missing = [k for k in keys for lang in (0, 1) if get_strTab(k, lang, warning=False) in ('', k)]
        if missing:
            self.skipTest(f'texts not yet in string_tab_bbs (DEV-BBS, MULTICAST>BBS-3): {sorted(set(missing))}')
        self.assertEqual(get_strTab('bbs_mid_confirm', 0).count('{}'), 1)


# --------------------------------------------------------------------------- tabs (Tk)
class _TabBase(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.nb = ttk.Notebook(self.root)


class TestGeneralTab(_TabBase):
    def _tab(self, cfg, bbs=None):
        from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
        self.cfg = cfg
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.cfg, get_bbs_link=lambda: DirectLink(bbs))
        return BBSGeneralSettings(self.nb, root_win)

    def test_no_change_after_load(self):
        tab = self._tab(_cfg(local_dist=['local', 'LOCAL']))      # not normalized in the file: still no change
        self.assertFalse(tab.has_changes())
        tab._vars['regio'].set('#HH.DEU.EU')
        self.assertTrue(tab.has_changes())

    def test_wrong_call_writes_nothing_and_says_it(self):
        tab = self._tab(_cfg())
        tab._vars['user'].set('MD1BBS-99')
        tab._vars['regio'].set('#HH.DEU.EU')
        self.assertFalse(tab.save_config())
        self.assertEqual(self.cfg['user'], 'MD1BBS')
        self.assertEqual(self.cfg['regio'], '#TST.DEU.EU')         # the window saves nothing of a tab with errors
        self.assertTrue(tab.error_lines())
        self.assertIn('MD1BBS-99', tab.error_lines()[0])

    def test_save_into_window_copy(self):
        tab = self._tab(_cfg(extra_key='kept'))
        tab._vars['regio'].set('#hh.deu.eu')
        tab._vars['enable_fwd'].set(False)
        tab._vars['block_call'].set('md9spm, MD9SPM')
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg['regio'], '#HH.DEU.EU')
        self.assertFalse(self.cfg['enable_fwd'])
        self.assertEqual(self.cfg['block_call'], ['MD9SPM'])
        self.assertTrue(self.cfg['single_auto_conn'])              # not shown, kept
        self.assertEqual(self.cfg['extra_key'], 'kept')
        tab.saved()
        self.assertFalse(tab.has_changes())

    def test_web_bl_dist(self):
        """ coordination 21.12.: list of the distributors the web may send bulletins to; empty = none """
        self.assertEqual(_cfg()['web_bl_dist'], [])                # default since r39 (DEV-BBS 6bdf732b)
        old = _cfg()
        del old['web_bl_dist']                                      # a config saved before that default
        tab = self._tab(old)
        self.assertEqual(tab._vars['web_bl_dist'].get(), '')
        tab.save_config()
        self.assertNotIn('web_bl_dist', self.cfg)                  # not in the config yet and left empty: stays out
        tab._vars['web_bl_dist'].set('deu eu, DEU')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config(), tab.errors)
        self.assertEqual(self.cfg['web_bl_dist'], ['DEU', 'EU'])
        tab._vars['web_bl_dist'].set('DEU ?!')
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], 'web_bl_dist')
        self.assertEqual(self.cfg['web_bl_dist'], ['DEU', 'EU'])
        self.assertIn('?!', tab.error_lines()[0])

    def test_pn_auto_path_choice(self):
        tab = self._tab(_cfg(pn_auto_path=1))
        texts = list(tab._pn_choice)
        tab._vars['pn_auto_path'].set(texts[2])
        tab.save_config()
        self.assertEqual(self.cfg['pn_auto_path'], 2)
        tab = self._tab(_cfg(pn_auto_path=7))                      # newer version: kept until changed
        tab.save_config()
        self.assertEqual(self.cfg['pn_auto_path'], 7)

    def test_mid_without_bbs_greyed(self):
        tab = self._tab(_cfg(), bbs=None)
        self.assertIn('disabled', tab._mid_btn.state())
        tab._set_mid()                                             # nothing happens, no error

    def test_mid_only_after_yes(self):
        bbs = mock.Mock()
        bbs.get_bid.return_value = 41
        tab = self._tab(_cfg(), bbs=bbs)
        self.assertEqual(tab._mid_var.get(), '41')
        tab._mid_var.set('500')
        target = 'gui.bbs_gui.bbs_settings.guiBBS_General_Settings.messagebox.askyesno'
        with mock.patch(target, return_value=False) as ask:
            tab._set_mid()
        ask.assert_called_once()
        bbs.set_bid.assert_not_called()
        with mock.patch(target, return_value=True):
            tab._set_mid()
        bbs.set_bid.assert_called_once_with(500)
        tab._mid_var.set('x')
        tab._set_mid()                                             # no number: no question, no set
        self.assertEqual(bbs.set_bid.call_count, 1)


class TestPortsTab(_TabBase):
    def _tab(self, cfg, popt=None):
        from gui.bbs_gui.bbs_settings.guiBBS_fwdPort_Settings import BBS_FWD_PortSettings
        self.cfg = cfg
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.cfg)
        return BBS_FWD_PortSettings(self.nb, root_win, popt_cfg=popt or FakePoptCfg())

    def test_radio_ports_only_hidden_kept(self):
        hidden = dict(getNew_BBS_Port_cfg(), send_limit=99, extra='kept')
        tab = self._tab(_cfg(fwd_port_cfg={1: hidden}))
        self.assertEqual(list(tab._vars), [0])                     # TELNET port 1 not shown
        tab._vars[0]['send_limit'].set('20')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg['fwd_port_cfg'][0]['send_limit'], 20)
        self.assertEqual(self.cfg['fwd_port_cfg'][1], hidden)

    def test_without_fwd_port_cfg_and_range(self):
        cfg = _cfg()
        cfg.pop('fwd_port_cfg', None)                               # BS0 F11: was a KeyError
        tab = self._tab(cfg)
        self.assertFalse(tab.has_changes())
        tab._vars[0]['conn_limit'].set('11')
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], '0.conn_limit')
        self.assertTrue(tab.error_lines()[0].startswith('Port 0 · '))

    def test_factory_values_follow_the_port_kind_switch(self):
        # R43 (BBS>GUI-50): a KISSTCP port switched to 'ip' (parm_port_kind) gets the IP factory values
        from cfg.port_kind import PORT_KIND_KEY
        cfg = _cfg()
        cfg.pop('fwd_port_cfg', None)
        popt = FakePoptCfg(ports={0: {'parm_PortTyp': 'KISSTCP', PORT_KIND_KEY: 'ip'},
                                  2: {'parm_PortTyp': 'KISSTCP'},
                                  3: {'parm_PortTyp': 'AXIP', PORT_KIND_KEY: 'radio'},
                                  4: {'parm_PortTyp': 'AXIP'}})
        tab = self._tab(cfg, popt=popt)
        form = tab.form_now()
        self.assertEqual((form[0]['send_limit'], form[0]['conn_limit']), ('0', '2'))
        self.assertEqual((form[2]['send_limit'], form[2]['conn_limit']), ('1', '1'))
        # the other way (CONFIG SOLL 23.12.): an IP port counted as radio gets the radio values
        self.assertEqual((form[3]['send_limit'], form[3]['conn_limit']), ('1', '1'))
        self.assertEqual((form[4]['send_limit'], form[4]['conn_limit']), ('0', '2'))
        self.assertFalse(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg['fwd_port_cfg'][0]['send_limit'], 0)

    def test_no_radio_port(self):
        tab = self._tab(_cfg(), popt=FakePoptCfg(ports={1: {'parm_PortTyp': 'TELNET'}}))
        self.assertEqual(tab.form_now(), {})
        self.assertTrue(tab.save_config() in (True, False))


# --------------------------------------------------------------------------- window (Tk)
class TestWindow(_TabBase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(_cfg(fwd_bbs_cfg={'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS',
                                                                port_id=0)}))
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_bid.return_value = 7
        self.notes = []
        self.manager = SimpleNamespace(settings_win=None)
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=self.manager,
                                   sysMsg_to_monitor=self.notes.append)
        self.win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        self.addCleanup(lambda: self.win.winfo_exists() and self.win.destroy())
        self.win.update_idletasks()

    def _gen(self):
        return self.win._tab_list['general_settings']

    def test_ok_saves_once_and_closes(self):
        self._gen()._vars['regio'].set('#HH.DEU.EU')
        self.win._ok_btn()
        self.bbs.apply_cfg.assert_called_once()
        self.assertEqual(self.bbs.apply_cfg.call_args[0][0]['regio'], '#HH.DEU.EU')
        self.assertIsNone(self.manager.settings_win)               # closed
        self.assertFalse(self.win.winfo_exists())

    def test_tab_error_stays_open_nothing_applied(self):
        self._gen()._vars['user'].set('MD1BBS-99')
        self.win._tabControl.select(self.win._tab_list['fwd_port_settings'])
        self.win._ok_btn()
        self.bbs.apply_cfg.assert_not_called()
        self.assertTrue(self.win.winfo_exists())
        self.assertIs(self.win.nametowidget(self.win._tabControl.select()), self._gen())   # tab of the error
        self.assertIn('MD1BBS-99', self.win._msg_label.cget('text'))

    def test_apply_error_names_the_field(self):
        self.bbs.apply_cfg.return_value = (False, [('MD2BBS.port_id', 'bbs_err_port_unknown', 9)], False)
        self.win._save_btn()
        self.assertTrue(self.win.winfo_exists())
        self.assertIn('MD2BBS', self.win._msg_label.cget('text'))
        self.assertIs(self.win.nametowidget(self.win._tabControl.select()), self.win._tab_list['fwd_settings'])

    def test_pending_note(self):
        self.bbs.apply_cfg.return_value = (True, [], True)
        self.win._save_btn()
        text = self.win._msg_label.cget('text')
        self.assertTrue(text and 'MD' not in text)
        self.assertTrue(self.win.winfo_exists())                    # Save does not close

    def test_double_ok_one_apply(self):
        self.win._busy = True                                       # a save is running
        self.win._ok_btn()
        self.bbs.apply_cfg.assert_not_called()

    def test_cancel_asks_only_on_changes(self):
        target = 'gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.messagebox.askyesno'
        self.assertFalse(self.win.has_changes())
        self._gen()._vars['regio'].set('#HH.DEU.EU')
        with mock.patch(target, return_value=False) as ask:
            self.win._abort_btn()
        ask.assert_called_once()
        self.assertTrue(self.win.winfo_exists())                    # 'no' = stay
        with mock.patch(target, return_value=True):
            self.win._abort_btn()
        self.assertFalse(self.win.winfo_exists())
        self.bbs.apply_cfg.assert_not_called()

    def test_cancel_without_change_no_question(self):
        target = 'gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.messagebox.askyesno'
        with mock.patch(target) as ask:
            self.win._abort_btn()
        ask.assert_not_called()
        self.assertFalse(self.win.winfo_exists())

    def test_opened_old_tab_counts_as_change(self):
        self.win._tabControl.select(self.win._tab_list['reject_settings'])      # an old tab (no has_changes)
        self.win.update()
        self.assertTrue(self.win.has_changes())

    def test_return_in_text_is_no_ok(self):
        self.assertIsNone(self.win._on_return(SimpleNamespace(widget=tk.Text(self.win))))
        self.bbs.apply_cfg.assert_not_called()

    def test_return_on_button_list_table_is_no_ok(self):
        """ review NIT 2: Return on a focused 'Cancel' button must not save """
        for widget in (ttk.Button(self.win), tk.Listbox(self.win), ttk.Treeview(self.win)):
            self.assertIsNone(self.win._on_return(SimpleNamespace(widget=widget)))
        self.bbs.apply_cfg.assert_not_called()
        self.assertEqual(self.win._on_return(SimpleNamespace(widget=ttk.Entry(self.win))), 'break')
        self.bbs.apply_cfg.assert_called_once()

    def test_error_line_wraps_with_window(self):
        """ review NIT 1: the error line wraps at the window width, not at a fixed 1100 px """
        self.win.geometry('920x600')
        self.win.update()
        self.assertLessEqual(int(str(self.win._msg_label.cget('wraplength'))), 920)

    def test_new_tabs_fit_1280x720(self):
        """ user rule: the main frame of the new tabs needs no scrolling at 1280x720 (window 1200x660) """
        for name in ('general_settings', 'fwd_port_settings'):
            tab = self.win._tab_list[name]
            tab.update_idletasks()
            self.assertLessEqual(tab.winfo_reqheight(), 560, name)  # 660 - buttons/error line/frame
            self.assertLessEqual(tab.winfo_reqwidth(), 1000, name)


if __name__ == '__main__':
    unittest.main()
