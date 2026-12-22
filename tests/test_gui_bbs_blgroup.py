"""PRIO 58d (DEV-BBS model, GO DEV-Koordination 22.12.): BBS settings, tab Routing - bulletin group per partner
and the confirm dialog. Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from cfg.default_config import getNew_BBS_cfg
from tests.test_bbs_settings_bs3 import _partner, _tk_root


class TestBlGroup(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', fwd_bl_group='NORD'),
            'MD3BBS': _partner('MD3BBS', fwd_bl_group='NORD'),
            'MD4BBS': _partner('MD4BBS', fwd_bl_group='SOLO', bl_fwd=False),
        })
        root_win = SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg)
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root), root_win)
        self.tab.pack()
        self.addCleanup(self.tab.destroy_win)

    def group_var(self):
        return self.tab._entries['fwd_bl_group']

    def test_load_and_unchanged(self):
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertEqual(self.group_var().get(), 'NORD')
        self.assertFalse(self.tab.has_changes())

    def test_greyed_while_bl_off(self):
        self.tab._select('MD4BBS')
        self.assertTrue(self.tab._widgets['fwd_bl_group'].instate(['disabled']))
        self.tab._vars['bl_fwd'].set(True)
        self.tab._changed()
        self.assertFalse(self.tab._widgets['fwd_bl_group'].instate(['disabled']))

    def test_edit_saves_normalized(self):
        self.group_var().set(' sued ')
        self.tab._changed()
        self.assertTrue(self.tab.has_changes())
        self.tab.save_config()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['fwd_bl_group'], 'SUED')

    def test_bad_name_is_error_and_kept(self):
        self.group_var().set('a b!')
        self.tab._changed()
        self.assertTrue(self.tab._err_label.cget('text'))
        self.tab.save_config()
        self.assertEqual(self.tab.errors[0][1], 'bbs_err_bl_group')
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['fwd_bl_group'], 'NORD')

    def test_switching_partner_keeps_group_input(self):
        self.group_var().set('WEST')
        self.tab._select('MD3BBS')
        self.assertEqual(self.group_var().get(), 'NORD')
        self.tab._select('MD2BBS')
        self.assertEqual(self.group_var().get(), 'WEST')

    def test_dialog_confirms_ticked_groups(self):
        win = self.tab._open_bl_groups()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        texts = []

        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, (ttk.Checkbutton, ttk.Label)):
                    texts.append(str(c.cget('text')))
                walk(c)
        walk(win)
        self.assertTrue(any(t.startswith('NORD: MD2BBS, MD3BBS') for t in texts), texts)
        self.assertTrue(any('SOLO' in t and t != 'SOLO: MD4BBS' for t in texts), texts)    # single-member hint
        self.assertFalse(self.tab.has_changes())
        self.tab._confirm_bl_groups(['NORD'])
        self.assertEqual(self.cfg['fwd_bl_groups_ok'], ['NORD'])
        self.assertTrue(self.tab.has_changes())
        self.tab.saved()
        self.assertFalse(self.tab.has_changes())

    def test_only_one_dialog(self):
        win = self.tab._open_bl_groups()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        self.assertIs(self.tab._open_bl_groups(), win)
        win.destroy()
        again = self.tab._open_bl_groups()
        self.addCleanup(lambda: again.winfo_exists() and again.destroy())
        self.assertIsNot(again, win)

    def test_dialog_counts_unsaved_group(self):
        self.group_var().set('OST')
        self.tab._changed()
        win = self.tab._open_bl_groups()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        from gui.bbs_gui.bbs_settings import routing_model as rm
        names = [g['name'] for g in rm.bl_groups(self.tab._preview_cfg())]
        self.assertIn('OST', names)
        self.assertNotIn('OST', [p.get('fwd_bl_group') for p in self.cfg['fwd_bbs_cfg'].values()])

    def test_label_and_tab(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        self.assertEqual(bss.tab_of('MD2BBS.fwd_bl_group'), 'routing_settings')
        self.assertEqual(bss.LABEL_KEY['fwd_bl_group'], 'bbs_lbl_fwd_bl_group')


if __name__ == '__main__':
    unittest.main()
