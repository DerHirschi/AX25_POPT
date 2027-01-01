import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
KOORDINATION>GUI-321 (user find R83, remote GUI; GCV-2 of the Testwache):
(1) routing.snapshot for a net client (_net_form, PRIO 131) emptied a whole part over an eighth of the wire budget.
    'check' carries the settings next to its long lists - the remote routing window showed every switch off and
    the factory limits. Now a part keeps its settings, numbers and texts; only its lists get shorter (the time
    lists inside the rows first, newest kept), named in lists_cut. Live-like forms x1 / x10 / x20.
(2) is tests/test_gui_routing_cfg_masked_gcv2.py (the GUI guard for a section the core sends masked).
Counter-check: on the old _net_form the x10 'check' part comes empty. Calls MD<n>xxx, addresses RFC 5737.
"""
import time
import tkinter as tk
import unittest
from unittest import mock

from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES, FLAP_DAMP_LIMITS
from core.routing import routing_ui_port as rup
from tests.display_ok import display_ok
from fit_themes import each_theme  # noqa: E402


def not_default_cfg() -> dict:
    cfg = {key: not on for key, on in CHECK_SWITCHES.items()}
    for key, (default, low, high) in CHECK_LIMITS.items():
        cfg[key] = default + 1 if default < high else default - 1
    return cfg


def not_default_flap() -> dict:
    cfg = {'on': True}
    for key, (default, low, high) in FLAP_DAMP_LIMITS.items():
        cfg[key] = default + 1 if default < high else default - 1
    return cfg


def live_check(scale: int) -> dict:
    """ the form of the user's screenshot (23 ways, a history, a lock log), scale times as many rows """
    now = time.time()
    pairs = [{'dest': f'MD{2 + n % 7}D{n:04d}', 'nbr': f'MD3N{n % 25:02d}', 'state': 'suspect' if n % 3 else 'ok',
              'fails': n % 4, 'oks': 1, 'since': now - 600, 'last': 'timeout', 'blocked': False,
              'last_check': now - 60, 'level': 0, 'factor': 1, 'probes': 0, 'until': 0.0, 'step_since': 0.0,
              'step_until': 0.0,
              'events': [{'time': now - 30 * e, 'ok': bool(e % 2), 'source': 'auto', 'detail': 'NRR timeout ' * 3}
                         for e in range(19, -1, -1)]} for n in range(23 * scale)]   # newest last (deque)
    return {'cfg': not_default_cfg(), 'pause': '', 'used': 2304, 'budget': 8000, 'used_manual': 0,
            'next_auto': now + 60, 'sent': {'auto': 26, 'manual': 0}, 'next_cyclic': 0.0, 'pending': 0,
            'manual': [], 'pairs': pairs, 'verify': [], 'segments': [{'a': 'MD2AAA', 'b': 'MD3BBB', 'dests': [f'MD2D{n:03d}']
                                                                     * 4} for n in range(10 * scale)],
            'hints': {}, 'recheck_gap': 300,
            'locklog': [{'time': now - n, 'text': 'lock MD2AAA via MD3BBB ' * 2} for n in range(100 * scale)],
            'flap': {'cfg': not_default_flap(), 'rows': [{'call': f'MD4F{n:02d}', 'factor': 16} for n in range(5)]}}


def answer(scale: int) -> dict:
    return {'check': live_check(scale), 'peers': [], 'parts': ['check', 'peers'], 'time': 1.0}


def budget() -> int:
    from core.ui_port.queries import RESULT_MAX_BYTES
    return int(RESULT_MAX_BYTES * rup.NET_BUDGET)


