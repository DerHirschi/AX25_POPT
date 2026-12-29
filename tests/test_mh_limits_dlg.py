"""Gap audit R43 (STATISTIK-52, Config L9): mh_cfg parm_mh_max_entries/_routes/_to_calls had no local field. Dialog
'Limits …' in the MH tab: every limit has a field, values are clamped like ax25MHList.mh_limits, the other mh_cfg
keys stay, factory values, fits in every language; the MH takes saved limits over at its next trim check.
R67: the dialog shows and saves the core's mh_cfg (cfg.get / cfg.set), never the GUI computer's file
(tests/core_cfg_world: two configs, real LocalClient)."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25MHList
from cfg.constant import LANG_IND
from gui.guiMH.mh_limits_dlg import MHLimitsDialog, RXQ_DAYS, ROWS, TEXT_KEYS, current
from core_cfg_world import CoreCfgWorld
from tests.display_ok import display_ok


KEY = 'mh_cfg'


class TestKeys(unittest.TestCase):
    def test_every_limit_has_a_field(self):
        self.assertEqual(sorted(TEXT_KEYS), sorted([key for key, *_ in ax25MHList.MH_LIMITS] + [RXQ_DAYS[0]]))
        self.assertEqual(ROWS[-1], RXQ_DAYS)                    # PRIO 162: the last row

    def test_current_reads_clamped_or_factory(self):
        self.assertEqual(current(None), {'parm_mh_max_entries': 500, 'parm_mh_max_routes': 20,
                                         'parm_mh_max_to_calls': 50, 'parm_rxq_days': 90})
        self.assertEqual(current({'parm_mh_max_entries': 7}), {'parm_mh_max_entries': 100,
                                                               'parm_mh_max_routes': 20,
                                                               'parm_mh_max_to_calls': 50, 'parm_rxq_days': 90})


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.core_mh = {'parm_mh_max_entries': 800, 'parm_distance_alarm': 120, 'parm_alarm_ports': [1]}
        self.file_mh = {'parm_mh_max_entries': 300, 'parm_distance_alarm': 50}
        self.world = CoreCfgWorld(self, {KEY: dict(self.core_mh)}, gui={KEY: dict(self.file_mh)})
        self.owner = SimpleNamespace(_root_win=self.world.main)

    def open(self, tr=lambda key: key):
        dlg = MHLimitsDialog(self.root, tr, owner=self.owner)
        self.assertTrue(self.world.drain(lambda: dlg.area.ready, tk_root=self.root))
        return dlg

    def test_save_clamps_keeps_other_keys_in_the_core(self):
        dlg = self.open()
        self.assertEqual(dlg.vars['parm_mh_max_entries'].get(), '800')       # the core's, not the file's 300
        dlg.vars['parm_mh_max_entries'].set('5000')
        dlg.vars['parm_mh_max_routes'].set('1')              # below 5 -> 5
        dlg.vars['parm_mh_max_to_calls'].set('viele')        # not a number: stored value stays
        saved = dlg.save()
        self.assertEqual(saved, {'parm_mh_max_entries': 5000, 'parm_mh_max_routes': 5, 'parm_mh_max_to_calls': 50,
                                 'parm_rxq_days': 90, 'parm_distance_alarm': 120, 'parm_alarm_ports': [1]})
        self.assertTrue(self.world.drain(lambda: not dlg.winfo_exists(), tk_root=self.root))
        stored = self.world.core_cfg.get_CFG_MH()
        self.assertEqual({k: stored.get(k) for k in saved}, saved)            # in the core
        self.assertEqual(self.world.gui_cfg.get_CFG_MH(), self.file_mh)        # the GUI computer's file untouched
        self.assertEqual(dlg.save_result, (True, ''))

    def test_counter_checks(self):
        """ no client: Save off, factory values, nothing saved; core changed meanwhile: refused, dialog stays """
        dlg = MHLimitsDialog(self.root, lambda key: key, owner=SimpleNamespace())
        self.root.update()
        self.assertTrue(dlg._area_button.instate(['disabled']))
        self.assertEqual(dlg.vars['parm_mh_max_entries'].get(), '500')
        dlg.destroy()
        dlg = self.open()
        self.world.core_cfg.set_CFG_MH(dict(self.core_mh, parm_distance_alarm=99))
        dlg.save()
        self.assertTrue(self.world.drain(lambda: dlg.save_result is not None, tk_root=self.root))
        self.assertFalse(dlg.save_result[0])
        self.assertIn('StaleVersion', dlg.save_result[1])
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(self.world.core_cfg.get_CFG_MH()['parm_distance_alarm'], 99)
        self.assertEqual(self.world.gui_cfg.get_CFG_MH(), self.file_mh)
        dlg.destroy()

    def test_stale_reads_again_and_says_so(self):
        """ R67 (Testwache): after StaleVersion the core's values and version are read again, a line says so,
            Save is on again and the next Save is taken (before: every Save stayed stale, nothing said) """
        dlg = self.open()
        self.world.core_cfg.set_CFG_MH(dict(self.core_mh, parm_mh_max_routes=77))
        dlg.save()
        self.assertTrue(self.world.drain(lambda: dlg.save_result is not None, tk_root=self.root))
        self.assertIn('StaleVersion', dlg.save_result[1])
        self.assertTrue(self.world.drain(lambda: dlg.vars['parm_mh_max_routes'].get() == '77' and
                                         dlg._area_button.instate(['!disabled']), tk_root=self.root))
        self.assertEqual(dlg._area_note.cget('text'), 'cfg_area_stale')
        dlg.vars['parm_mh_max_entries'].set('700')
        dlg.save_result = None
        dlg.save()
        self.assertTrue(self.world.drain(lambda: not dlg.winfo_exists(), tk_root=self.root))
        self.assertEqual(dlg.save_result, (True, ''))
        self.assertEqual(self.world.core_cfg.get_CFG_MH()['parm_mh_max_entries'], 700)
        self.assertEqual(self.world.core_cfg.get_CFG_MH()['parm_mh_max_routes'], 77)    # the other writer's stays

    def test_defaults(self):
        dlg = self.open()
        dlg.defaults()
        self.assertEqual({k: int(v.get()) for k, v in dlg.vars.items()},
                         {key: default for key, default, *_ in ROWS})
        dlg.destroy()

    def test_fits_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(len(LANG_IND)):
            dlg = MHLimitsDialog(self.root, lambda key, la=lang: get_strTab(key, la), owner=self.owner)
            self.root.update()
            for key in ('mh_lim_button', 'mh_lim_title', 'mh_lim_hint') + tuple(TEXT_KEYS.values()):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))
            self.assertLess(dlg.winfo_reqwidth(), 1280, lang)
            self.assertLess(dlg.winfo_reqheight(), 640, lang)
            dlg.destroy()


class TestMHTakesThemOver(unittest.TestCase):
    def test_trim_check_uses_saved_limits(self):
        mh = ax25MHList.MHList.__new__(ax25MHList.MHList)
        mh._mh_lim = (500, 20, 50)
        mh._mh_trim_next = 1e18                              # not due: only a limits change trims now
        with mock.patch.object(ax25MHList.POPT_CFG, 'get_CFG_MH',
                               return_value={'parm_mh_max_entries': 200, 'parm_mh_max_routes': 10,
                                             'parm_mh_max_to_calls': 50}), \
                mock.patch.object(ax25MHList.MHList, 'trim_mh', return_value=3) as trim:
            self.assertEqual(mh.mh_trim_task(), 3)
        self.assertEqual(mh._mh_lim, (200, 10, 50))
        trim.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
