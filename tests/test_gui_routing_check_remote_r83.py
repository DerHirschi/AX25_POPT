import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
User find R83 (remote GUI, routing window > Netz > Prüfung): the remote window showed every switch off and the
factory limits, list, budget and history empty - and 'Übernehmen' could write the factory values to the remote
core. Cause: routing.snapshot for a net client (core _net_form, PRIO 131) empties a part over an eighth of the
budget (parts_cut); the tab took the empty 'check' as the stored config.
Now: the tab shows exactly the core's values; a part without them greys every setting and writes nothing; an apply
writes only the fields that changed (none: nothing). The routing window says which parts were cut.
Counter-check: on the old state the cut part filled the factory values and an apply sent them all. Calls MD<n>xxx.
"""
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES, FLAP_DAMP_LIMITS
from tests.display_ok import display_ok
from fit_themes import each_theme  # noqa: E402

LANG = 'gui.routing.tab_check.POPT_CFG.get_guiCFG_language'


def not_default_cfg() -> dict:
    """ every switch the other way, every limit off its factory value (inside its range) """
    cfg = {key: not on for key, on in CHECK_SWITCHES.items()}
    for key, (default, low, high) in CHECK_LIMITS.items():
        cfg[key] = default + 1 if default < high else default - 1
        assert low <= cfg[key] <= high
    return cfg


def not_default_flap() -> dict:
    cfg = {'on': True}
    for key, (default, low, high) in FLAP_DAMP_LIMITS.items():
        cfg[key] = default + 1 if default < high else default - 1
    return cfg


def check_part(pairs=1, events=1) -> dict:
    now = time.time()
    rows = [{'dest': f'MD{2 + n % 7}D{n:02d}', 'nbr': 'MD3NBR', 'state': 'ok', 'fails': 0, 'since': now - 60,
             'last_check': now - 30, 'last': '', 'until': 0,
             'events': [{'time': now - e, 'ok': True, 'source': 'auto', 'detail': 'x' * 40} for e in range(events)]}
            for n in range(pairs)]
    return {'cfg': not_default_cfg(), 'flap': {'cfg': not_default_flap(), 'rows': []}, 'used': 2304,
            'budget': 8000, 'sent': {'auto': 26, 'manual': 0}, 'pause': None, 'next_auto': now + 60,
            'pairs': rows, 'manual': []}


class TestChangedOnly(unittest.TestCase):
    def test_only_changed_fields(self):
        from gui.routing.tab_check import changed_only
        stored = {'passive': True, 'min_gap': 120, 'per_dest': 4}
        self.assertEqual(changed_only({'passive': True, 'min_gap': 120, 'per_dest': 4}, stored), {})
        self.assertEqual(changed_only({'passive': False, 'min_gap': '120', 'per_dest': 5}, stored),
                         {'passive': False, 'per_dest': 5})
        self.assertEqual(changed_only({'verify': False}, stored), {'verify': False})     # unknown key: written


class TestCoreNetForm(unittest.TestCase):
    """ the core's net form: a big 'check' part keeps its settings (KOORDINATION>GUI-321); a part that is cut
    anyway (parts_cut) the tab never takes as the stored config """

    def test_big_check_part_keeps_the_settings_for_the_net(self):
        """ KOORDINATION>GUI-321: kept settings, shorter lists (lists_cut); it was emptied before """
        from core.routing.routing_ui_port import _net_form
        out = _net_form({'check': check_part(pairs=40, events=20), 'parts': ['check'], 'time': 1.0})
        self.assertNotIn('check', out.get('parts_cut', []))
        self.assertEqual(out['check']['cfg'], not_default_cfg())
        self.assertIn('check', out['lists_cut'])
        small = _net_form({'check': check_part(), 'parts': ['check'], 'time': 1.0})
        self.assertEqual(small['check']['cfg'], not_default_cfg())       # a small part comes whole


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTab(unittest.TestCase):

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = mock.MagicMock()
        from gui.routing.tab_check import CheckTab
        self.tab = CheckTab(self.root, self.win)
        self.tab.pack()

    def tearDown(self):
        self.root.destroy()

    def shown(self):
        tab = self.tab
        values = {key: bool(var.get()) for key, var in tab._sw.items()}
        values.update({key: int(var.get()) for key, var in tab._lim.items()})
        flap = {key: int(var.get()) for key, var in tab._flap_lim.items()}
        flap['on'] = bool(tab._flap_on.get())
        return values, flap

    def writes(self):
        return [c for c in self.win.command.call_args_list
                if c.args and c.args[0] in ('routing.check_set', 'routing.flap_damp_set')]

    def disabled(self, widgets):
        return [w.instate(['disabled']) for w in widgets]

    def test_shows_exactly_the_core_values(self):
        self.tab.update_snapshot({'check': check_part(), 'peers': []})
        values, flap = self.shown()
        want = not_default_cfg()
        self.assertEqual(values, {key: want[key] for key in values})
        self.assertEqual(flap, not_default_flap())
        self.assertFalse(any(self.disabled(self.tab._cfg_controls + self.tab._flap_controls)))

    def test_apply_without_change_writes_nothing(self):
        self.tab.update_snapshot({'check': check_part(), 'peers': []})
        self.tab._apply()
        self.tab._flap_apply()
        self.assertEqual(self.writes(), [])

    def test_apply_writes_only_the_changed_field(self):
        self.tab.update_snapshot({'check': check_part(), 'peers': []})
        self.tab._lim['min_gap'].set(str(not_default_cfg()['min_gap'] + 5))
        self.tab._apply()
        self.tab._flap_lim['flaps'].set(str(not_default_flap()['flaps'] + 1))
        self.tab._flap_apply()
        sent = [(c.args[0], c.kwargs['values']) for c in self.writes()]
        self.assertEqual(sent, [('routing.check_set', {'min_gap': not_default_cfg()['min_gap'] + 5}),
                                ('routing.flap_damp_set', {'flaps': not_default_flap()['flaps'] + 1})])

    def test_cut_part_greys_and_writes_nothing(self):
        """ the counter-check of the user's screenshots: the remote core's 'check' cut from the answer """
        self.tab.update_snapshot({'check': check_part(), 'peers': []})
        before = self.shown()
        self.tab.update_snapshot({'check': {}, 'peers': [], 'parts_cut': ['check']})
        self.assertEqual(self.shown(), before)                          # no factory values put in the fields
        self.tab._apply()
        self.tab._flap_apply()
        self.tab._switch('passive')
        self.tab._flap_switch()
        self.assertEqual(self.writes(), [])
        self.assertTrue(all(self.disabled(self.tab._cfg_controls + self.tab._flap_controls)))
        self.assertNotIn('0 B', self.tab._budget.cget('text'))
        said = [c.args[0] for c in self.win.set_status.call_args_list]
        self.assertTrue(said and 'rt_check_cfg_unknown' not in said[-1])    # a text, said in the status line
        self.tab.update_snapshot({'check': check_part(), 'peers': []})  # the values come: unlocked again
        self.assertFalse(any(self.disabled(self.tab._cfg_controls)))

    def test_first_snapshot_cut(self):
        """ the remote window opened on a big table: the fields never had a value - still nothing written """
        self.tab.update_snapshot({'check': {}, 'peers': [], 'parts_cut': ['check']})
        self.tab._apply()
        self.tab._flap_apply()
        self.assertEqual(self.writes(), [])


class TestWindowSaysCut(unittest.TestCase):
    def test_status_once_per_tab(self):
        from gui.routing.routing_window import RoutingWindow
        said = []
        win = mock.MagicMock()
        win._getTabStr = lambda k: 'cut: {parts}' if k == 'rt_parts_cut' else k
        win.set_status = lambda text, tag='': said.append(text)
        win._cut_said = None
        tab = object()
        snap = {'parts_cut': ['check', 'locks'], 'parts': {'check', 'locks', 'peers'}}
        RoutingWindow._say_cut(win, tab, {'status', 'check', 'peers'}, snap)
        RoutingWindow._say_cut(win, tab, {'status', 'check', 'peers'}, snap)
        RoutingWindow._say_cut(win, tab, {'status', 'peers'}, {'parts_cut': [], 'parts': {'peers'}})
        self.assertEqual(said, ['cut: check'])


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        for key in ('rt_check_cfg_unknown', 'rt_check_nothing_changed', 'rt_parts_cut'):
            self.assertEqual(len(STR_TABLE_GUI_R83[key]), 11, key)
            self.assertEqual(len(set(STR_TABLE_GUI_R83[key])), 11, key)
        for text in STR_TABLE_GUI_R83['rt_parts_cut']:
            self.assertIn('MD', text.format(parts='MD'))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFitCut(unittest.TestCase):
    """ the tab with the cut part (notes in the limit, budget and flap frames) fits like the full one (R49) """
    SIZES = ((1280, 720), (1536, 810))

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_check import CheckTab
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch(LANG, return_value=lang), \
                    mock.patch('gui.routing.routing_window.POPT_CFG.get_guiCFG_language', return_value=lang):
                for width, height in self.SIZES:
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    tab = CheckTab(sub, mock.MagicMock())
                    sub.add(tab, text='Tab')
                    tab.update_snapshot({'check': {}, 'peers': [], 'parts_cut': ['check']})
                    for _ in range(3):
                        top.update()
                    rows += [(lang, width, r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
