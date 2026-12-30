"""
KOORDINATION>GUI-300 (PRIO 158): the dialog 'Reachability ...' of the BBS partner tab (gui/bbs_gui/bbs_settings/
guiBBS_Reach.py) on the model of DEV-BBS (reach_model.py): grid weekday x hour with the CLI marks, the suggestion,
Take over / Decline only for a current suggestion over all ways, nothing asked for a login without the profile,
Take over only without unsaved input and the window's copy of the config follows it (a later OK keeps the new call
window). Invented calls MD<n>xxx only.
"""
import copy
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_fwd_reach as fr
from display_ok import display_ok

WIN = {'window_from': '22:00', 'window_to': '06:00', 'window_days': [5, 6]}


def grid(n=0, k=0):
    return {'n': [[n] * 24 for _d in range(7)], 'k': [[k] * 24 for _d in range(7)]}


def prof(**kw):
    out = {'call': 'MD2BBS', 'way': '', 'grid': grid(4, 3), 'hours': 672, 'reached': 504, 'since': time.time() - 5e6,
           'suggestion': {'state': fr.SUGGEST, 'window': dict(WIN), 'key': fr.apply_key('MD2BBS', WIN),
                          'inside': 0.9, 'outside': 0.1, 'hours': 672, 'weeks': 8, 'quota': 0.75},
           'conn_window': {'window_from': '', 'window_to': '', 'window_days': []}, 'adopted': None, 'probe': False}
    out.update(kw)
    return out


class Req:
    def __init__(self, answer):
        self.answer = answer

    def poll(self):
        return self.answer


class Link:
    """ bbs_link.BbsLink stand-in: answers at once, notes every request """
    def __init__(self, answers):
        self.answers = answers          # name -> ('ok', value) | ('err', text) | callable(args) -> that
        self.asked = []

    def request(self, name, **args):
        self.asked.append((name, args))
        ans = self.answers.get(name, ('err', 'no answer'))
        return Req(ans(args) if callable(ans) else ans)


