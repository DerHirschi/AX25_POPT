import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 120 cut 1/2: the BBS window without cut widgets at 1280x720 and 1536x810, in all 11 GUI languages, every tab
(Operation > Overview / Queue / Partner / Statistics, Diagnostics > Events / Hold log / Receive errors / Counters),
normal, with 10 % wider fonts and
in every theme (fit_themes: built in + awdark/awlight); the tables filled with blown-up rows (P131: 2000 events,
100 hold rows, 200 receive errors, 5000 queue mails, 50 partners on 3 ports, long texts). FIT-REST: the tightest rest of the button rows in the log.
Invented calls only.
"""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import LANG_IND
from fit_themes import THEMES  # noqa: F401,E402  (the list of the host)
from tests.bbs_fwdq_fake import FwdQFake, icons
from tests.display_ok import display_ok

SIZES = ((1280, 720), (1536, 810))
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'
LANG_ROWS = 'gui.routing.common.POPT_CFG.get_guiCFG_language'
LONG = 'Timeout beim Connect, dritter Versuch, Block bis zum nächsten Fenster des Partners ' * 2


def answers():
    events = [{'seq': i, 'ts': 1_800_000_000 + i, 'kind': ('fwd', 'error', 'hold', 'reject')[i % 4],
               'partner': f'MD{i % 9 + 1}BBS', 'bid': f'{i}_MD2BBS', 'text': LONG[:200],
               'severity': ('info', 'warn', 'error')[i % 3], 'detail': {}} for i in range(1, 2001)]
    hold = [{'ts': 1_800_000_000 + i, 'bid': f'{i}_MD2BBS', 'action': 'hold', 'reason_key': 'passive_pn',
             'by_call': 'MD1BBS', 'via': 'MD3BBS'} for i in range(100)]
    rx = [{'name': f'20270101-0000{i:02d}_MD2BBS_{i}.mail', 'size': 4096, 'partner': 'MD2BBS', 'bid': f'{i}_MD2BBS',
           'reason': LONG[:120], 'mtime': 1_800_000_000} for i in range(200)]
    # cut 3: the longest WP state, 30 FWDNEG results, the 200 step lines the core keeps, 50 drafts (P131 forms)
    wp = {f'MD{i}BBS': {'kind': 'calls', 'requests': 200, 'open': 1, 'done': 199, 'no_answer': 99, 'cut': 36,
                        'todo': 36, 'start': 1_800_000_000, 'next': 1_800_003_600} for i in range(1, 51)}
    results = [{'call': f'MD{i}BBS', 'side': 'AB'[i % 2], 'result': LONG[:40], 'time': 1_800_000_000}
               for i in range(1, 31)]
    steps = [{'seq': i, 'ts': 1_800_000_000 + i, 'call': f'MD{i % 30 + 1}BBS', 'side': 'AB'[i % 2],
              'text': LONG[:200]} for i in range(1, 201)]
    drafts = [{'call': f'MD{i}BBS', 'side': 'A', 'time': 1_800_000_000 + i, 'pn': True, 'bl': True,
               'bin': ['B1', 'B2'], 'dist_out': ['EU', 'DEU', 'WW'], 'topic_out': ['ALL', 'TECH'],
               'haddr': f'MD{i}BBS.#AB.DEU.EU'} for i in range(1, 51)]
    return {'bbs.events': {'events': events, 'last_seq': 2000}, 'bbs.hold_log': {'rows': hold, 'offset': 0, 'next': 100},
            'bbs.rx_errors': rx, 'bbs.passive_stats': dict({f'rx_{k}': 10 for k in 'PBT'}, drop_dup=3),
            'bbs.wp_ask_state': wp, 'bbs.fwdneg_status': {'running': [], 'results': results, 'transcripts': []},
            'bbs.fwdneg_log': {'steps': steps, 'last_seq': 200}, 'bbs.fwdneg_drafts': drafts,
            # F5 off (the hint shown, worst case) and (f) 50 partners with every column filled
            'bbs.netx_state': {'box': {'wp_ask': False},
                               'partners': [{'call': f'MD{i}BBS', 'popt': bool(i % 2),
                                             'wp': {'out': ('off', 'on', 'auto')[i % 3], 'interval': 'weekly',
                                                    'last': 1_800_000_000, 'rx': 1_800_000_000, 'ask_auto': True}}
                                            for i in range(1, 51)]}}


def snapshot(_owner, name):
    partners = [{'call': f'MD{i}BBS', 'port_id': 1, 'state': 'wait', 'progress': None, 'q_pn': i, 'q_bl': i * 3,
                 'last_ts': 1_800_000_000, 'last_ok': True, 'next_ts': 1_800_003_600, 'errors': 0, 'reason': '',
                 'speed': None} for i in range(1, 51)]
    return {'bbs.state': {'on': True, 'bbs_call': 'MD1BBS', 'h_addr': 'MD1BBS.#AB.DEU.EU', 'fwd_on': True,
                          'fwd_paused': False, 'active': 0, 'new': 4, 'hold': 2, 'queue': 37, 'partners': partners,
                          'more': 0, 'events': []},
            'bbs.fwd_q_state': {'ports': {i: {'block_timer': 0, 'block_byte_c': 0, 'block_tasks': 0}
                                          for i in range(8)}, 'partners': {}}}.get(name)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestBBSWindowFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.answers = answers()
        from gui.guiMain import ui_access

        def query_async(_owner, name, done, /, **_args):
            value = cls.answers.get(name)
            done(value is not None, '', value)
            return 1
        cls.patches = [patch.object(ui_access, 'core_query_async', query_async),
                       patch.object(ui_access, 'snapshot', snapshot),
                       patch.object(ui_access, 'core_query_cancel', lambda *_a: None),
                       patch.object(ui_access, 'core_query', lambda _o, name, **_a: cls.answers.get(name))]
        cls.patches += list(FwdQFake().patches())
        for p in cls.patches:
            p.start()
        cls.root_win = SimpleNamespace(main_win=cls.root, toplevel_manager=SimpleNamespace(bbs_win=None), style=None,
                                       guiIcon=icons())

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.root.destroy()

    def misfits(self, sizes=SIZES, rests=None, langs=None):
        from gui.bbs_gui.bbs_window import model as bm
        from gui.bbs_gui.bbs_window.window import BBSWindow
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in (range(len(LANG_IND)) if langs is None else langs):
            with patch(LANG, return_value=lang), patch(LANG_ROWS, return_value=lang):
                win = BBSWindow(self.root_win)
                try:
                    for width, height in sizes:
                        win.geometry(f'{width}x{height}+0+0')
                        for area, key in bm.TABS:
                            win.show(area, key)
                            if key == 'wp':         # cut 3: a partner with its state and the longest answer line
                                wp = win._wp
                                wp.partner_var.set('MD1BBS')
                                wp.say(max((wp._t(k).format('MD1BBS') for k in ('bbs_wpa_failed', 'bbs_wpa_busy',
                                                                                 'bbs_wpa_bad', 'bbs_wpa_done')),
                                           key=len))
                            if key == 'boxes':
                                win._runs_table.tree.selection_set('MD1BBS/B')
                            for _ in range(3):
                                win.update()
                            rows += [(lang, width, key, r) for r in guiCL_fit.overflow(win)]
                            bar = {'events': win._ev_bar, 'hold': win._hold_bar, 'rx': win._rx_bar,
                                   'boxes': win._box_bar}.get(key)
                            if rests is not None and bar is not None and width == 1280:
                                rests.append((bar.winfo_width() - bar.winfo_reqwidth(), key, lang))
                finally:
                    win.destroy_win()
        return rows

    def test_fits(self):
        # KOORDINATION Mac finding (R83): POPT_FUNK_FIT_PART='i.n' runs every n-th language (blocks of <= 5 min)
        from fit_parts import env_slice
        self.assertEqual(self.misfits(langs=env_slice(range(len(LANG_IND)), 'langs')), [])

    def test_fits_in_every_theme_with_wider_fonts(self):
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        from fit_parts import env_slice
        themes = env_slice(__import__('fit_themes').ready(style), 'themes')     # POPT_FUNK_FIT_PART: a slice
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows, rests = [], []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in themes:
                style.theme_use(theme)
                rows += [(theme,) + r for r in self.misfits(rests=rests)]
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])
        rest = min(rests)
        print(f'\nFIT-REST BBS window: tightest button row {rest[0]} px ({rest[1]}, lang {rest[2]}, 1280, +10 %, '
              f'{len(themes)} themes)', file=sys.stderr)
        self.assertGreaterEqual(rest[0], 0, sorted(rests)[:5])


if __name__ == '__main__':
    unittest.main()
