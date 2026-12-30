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
        out = rup._shrink(deep, 2000, 'x', set())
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


if __name__ == '__main__':
    unittest.main()