class TestNetForm(unittest.TestCase):

    def test_live_forms_keep_the_settings(self):
        for scale in (1, 10, 20):
            with self.subTest(scale=scale):
                out = rup._net_form(answer(scale))
                check = out['check']
                self.assertNotIn('check', out.get('parts_cut', []))
                self.assertEqual(check['cfg'], not_default_cfg())
                self.assertEqual(check['flap']['cfg'], not_default_flap())
                self.assertEqual((check['used'], check['budget'], check['sent']), (2304, 8000, {'auto': 26,
                                                                                                'manual': 0}))
                self.assertLessEqual(rup._wire_size(check), budget() // 8)
                self.assertLessEqual(rup._wire_size(out), budget())
                self.assertTrue(check['pairs'])                               # some ways are still there

    def test_small_form_whole_and_big_form_says_what(self):
        small = {'check': {'cfg': not_default_cfg(), 'pairs': [], 'locklog': []}, 'parts': ['check'], 'time': 1.0}
        self.assertEqual(rup._net_form(small), small)
        out = rup._net_form(answer(10))
        self.assertIn('check', out['lists_cut'])
        self.assertTrue(any(p.startswith('check.') for p in out['lists_cut']['check']))

    def test_core_sends_the_total_of_a_cut_list(self):
        for scale in (10, 20):
            out = rup._net_form(answer(scale))
            self.assertEqual(out['lists_total'].get('check.pairs'), 23 * scale)
            self.assertLess(len(out['check']['pairs']), 23 * scale)
            self.assertNotIn('check.pairs.events', out['lists_total'])     # time lists: no row count
        self.assertNotIn('lists_total', rup._net_form({'check': {'cfg': {}}, 'parts': ['check'], 'time': 1.0}))

    def test_time_lists_keep_the_newest(self):
        out = rup._net_form(answer(10))['check']
        whole = live_check(10)
        if out['locklog']:
            self.assertEqual(out['locklog'][-1], whole['locklog'][-1])
        for pair in out['pairs']:
            self.assertTrue(pair['events'])
            self.assertLess(len(pair['events']), len(whole['pairs'][0]['events']))
            self.assertEqual(pair['events'][-1]['detail'], whole['pairs'][0]['events'][-1]['detail'])
            self.assertGreater(pair['events'][-1]['time'], pair['events'][0]['time'] if len(pair['events']) > 1
                               else 0)
            self.assertEqual(pair['events'][-1]['ok'], whole['pairs'][0]['events'][-1]['ok'])

    def test_every_part_keeps_its_numbers(self):
        """ the other parts that may be big: stats / traffic / auto / locks / stability / ip - a dict with numbers
        and a long list keeps the numbers; a plain list keeps its first rows """
        rows = [{'call': f'MD5R{n:04d}', 'text': 'z' * 80} for n in range(4000)]
        for part in ('traffic', 'auto', 'locks', 'stability', 'ip'):
            with self.subTest(part=part):
                out = rup._net_form({part: {'cfg': {'on': True, 'limit': 7}, 'total': 4000, 'rows': rows},
                                     'parts': [part], 'time': 1.0})
                self.assertEqual(out[part]['cfg'], {'on': True, 'limit': 7})
                self.assertEqual(out[part]['total'], 4000)
                self.assertLess(len(out[part]['rows']), 4000)
        out = rup._net_form({'changes': rows, 'parts': ['changes'], 'time': 1.0})
        self.assertTrue(out['changes'])
        self.assertEqual(out['changes'][-1], rows[-1])                   # 'changes': newest last, kept

    def test_shrink_always_ends(self):
        deep = {'a': {'b': {'c': [{'events': list(range(500))} for _ in range(300)]}}, 'n': 1}
        out = rup._shrink(deep, 2000, 'x', {})
        self.assertEqual(out['n'], 1)
        self.assertLessEqual(rup._wire_size(out), 2000)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteCheckTab(unittest.TestCase):
    """ end to end: the net form of a live-like x10 table into the check tab - the core's values, unlocked """

    def test_values_arrive(self):
        from gui.routing.tab_check import CheckTab
        root = tk.Tk()
        root.withdraw()
        try:
            tab = CheckTab(root, mock.MagicMock())
            tab.update_snapshot(rup._net_form(answer(10)))
            shown = {key: bool(var.get()) for key, var in tab._sw.items()}
            shown.update({key: int(var.get()) for key, var in tab._lim.items()})
            want = not_default_cfg()
            self.assertEqual(shown, {key: want[key] for key in shown})
            self.assertEqual(int(tab._flap_lim['flaps'].get()), not_default_flap()['flaps'])
            self.assertFalse(any(w.instate(['disabled']) for w in tab._cfg_controls))
        finally:
            root.destroy()

    def test_ways_line_names_the_core_total(self):
        """ GCV-1: a shortened way list says '<shown> of <all>' with the core's number; a whole list 'a/b' """
        from gui.routing.tab_check import CheckTab
        root = tk.Tk()
        root.withdraw()
        try:
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=1):
                tab = CheckTab(root, mock.MagicMock())
                tab.update_snapshot(rup._net_form(answer(10)))
                shown = len(tab.pairs.tree.get_children())
                self.assertLess(shown, 230)
                self.assertTrue(tab._ways_label.cget('text').endswith(f'{shown} of 230'), tab._ways_label.cget('text'))
                tab.update_snapshot(answer(1))                           # local: the whole list
                shown = len(tab.pairs.tree.get_children())               # the filter (problem ways) shows part
                self.assertTrue(tab._ways_label.cget('text').endswith(f'{shown}/23'), tab._ways_label.cget('text'))
        finally:
            root.destroy()



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFitWaysOf(unittest.TestCase):
    """ the check tab with the shortened x10 form ('<n> of <all>' and the lists_cut note in the status line):
    11 languages x themes, 1280x720 and 1536x810, also 10 % wider fonts """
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
        from tkinter import ttk
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_check import CheckTab
        snap = rup._net_form(answer(20))
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=lang):
                note = get_strTab('rt_lists_cut', lang).format(parts=', '.join(snap['lists_cut']['check']))
                for width, height in self.SIZES:
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    ttk.Label(top, text=note).pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    tab = CheckTab(sub, mock.MagicMock())
                    sub.add(tab, text='Tab')
                    tab.update_snapshot(snap)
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
