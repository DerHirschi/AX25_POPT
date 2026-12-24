"""R50 (KOORDINATION>GUI-157, part 1): BBS settings, tab Partner - the minutes one connect script step waits
(t_o_script, DEV-BBS BBS-84; 1-60, default 5) as a spin box beside the other times. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk

from bbs import bbs_cfg_check as chk
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3


class TestScriptTimeout(_bs3._Base):
    def _tab(self, **partner):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt())
        self.addCleanup(tab.destroy_win)
        return tab

    def test_spin_box_with_range_and_tip(self):
        tab = self._tab(t_o_script=12)
        spin = tab._widgets['t_o_script']
        self.assertIsInstance(spin, ttk.Spinbox)
        self.assertEqual((int(float(spin.cget('from'))), int(float(spin.cget('to')))), chk.SCRIPT_STEP_RANGE)
        self.assertEqual(tab._vars['t_o_script'].get(), '12')
        from fnc.str_fnc import get_strTab
        for key in ('bbs_lbl_t_o_script', 'bbs_tip_t_o_script'):     # DEV-BBS texts, every language
            for lang in range(11):
                self.assertNotEqual(get_strTab(key, lang), key, (key, lang))
        self.assertEqual(tab._labels['t_o_script'][1], tab._label('bbs_lbl_t_o_script'))

    def test_saved(self):
        tab = self._tab(t_o_script=12)
        tab._vars['t_o_script'].set('20')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['t_o_script'], 20)

    def test_old_partner_shows_the_default(self):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].pop('t_o_script', None)
        tab = self._tab()
        self.assertEqual(tab._vars['t_o_script'].get(), str(chk.SCRIPT_STEP_DEFAULT))

    def test_out_of_range_is_an_error(self):
        tab = self._tab(t_o_script=12)
        tab._vars['t_o_script'].set('99')
        tab.save_config()
        self.assertTrue(any('t_o_script' in str(e[0]) for e in tab.errors), tab.errors)
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['t_o_script'], 12)


for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestScriptTimeout, _name, None)

if __name__ == '__main__':
    unittest.main()
