"""PRIO 68 BS4: BBS settings, tab Routing (lists and switches per partner on routing_model of DEV-BBS). Matrix
4.1-4.4 (DEV-BBS/berichte/TESTMATRIX_BBS_EINSTELLUNGEN.md); 4.5 is a forward test of DEV-BBS. Calls MD<n>xxx only.
Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.default_config import getNew_BBS_cfg
from fnc.str_fnc import get_strTab
from tests.test_bbs_settings_bs3 import FakePopt, _partner, _tk_root, untranslated, wider_fonts

MOD = 'gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings'


class _Base(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', pn_fwd_h_out=['#HH'], bl_dist_not_out=['SAW']),
            'MD4BBS': _partner('MD4BBS', pn_fwd=False),
        })
        root_win = SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg)
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root), root_win)
        self.tab.pack()
        self.addCleanup(self.tab.destroy_win)

    def text(self, field):
        return self.tab._texts[field].get('1.0', 'end-1c')

    def type(self, field, value):
        widget = self.tab._texts[field]
        widget.delete('1.0', tk.END)
        widget.insert('1.0', value)
        self.tab._changed()

    def entry(self, call):
        return self.cfg['fwd_bbs_cfg'][call]


class TestEditor(_Base):
    def test_load(self):
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertEqual(self.text('pn_fwd_h_out'), '#HH')
        self.assertEqual(self.text('bl_dist_not_out'), 'SAW')
        self.assertTrue(self.tab._vars['pn_fwd'].get())
        self.assertFalse(self.tab.has_changes())

    def test_41_normalized_one_per_line(self):
        self.type('bl_dist_out', 'eu, eu\nDEU\r\n  ')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.tab.errors, [])
        self.assertEqual(self.entry('MD2BBS')['bl_dist_out'], ['EU', 'DEU'])
        self.assertEqual(self.text('bl_dist_out'), 'EU\nDEU')          # shown as stored
        self.type('pn_fwd_h_out', '')
        self.tab.save_config()
        self.assertEqual(self.entry('MD2BBS')['pn_fwd_h_out'], [])      # empty = all

    def test_42_bad_entry_is_said_and_kept(self):
        self.type('pn_fwd_h_out', '#HH\n#H?H')
        self.assertIn('#H?H', self.tab._err_label.cget('text'))
        self.assertFalse(self.tab.save_config() and not self.tab.errors)
        self.assertTrue(self.tab.errors)
        self.assertEqual(self.tab.errors[0][0], 'MD2BBS.pn_fwd_h_out')
        self.assertEqual(self.entry('MD2BBS')['pn_fwd_h_out'], ['#HH'])   # nothing taken
        self.assertEqual(self.text('pn_fwd_h_out'), '#HH\n#H?H')           # the input stays
        self.assertIn('MD2BBS', self.tab._forms)

    def test_43_both_lists_warns_saves(self):
        self.type('bl_dist_out', 'SAW')
        self.assertIn('SAW', self.tab._warn_label.cget('text'))
        self.assertEqual(self.tab._err_label.cget('text'), '')
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.tab.errors, [])
        self.assertEqual(self.entry('MD2BBS')['bl_dist_out'], ['SAW'])

    def test_44_switching_partner_keeps_input(self):
        self.type('bl_top_out', 'pr')
        self.tab._tree.selection_set('MD4BBS')
        self.root.update()
        self.assertEqual(self.tab._call, 'MD4BBS')
        self.assertEqual(self.text('bl_top_out'), '')
        self.type('bl_dist_out', 'eu')                                   # MD4BBS: no personal mail
        self.tab._tree.selection_set('MD2BBS')
        self.root.update()
        self.assertEqual(self.text('bl_top_out'), 'pr')                    # still there, not yet stored
        self.assertEqual(self.entry('MD2BBS')['bl_top_out'], [])
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.entry('MD2BBS')['bl_top_out'], ['PR'])
        self.assertEqual(self.entry('MD4BBS')['bl_dist_out'], ['EU'])
        self.assertEqual(self.tab._forms, {})

    def test_switch_greys_its_lists(self):
        self.tab._select('MD4BBS')                                          # pn_fwd off
        self.assertEqual(str(self.tab._texts['pn_fwd_h_out'].cget('state')), 'disabled')
        self.assertTrue(self.tab._widgets['pn_prio'].instate(['disabled']))
        self.assertEqual(str(self.tab._texts['bl_dist_out'].cget('state')), 'normal')
        self.tab._vars['pn_fwd'].set(True)
        self.tab._changed()
        self.assertEqual(str(self.tab._texts['pn_fwd_h_out'].cget('state')), 'normal')
        self.tab.save_config()
        self.assertTrue(self.entry('MD4BBS')['pn_fwd'])

    def test_greyed_list_keeps_its_value(self):
        self.tab._vars['bl_fwd'].set(False)
        self.tab._changed()
        self.tab.save_config()
        self.assertFalse(self.entry('MD2BBS')['bl_fwd'])
        self.assertEqual(self.entry('MD2BBS')['bl_dist_not_out'], ['SAW'])

    def test_pms_only_hint(self):
        self.assertEqual(self.tab._pms_label.cget('text'), '')
        self.cfg['enable_fwd'] = False
        self.tab._select('MD4BBS')
        self.assertIn(get_strTab('bbs_route_pms_hint', self.tab._lang, warning=False),
                      self.tab._pms_label.cget('text'))
        self.assertEqual(str(self.tab._texts['bl_dist_out'].cget('state')), 'normal')    # still editable

    def test_saved_resets_changes(self):
        self.type('bl_top_out', 'pr')
        self.tab.save_config()
        self.assertTrue(self.tab.has_changes())         # in the window's copy, not yet saved
        self.tab.saved()
        self.assertFalse(self.tab.has_changes())


class TestPartnerList(_Base):
    def test_follows_new_and_removed_partners(self):
        self.tab._select('MD4BBS')
        self.type('bl_top_out', 'pr')                   # input of MD4BBS, then MD4BBS goes
        self.tab.save_config()                          # flush_routing before the partner action
        del self.cfg['fwd_bbs_cfg']['MD4BBS']
        self.cfg['fwd_bbs_cfg']['MD6BBS'] = _partner('MD6BBS')
        self.tab.partners_changed()
        self.assertEqual(list(self.tab._tree.get_children()), ['MD2BBS', 'MD6BBS'])
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertEqual(self.tab._forms, {})

    def test_form_with_errors_survives_a_list_change(self):
        self.type('pn_fwd_h_out', '#H?H')
        self.tab.save_config()
        self.cfg['fwd_bbs_cfg']['MD6BBS'] = _partner('MD6BBS')
        self.tab.partners_changed()
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertEqual(self.text('pn_fwd_h_out'), '#H?H')

    def test_no_partner(self):
        self.cfg['fwd_bbs_cfg'].clear()
        self.tab.partners_changed()
        self.root.update()
        self.assertEqual(self.tab._editor.winfo_manager(), '')           # the test root is withdrawn: by manager
        self.assertEqual(self.tab._none_label.winfo_manager(), 'grid')
        self.assertFalse(self.tab.save_config())

    def test_show_field_brings_the_partner(self):
        self.tab.show_field('MD4BBS.bl_top_out')
        self.assertEqual(self.tab._call, 'MD4BBS')


class TestLabels(unittest.TestCase):
    def test_list_field_named_by_group_row_column(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        label = bss.field_label('MD2BBS.pn_fwd_not_h_out', 0)
        self.assertTrue(label.startswith('MD2BBS · '))
        parts = label.split(' · ')[1:]
        self.assertEqual(parts, [get_strTab(k, 0, warning=False) for k in
                                 ('bbs_grp_route_pn', 'bbs_route_row_h', 'bbs_route_col_block')])
        self.assertEqual(bss.tab_of('MD2BBS.pn_fwd_not_h_out'), 'routing_settings')

    def test_every_routing_field_in_the_layout(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        from gui.bbs_gui.bbs_settings import routing_model as rm
        self.assertEqual(set(bss.ROUTE_LABEL), set(rm.LIST_FIELDS))
        switches = {sw for _g, sw, _r, more in bss.ROUTE_LAYOUT for sw in (sw,) + tuple(more)}
        self.assertEqual(switches, set(rm.BOOL_FIELDS))

    def test_list_hint_depends_on_the_column_only(self):
        """ the tab shows the hint once under the column head (R40 fit), so every row of a column has the same """
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        from gui.bbs_gui.bbs_settings import routing_model as rm
        for _group, _sw, rows, _more in bss.ROUTE_LAYOUT:
            for n in range(len(bss.ROUTE_COLS)):
                self.assertEqual(len({rm.LIST_HINT[r[n + 1]] for r in rows}), 1, (rows, n))

    def test_texts_de_en(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        from gui.bbs_gui.bbs_settings import routing_model as rm
        keys = {'bbs_route_pms_hint', 'bbs_route_none', *bss.ROUTE_COLS, *rm.LIST_HINT.values()}
        for group, sw, rows, more in bss.ROUTE_LAYOUT:
            keys |= {group, *(r[0] for r in rows), *(f'bbs_lbl_{k}' for k in (sw,) + tuple(more))}
        missing = sorted(k for k in keys for lang in (0, 1) if get_strTab(k, lang, warning=False) in ('', k))
        self.assertEqual(missing, [])
        # 'Bulletins' is the NL and FR word as well
        same = [('bbs_grp_route_bl', 2), ('bbs_grp_route_bl', 3)]
        self.assertEqual(untranslated(keys, same), [], 'translations of DEV-GUI (d6c0ab88)')


class TestWindow(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        from cfg.popt_config import POPT_CFG
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        ports = mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value=FakePopt().get_port_CFGs())
        ports.start()
        self.addCleanup(ports.stop)
        POPT_CFG.set_BBS_cfg(dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS'), 'MD4BBS': _partner('MD4BBS')}))
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_partner_states.return_value = {}
        self.bbs.get_bid.return_value = 1
        handler = SimpleNamespace(get_bbs=lambda: self.bbs, get_all_ports=lambda: {0: None})
        self.root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                        get_PH_mainGUI=lambda: handler,
                                        toplevel_manager=SimpleNamespace(settings_win=None),
                                        sysMsg_to_monitor=lambda _m: None)

    def window(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        win = BBSSettingsMain(self.root_win)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win.update_idletasks()
        return win

    def test_ok_saves_routing(self):
        win = self.window()
        tab = win._tab_list['routing_settings']
        tab._select('MD4BBS')
        tab._texts['bl_dist_out'].insert('1.0', 'eu')
        win._ok_btn()
        self.assertEqual(self.bbs.apply_cfg.call_args[0][0]['fwd_bbs_cfg']['MD4BBS']['bl_dist_out'], ['EU'])

    def test_error_brings_tab_and_partner(self):
        win = self.window()
        tab = win._tab_list['routing_settings']
        tab._select('MD4BBS')
        tab._texts['pn_fwd_h_out'].insert('1.0', '#H?H')
        tab._select('MD2BBS')
        win._tabControl.select(win._tab_list['general_settings'])
        win._save_btn()
        self.bbs.apply_cfg.assert_not_called()
        self.assertIs(win.nametowidget(win._tabControl.select()), tab)
        self.assertEqual(tab._call, 'MD4BBS')
        self.assertEqual(tab._texts['pn_fwd_h_out'].get('1.0', 'end-1c'), '#H?H')

    def test_cancel_asks_with_routing_input(self):
        win = self.window()
        tab = win._tab_list['routing_settings']
        tab._texts['bl_top_out'].insert('1.0', 'pr')
        self.assertTrue(win.has_changes())

    def test_routing_tab_fits_all_languages(self):
        """ user rule: no main-frame scrolling at 1280x720 and 1536x810 (guiCL_fit) """
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_fit import fit_report
        bad = []
        for lang in sorted(LANG_IND.values()):
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                win = self.window()
            win._tabControl.select(win._tab_list['routing_settings'])
            win.update()
            mine = win._tab_title('routing_settings').strip()
            bad += [dict(r, lang=lang) for r in fit_report(win) if r['tab'].startswith(mine)]
            win.destroy_win()
        self.assertEqual(bad, [], bad)

    def test_routing_tab_fits_wider_fonts(self):
        """ the same with +10 % fonts (DEV-GUI GUI>MULTICAST-11: required for every window) """
        with wider_fonts(self.root):
            self.test_routing_tab_fits_all_languages()


if __name__ == '__main__':
    unittest.main()