def tr(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 0)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.tab = mock.MagicMock()
        self.tab.winfo_toplevel.return_value = self.root
        self.tab.reach_may_apply.return_value = True

    def tearDown(self):
        self.root.destroy()

    def dialog(self, link, offers=None):
        from gui.bbs_gui.bbs_settings.guiBBS_Reach import BBSReachDialog
        with mock.patch('gui.guiMain.ui_access.login_offers', return_value=offers):
            dlg = BBSReachDialog(self.root, link, tr, 'md2bbs')
        dlg._tab = self.tab
        self.root.update_idletasks()
        return dlg

    def test_grid_suggestion_and_actions(self):
        link = Link({'bbs.reach_profile': ('ok', prof(grid=grid(4, 4)))})
        dlg = self.dialog(link)
        self.assertEqual(link.asked, [('bbs.reach_profile', {'call': 'MD2BBS', 'way': ''})])
        self.assertEqual(len(dlg._grid.find_withtag('cell')), 7 * 24)
        self.assertEqual(len(dlg._grid.find_withtag(fr.CELL_GOOD)), 7 * 24)      # every hour reached
        self.assertEqual({dlg._grid.itemcget(i, 'text') for i in dlg._grid.find_withtag('mark')}, {'#'})
        self.assertIn('MD2BBS', dlg._head.cget('text'))
        self.assertIn('22:00-06:00', dlg._sug.cget('text'))
        self.assertNotIn('disabled', dlg._btn_apply.state())
        self.assertNotIn('disabled', dlg._btn_decline.state())
        dlg.close()
        self.tab.reach_closed.assert_called_once_with()

    def test_outside_and_unknown_cells(self):
        g = grid(0, 0)
        g['n'][0][3], g['k'][0][3] = 4, 0                       # Monday 03: tried, never reached
        raw = prof(grid=g, hours=4, reached=0, conn_window={'window_from': '20:00', 'window_to': '23:00',
                                                            'window_days': []})
        dlg = self.dialog(Link({'bbs.reach_profile': ('ok', raw)}))
        cv = dlg._grid
        self.assertIn(fr.CELL_BAD, cv.gettags(cv.find_withtag('0:3')[0]))
        self.assertIn('outside', cv.gettags(cv.find_withtag('0:10')[0]))      # no try, window shut
        self.assertIn(fr.CELL_UNKNOWN, cv.gettags(cv.find_withtag('0:21')[0]))  # no try, window open

    def test_broken_answer_offers_nothing(self):
        dlg = self.dialog(Link({'bbs.reach_profile': ('ok', {'call': 'MD2 BBS'})}))
        self.assertIn('disabled', dlg._btn_apply.state())
        self.assertIn('disabled', dlg._btn_decline.state())
        self.assertEqual(dlg._head.cget('text'), tr('bbs_reach_none'))

    def test_other_way_shows_but_offers_no_action(self):
        link = Link({'bbs.reach_profile': lambda a: ('ok', prof(way=a['way']))})
        dlg = self.dialog(link)
        from gui.bbs_gui.bbs_settings import reach_model as rm
        dlg._way_var.set(dlg._way_texts[rm.WAYS.index(fr.WAY_RADIO)])
        dlg._way_changed()
        self.assertEqual(link.asked[-1], ('bbs.reach_profile', {'call': 'MD2BBS', 'way': fr.WAY_RADIO}))
        self.assertIn('disabled', dlg._btn_apply.state())

    def test_login_without_the_profile_asks_nothing(self):
        link = Link({'bbs.reach_profile': ('ok', prof())})
        dlg = self.dialog(link, offers=False)
        self.assertEqual(link.asked, [])
        self.assertIn(tr('win_need_admin'), dlg._msg.cget('text'))
        self.assertIn('disabled', dlg._btn_apply.state())
        self.assertIn('disabled', dlg._way_box.state())

    def test_take_over_waits_for_unsaved_input(self):
        link = Link({'bbs.reach_profile': ('ok', prof()), 'bbs.reach_apply': ('ok', [True, ''])})
        dlg = self.dialog(link)
        self.tab.reach_may_apply.return_value = False
        dlg._apply()
        self.assertNotIn('bbs.reach_apply', [n for n, _a in link.asked])
        self.assertIn(tr('bbs_reach_save_first'), dlg._msg.cget('text'))
        self.tab.reach_taken_over.assert_not_called()

    def test_take_over_names_the_key_and_the_window_follows(self):
        link = Link({'bbs.reach_profile': ('ok', prof()), 'bbs.reach_apply': ('ok', [True, ''])})
        dlg = self.dialog(link)
        dlg._apply()
        self.assertIn(('bbs.reach_apply', {'call': 'MD2BBS', 'suggestion': fr.apply_key('MD2BBS', WIN)}), link.asked)
        self.tab.reach_taken_over.assert_called_once_with('MD2BBS', WIN)
        self.assertEqual(link.asked[-1][0], 'bbs.reach_profile')            # the core's state again
        self.assertIn(tr('bbs_reach_applied'), dlg._msg.cget('text'))

    def test_refused_take_over_changes_nothing(self):
        link = Link({'bbs.reach_profile': ('ok', prof()),
                     'bbs.reach_apply': ('ok', [False, 'not the current suggestion'])})
        dlg = self.dialog(link)
        dlg._apply()
        self.tab.reach_taken_over.assert_not_called()
        self.assertIn('not the current suggestion', dlg._msg.cget('text'))

    def test_decline(self):
        link = Link({'bbs.reach_profile': ('ok', prof()), 'bbs.reach_decline': ('ok', True)})
        dlg = self.dialog(link)
        dlg._decline()
        self.assertIn(('bbs.reach_decline', {'call': 'MD2BBS', 'suggestion': fr.apply_key('MD2BBS', WIN)}),
                      link.asked)
        self.tab.reach_taken_over.assert_not_called()


