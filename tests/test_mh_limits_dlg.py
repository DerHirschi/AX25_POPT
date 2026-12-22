"""Gap audit R43 (STATISTIK-52, Config L9): mh_cfg parm_mh_max_entries/_routes/_to_calls had no local field. Dialog
'Limits …' in the MH tab: every limit has a field, values are clamped like ax25MHList.mh_limits, the other mh_cfg
keys stay, factory values, fits in every language; the MH takes saved limits over at its next trim check."""
import os
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25MHList
from cfg.constant import LANG_IND
from gui.guiMH.mh_limits_dlg import MHLimitsDialog, TEXT_KEYS, current


class FakeCfg:
    def __init__(self, mh_cfg=None):
        self.mh_cfg = mh_cfg

    def get_CFG_MH(self):
        return self.mh_cfg

    def set_CFG_MH(self, data):
        self.mh_cfg = data


class TestKeys(unittest.TestCase):
    def test_every_limit_has_a_field(self):
        self.assertEqual(sorted(TEXT_KEYS), sorted(key for key, *_ in ax25MHList.MH_LIMITS))

    def test_current_reads_clamped_or_factory(self):
        self.assertEqual(current(FakeCfg(None)), {'parm_mh_max_entries': 500, 'parm_mh_max_routes': 20,
                                                  'parm_mh_max_to_calls': 50})
        self.assertEqual(current(FakeCfg({'parm_mh_max_entries': 7})), {'parm_mh_max_entries': 100,
                                                                         'parm_mh_max_routes': 20,
                                                                         'parm_mh_max_to_calls': 50})


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_save_clamps_and_keeps_other_keys(self):
        cfg = FakeCfg({'parm_mh_max_entries': 800, 'parm_distance_alarm': 120, 'parm_alarm_ports': [1]})
        dlg = MHLimitsDialog(self.root, lambda key: key, cfg)
        self.assertEqual(dlg.vars['parm_mh_max_entries'].get(), '800')
        dlg.vars['parm_mh_max_entries'].set('5000')
        dlg.vars['parm_mh_max_routes'].set('1')              # below 5 -> 5
        dlg.vars['parm_mh_max_to_calls'].set('viele')        # not a number: stored value stays
        saved = dlg.save()
        self.assertEqual(cfg.mh_cfg, saved)
        self.assertEqual(saved, {'parm_mh_max_entries': 5000, 'parm_mh_max_routes': 5, 'parm_mh_max_to_calls': 50,
                                 'parm_distance_alarm': 120, 'parm_alarm_ports': [1]})

    def test_defaults(self):
        dlg = MHLimitsDialog(self.root, lambda key: key, FakeCfg({'parm_mh_max_routes': 900}))
        dlg.defaults()
        self.assertEqual({k: int(v.get()) for k, v in dlg.vars.items()},
                         {key: default for key, default, *_ in ax25MHList.MH_LIMITS})
        dlg.destroy()

    def test_fits_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(len(LANG_IND)):
            dlg = MHLimitsDialog(self.root, lambda key, la=lang: get_strTab(key, la), FakeCfg(None))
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
