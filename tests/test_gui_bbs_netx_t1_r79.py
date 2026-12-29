"""NETX T1 GUI (doc/protokolle/bbs_netx.md 3.9.4, KOORDINATION>BBS-201): window 'NETX exchange' of a partner, opened
from the partner tab; so far WP out off / on / auto with the interval and the public note (SECURITY>BBS-94 KANN 1).
K1: an older partner keeps the keys missing until the sysop changes them. Fit at 1280x720 / 1536x810, all languages,
built-in themes, +10 % fonts. Calls MD<n>xxx only. Needs xvfb."""
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import LANG_IND
from cfg.default_config import getNew_BBS_cfg
from cfg.string_tab_bbs import STR_TABLE_BBS
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import netx_model as nm
from tests.test_bbs_settings_bs3 import FakePopt, _partner, _tk_root
from tests.test_bbs_suggest_58c import _shown
from bbs_settings_link import DirectLink

KEYS = ('bbs_netx_btn', 'bbs_netx_tip', 'bbs_netx_title', 'bbs_netx_hint', 'bbs_netx_wp_group', 'bbs_netx_wp_off',
        'bbs_netx_wp_on', 'bbs_netx_wp_auto', 'bbs_netx_interval', 'bbs_netx_daily', 'bbs_netx_weekly',
        'bbs_netx_wp_help')


class Model(unittest.TestCase):
    def test_missing_shows_the_old_value(self):
        def wp(form):           # KOORDINATION>BBS-262 a: the form has more keys now (tests/test_bbs_netx_dialog_r82)
            return {k: form[k] for k in ('wp_out', 'wp_out_interval')}
        self.assertEqual(wp(nm.form_from_entry({})), {'wp_out': 'off', 'wp_out_interval': 'daily'})
        self.assertEqual(wp(nm.form_from_entry({'wp_out': 'auto', 'wp_out_interval': 'weekly'})),
                         {'wp_out': 'auto', 'wp_out_interval': 'weekly'})

    def test_only_changed_values_written(self):
        entry = {}
        self.assertEqual(nm.apply_form(entry, {'wp_out': 'off', 'wp_out_interval': 'daily'}), [])
        self.assertEqual(entry, {})                                         # K1: still "older partner"
        self.assertEqual(nm.apply_form(entry, {'wp_out': 'on', 'wp_out_interval': 'weekly'}),
                         ['wp_out', 'wp_out_interval'])
        self.assertEqual(entry, {'wp_out': 'on', 'wp_out_interval': 'weekly'})
        self.assertEqual(nm.apply_form(entry, {'wp_out': 'bogus', 'wp_out_interval': 7}), [])

    def test_interval_only_for_on(self):
        self.assertTrue(nm.interval_active({'wp_out': 'on'}))
        self.assertFalse(nm.interval_active({'wp_out': 'auto'}))
        self.assertFalse(nm.interval_active({'wp_out': 'off'}))

    def test_texts_all_languages(self):
        for key in KEYS:
            with self.subTest(key=key):
                self.assertEqual(len(STR_TABLE_BBS[key]), 11)
                self.assertTrue(all(STR_TABLE_BBS[key]))
        for text in STR_TABLE_BBS['bbs_netx_title']:
            self.assertEqual(text.count('{}'), 1)
        for text in STR_TABLE_BBS['bbs_netx_wp_help'][:2]:
            self.assertIn('100', text)
            self.assertIn('30', text)


class _Tab(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS'),
                                                                     'MD4BBS': _partner('MD4BBS', wp_out='auto')})
        root_win = SimpleNamespace(style=None, add_win=None, get_bbs_link=lambda: DirectLink(mock.Mock()),
                                   get_root_pms_cfg=lambda: self.cfg, flush_routing=lambda: None,
                                   partners_changed=lambda: None)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        self.tab = BBSPartnerSettings(ttk.Notebook(self.root), root_win, popt_cfg=FakePopt())
        self.addCleanup(self.tab.destroy_win)

    def open(self, call='MD2BBS'):
        self.tab._tree.selection_set(call)
        self.tab.update()
        self.tab._netx()
        return self.tab._netx_win


class Window(_Tab):
    def test_one_window_shows_the_partner(self):
        dlg = self.open()
        self.assertIn('MD2BBS', dlg.title())
        self.assertEqual({k: dlg.form_now()[k] for k in ('wp_out', 'wp_out_interval')},
                         {'wp_out': 'off', 'wp_out_interval': 'daily'})          # BBS-262 a: more keys now
        self.assertEqual(str(dlg._combo.cget('state')), 'disabled')         # interval only for on
        self.tab._netx()
        self.assertIs(self.tab._netx_win, dlg)
        dlg.close()
        self.assertIsNone(self.tab._netx_win)

    def test_ok_writes_into_the_window_config(self):
        dlg = self.open()
        dlg._mode.set('on')
        dlg._mode_changed()
        self.assertEqual(str(dlg._combo.cget('state')), 'readonly')
        dlg._interval.set(dlg._tr('bbs_netx_weekly'))
        dlg.ok()
        entry = self.cfg['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((entry['wp_out'], entry['wp_out_interval']), ('on', 'weekly'))
        self.assertTrue(self.tab.has_changes())
        self.assertIsNone(self.tab._netx_win)

    def test_cancel_and_unchanged_write_nothing(self):
        dlg = self.open()
        dlg._mode.set('auto')
        dlg.close()
        self.assertNotIn('wp_out', self.cfg['fwd_bbs_cfg']['MD2BBS'])
        self.open().ok()
        self.assertNotIn('wp_out', self.cfg['fwd_bbs_cfg']['MD2BBS'])        # K1: untouched stays missing
        self.assertFalse(self.tab.has_changes())

    def test_kept_value_shown(self):
        self.assertEqual(self.open('MD4BBS').form_now()['wp_out'], 'auto')

    def test_no_partner_no_window(self):
        self.tab._call = ''
        self.tab._netx()
        self.assertIsNone(self.tab._netx_win)

    def test_button_with_tip(self):
        self.assertEqual(self.tab._btn_netx.cget('text'), self.tab._get('bbs_netx_btn'))


class Fit(unittest.TestCase):
    """ user rule: no main-frame scrolling at 1280x720 and 1536x810, all languages (guiCL_fit) """
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def _misfits(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Netx import BBSNetxDialog
        from gui.gui_classes.guiCL_fit import fit_report
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                for lang in sorted(LANG_IND.values()):
                    holder = ttk.Frame(self.root)
                    holder._pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': {'wp_out': 'on'}}}
                    dlg = BBSNetxDialog(holder, 'MD2BBS', lambda k, _l=lang: get_strTab(k, _l, warning=False))
                    _shown(dlg)
                    bad += [dict(r, theme=theme, lang=lang) for r in fit_report(dlg)]
                    dlg.destroy()
                    holder.destroy()
        finally:
            style.theme_use(theme0)
        return bad

    def test_fits_all_languages_and_themes(self):
        bad = self._misfits()
        self.assertEqual(bad, [], bad)

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            bad = self._misfits()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad)


if __name__ == '__main__':
    unittest.main()