class TestWindowCopyFollows(unittest.TestCase):
    """ the settings window saves its copy whole (bbs.cfg_apply): after Take over it holds the core's values """

    def test_partner_tab_main_window_and_routing_tab(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        cfg = {'fwd_bbs_cfg': {'MD2BBS': {'dest_call': 'MD2BBS', 'conn_window': {}}}}
        main = BBSSettingsMain.__new__(BBSSettingsMain)
        main._pms_cfg, main._pms_cfg0 = cfg, copy.deepcopy(cfg)
        routing = BBSRoutingSettings.__new__(BBSRoutingSettings)
        routing._pms_cfg, routing._forms, routing._call = cfg, {}, 'MD2BBS'
        routing._base = routing._routing_now()
        routing._load = mock.Mock()
        main._tab_list = {'routing_settings': routing}
        tab = BBSPartnerSettings.__new__(BBSPartnerSettings)
        tab._pms_cfg, tab._root_win = cfg, main
        tab._base = tab._partners_now()
        tab.reach_taken_over('MD2BBS', WIN)
        entry = cfg['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((entry['conn_window'], entry['reach_window'], entry['reach_probe']), (WIN, WIN, True))
        self.assertEqual(main._pms_cfg0, cfg)                     # 'no change': OK and Cancel keep it
        self.assertEqual(tab._partners_now(), tab._base)
        self.assertEqual(routing._routing_now(), routing._base)
        routing._load.assert_called_once_with('MD2BBS')
        entry['conn_window']['window_days'].append(1)            # copies, not the suggestion's own dict
        self.assertEqual(WIN['window_days'], [5, 6])

    def test_may_apply_only_without_unsaved_input(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings.__new__(BBSPartnerSettings)
        tab._root_win = SimpleNamespace(has_changes=lambda: True)
        self.assertFalse(tab.reach_may_apply())
        tab._root_win = SimpleNamespace(has_changes=lambda: False)
        self.assertTrue(tab.reach_may_apply())


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Fit(unittest.TestCase):
    """ user rule GUI-290: 11 languages x 6 themes, 1.0 and +10 % fonts, 1280x720 and 1536x810 - no cut, no scroll.
        The longest state: a suggestion with the probe on (every line filled) """
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.geometry('200x100+0+0')
        self.addCleanup(self.root.destroy)

    def _misfits(self):
        from tkinter import ttk
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.bbs_gui.bbs_settings.guiBBS_Reach import BBSReachDialog
        from gui.gui_classes.guiCL_fit import SIZES, fit_report, settle
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad, rest, cases = [], None, 0
        raw = prof(grid=grid(4, 2), probe=True, conn_window=dict(WIN), adopted=dict(WIN))
        try:
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                for lang in sorted(LANG_IND.values()):
                    with mock.patch('gui.guiMain.ui_access.login_offers', return_value=None):
                        dlg = BBSReachDialog(self.root, Link({'bbs.reach_profile': ('ok', raw)}),
                                             lambda k, _l=lang: get_strTab(k, _l, warning=False), 'MD2BBS')
                    dlg._tab = mock.MagicMock()
                    dlg.deiconify()
                    settle(dlg)
                    bad += [dict(r, theme=theme, lang=lang) for r in fit_report(dlg)]
                    for width, height in SIZES:
                        dlg.geometry(f'{width}x{height}')
                        settle(dlg)
                        left = min(width - dlg.winfo_reqwidth(), height - dlg.winfo_reqheight())
                        rest = left if rest is None else min(rest, left)
                    cases += 1
                    dlg.close()
        finally:
            style.theme_use(theme0)
        print(f'GUI300FIT cases={cases} tightest rest={rest} px')
        return bad, cases

    def test_fits_all_languages_and_themes(self):
        bad, cases = self._misfits()
        self.assertEqual(bad, [], bad)
        self.assertGreaterEqual(cases, 11 * 4)

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            bad, _cases = self._misfits()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad)


if __name__ == '__main__':
    unittest.main()
