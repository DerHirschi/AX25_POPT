"""PRIO 58d stage 2 (PN spread, off by default; models and texts DEV-BBS e4c7f02f): fwd_balance_pn in the routing
tab (PN group, greyed while PN is off) and fwd_balance_fail_h in the general tab (1-168 h, default 6).
Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.default_config import getNew_BBS_cfg
from fnc.str_fnc import get_strTab
from tests.test_bbs_settings_bs3 import FakePopt, _partner, _tk_root, untranslated, wider_fonts


class TestRoutingSwitch(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS'), 'MD4BBS': _partner('MD4BBS', pn_fwd=False, fwd_balance_pn=True)})
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root),
                                      SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg))
        self.addCleanup(self.tab.destroy_win)

    def test_in_the_pn_group_default_off(self):
        widget = self.tab._widgets['fwd_balance_pn']
        self.assertEqual(widget.master, self.tab._widgets['pn_fwd'].master)            # PN group
        self.assertEqual(widget.cget('text'), self.tab._get('bbs_lbl_fwd_balance_pn'))
        self.assertFalse(self.tab._vars['fwd_balance_pn'].get())

    def test_saved(self):
        self.tab._vars['fwd_balance_pn'].set(True)
        self.tab._changed()
        self.assertTrue(self.tab.save_config())
        self.assertTrue(self.cfg['fwd_bbs_cfg']['MD2BBS']['fwd_balance_pn'])

    def test_greyed_while_pn_is_off_value_kept(self):
        self.tab._select('MD4BBS')
        self.assertTrue(self.tab._widgets['fwd_balance_pn'].instate(['disabled']))
        self.assertTrue(self.tab._vars['fwd_balance_pn'].get())
        self.tab._vars['pn_fwd'].set(True)
        self.tab._changed()
        self.assertFalse(self.tab._widgets['fwd_balance_pn'].instate(['disabled']))

    def test_error_line_goes_to_the_routing_tab(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        self.assertEqual(bss.tab_of('MD2BBS.fwd_balance_pn'), 'routing_settings')
        self.assertIn(bss._text('bbs_lbl_fwd_balance_pn', 0), bss.field_label('MD2BBS.fwd_balance_pn', 0))


class TestGeneralHours(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def tab(self, **kw):
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', sysop='MD2XYZ', regio='#TST.DEU.EU', **kw)
        from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.cfg, get_root_bbs_obj=lambda: None)
        return BBSGeneralSettings(ttk.Notebook(self.root), root_win)

    def test_default_six_no_change(self):
        tab = self.tab()
        self.assertEqual(tab._vars['fwd_balance_fail_h'].get(), '6')
        self.assertFalse(tab.has_changes())

    def test_saved(self):
        tab = self.tab()
        tab._vars['fwd_balance_fail_h'].set(' 12 ')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config(), tab.errors)
        self.assertEqual(self.cfg['fwd_balance_fail_h'], 12)

    def test_range_1_168(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        for value in ('0', '169', 'x', ''):
            tab = self.tab(fwd_balance_fail_h=6)
            tab._vars['fwd_balance_fail_h'].set(value)
            self.assertFalse(tab.save_config(), value)
            self.assertEqual([e[0] for e in tab.errors], ['fwd_balance_fail_h'], value)
            self.assertEqual(self.cfg['fwd_balance_fail_h'], 6)                     # nothing written
            self.assertEqual(bss.tab_of(tab.errors[0][0]), 'general_settings')
            self.assertTrue(tab.error_lines()[0].startswith(bss._text('bbs_lbl_fwd_balance_fail_h', tab._lang)))
        for value in ('1', '168'):
            tab = self.tab()
            tab._vars['fwd_balance_fail_h'].set(value)
            self.assertTrue(tab.save_config(), tab.errors)


class TestTexts(unittest.TestCase):
    def test_de_en(self):
        keys = ('bbs_lbl_fwd_balance_pn', 'bbs_tip_fwd_balance_pn', 'bbs_lbl_fwd_balance_fail_h',
                'bbs_tip_fwd_balance_fail_h')
        missing = [k for k in keys for lang in (0, 1) if get_strTab(k, lang, warning=False) in ('', k)]
        self.assertEqual(missing, [])
        self.assertEqual(untranslated(keys), [], 'translations (d6c0ab88)')


class TestFit(unittest.TestCase):
    """ general and routing tab with the new fields: 1280x720 / 1536x810, all languages, +10 % fonts """
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def test_general_and_routing_fit(self):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from gui.gui_classes.guiCL_fit import fit_report
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS')}))
        bbs = mock.Mock()
        bbs.get_partner_states.return_value = {}
        bbs.get_bid.return_value = 1
        handler = SimpleNamespace(get_bbs=lambda: bbs, get_all_ports=lambda: {0: None})
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   get_PH_mainGUI=lambda: handler, toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        bad = []
        with mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value=FakePopt().get_port_CFGs()), \
                wider_fonts(self.root):
            for lang in sorted(LANG_IND.values()):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = BBSSettingsMain(root_win)
                mine = tuple(win._tab_title(n).strip() for n in ('general_settings', 'routing_settings'))
                win.update()
                bad += [dict(r, lang=lang) for r in fit_report(win) if r['tab'].startswith(mine)]
                win.destroy_win()
        self.assertEqual(bad, [], bad)


if __name__ == '__main__':
    unittest.main()
