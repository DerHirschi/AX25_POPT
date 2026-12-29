"""PRIO 162 S3 (KOORDINATION>GUI-253, sketch DEV-Direwolf/planung/SKIZZE_P162_GUETE_MH_STATISTIK.md section 2): the
MH column 'Signal' - cell from the live cell or mh.list's rxq_cell (old: in brackets, a Treeview colours no cells),
visibility (a Dire Wolf port or a value, a filter on another port hides it), sort with empty cells last in both
directions, the row tooltip, width 80 px; the row parm_rxq_days in the MH limits dialog. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMH import mh_facade as fm
from gui.guiMH import mh_limits_dlg as ld
from gui.guiMH import rx_cells as rc
from gui.guiMH import rxq_column as rxc
from tests.display_ok import display_ok

DW = {1: {'parm_ext_instance': 'dw1'}, 2: {'parm_ext_instance': ''}}
NO_DW = {2: {'parm_ext_instance': ''}}


def ent(call='MD2ABC', cell='', srt=None, old=False):
    return NS(own_call=call, rxq_cell=cell, rxq_sort=srt, rxq_old=old)


def tr(key):
    return get_strTab(key, 1)


class TestColumnModel(unittest.TestCase):
    def test_cell_text(self):
        self.assertEqual(rxc.cell_text(ent(cell='▆ 52 FX')), '▆ 52 FX')
        self.assertEqual(rxc.cell_text(ent(cell='▄ 47', old=True)), '(▄ 47)')        # older than 24 h
        self.assertEqual(rxc.cell_text(ent(cell='▄ 47', old=True), {'text': '▆ 55', 'sort': (3, 55)}), '▆ 55')
        self.assertEqual(rxc.cell_text(ent()), '')                                      # no dash
        self.assertEqual(rxc.cell_text(NS(own_call='MD2ABC')), '')                      # an old row

    def test_shown(self):
        self.assertTrue(rxc.shown(DW, []))                          # a Dire Wolf port
        self.assertFalse(rxc.shown(NO_DW, ['']))
        self.assertTrue(rxc.shown(NO_DW, ['▄ 47']))                 # a value (a port that was DW once)
        self.assertTrue(rxc.shown(NO_DW, [], live_any=True))
        self.assertFalse(rxc.shown(DW, ['▄ 47'], port_filter='2'))  # filtered to a port that is none
        self.assertTrue(rxc.shown(DW, [], port_filter='1'))
        self.assertFalse(rxc.shown(None, []))

    def test_sort_strongest_first_empty_last_both_ways(self):
        ents = [ent('MD1A', '', None), ent('MD1B', '▂ 18', (1, 18)), ent('MD1C', '▆ 52', (3, 52)),
                ent('MD1D', '', None), ent('MD1E', '▆ 40', (3, 40)), ent('MD1F', '30', (0, 30))]
        self.assertEqual([e.own_call for e in rxc.sort_entries(ents)],
                         ['MD1C', 'MD1E', 'MD1B', 'MD1F', 'MD1A', 'MD1D'])
        self.assertEqual([e.own_call for e in rxc.sort_entries(ents, reverse=True)],
                         ['MD1F', 'MD1B', 'MD1E', 'MD1C', 'MD1A', 'MD1D'])

    def test_tip_text(self):
        stored = {'ts': 1767000000.0, 'last': 52, 'fec': 1, 'dec': 80, 'days': []}
        summary = {'rx_level': {'med': 50, 'lo': 40, 'hi': 60, 'n': 12}, 'rx_fec': {'fx25_share': 0.5, 'n': 12}}
        text = rxc.tip_text(tr, stored=stored, summary=summary)
        lines = text.split('\n')
        self.assertEqual(lines[0], f"{tr('dw_rxq_level')}: 50 (40–60), n=12")
        self.assertIn(f"{tr('dw_rxq_fx25')}: 50 %, n=12", lines)
        self.assertIn(f"{tr('dw_rxq_dec')}: 80 %", lines)
        self.assertTrue(lines[-1].startswith(tr('dw_rxq_last') + ': '))
        self.assertEqual(rxc.tip_text(tr), '')
        self.assertIn(f"{tr('dw_rxq_dec')}: 33 %", rxc.tip_text(tr, stored=stored, live_dec=33))   # live first


class TestFacade(unittest.TestCase):
    def test_row_fields(self):
        e = fm.MHEnt({'call': 'MD2ABC', 'rxq_cell': '▆ 52 FX', 'rxq_sort': [3, 52], 'rxq_old': True})
        self.assertEqual((e.rxq_cell, e.rxq_sort, e.rxq_old), ('▆ 52 FX', (3, 52), True))
        e = fm.MHEnt({'call': 'MD2ABC'})                                    # an older core
        self.assertEqual((e.rxq_cell, e.rxq_sort, e.rxq_old), ('', None, False))

    def test_sorted_here(self):
        facade = fm.FacadeMH.__new__(fm.FacadeMH)
        asked = []
        rows = [{'call': 'MD1A', 'port_id': 1}, {'call': 'MD1B', 'port_id': 1, 'rxq_cell': '▂ 18', 'rxq_sort': [1, 18]},
                {'call': 'MD1C', 'port_id': 1, 'rxq_cell': '▆ 52', 'rxq_sort': [3, 52]}]
        facade._pages = lambda name, **args: asked.append(args) or rows
        facade._axip = lambda: {}
        facade._cached = lambda _key, fnc: fnc()
        got = [e.own_call for e in facade.get_sort_mh_entry('rxq', False).values()]
        self.assertEqual(got, ['MD1C', 'MD1B', 'MD1A'])
        self.assertEqual(asked[-1]['sort'], 'last')                         # the core knows no sort 'rxq'
        got = [e.own_call for e in facade.get_sort_mh_entry('rxq', True).values()]
        self.assertEqual(got, ['MD1B', 'MD1C', 'MD1A'])                     # empty last, also reversed
        facade.get_sort_mh_entry('call', False)
        self.assertEqual(asked[-1]['sort'], 'call')


class TestRxCellsLive(unittest.TestCase):
    def test_live_cell_with_stage_and_decoder_share(self):
        got = {}
        with mock.patch('gui.guiMH.rx_cells.ui_access.core_query_async',
                        lambda _o, _n, done, **_a: got.setdefault('done', done) and 1):
            rx = rc.RxCells('owner')
            rx.ask()
        self.assertFalse(rx.any_live)
        got['done'](True, '', {'version': 1, 'cells': [
            {'call': 'MD2ABC', 'port': 1, 'last_level': 52, 'last_fec': 1, 'dec': 80},
            {'call': 'MD3ABC', 'port': 1, 'last_level': 30, 'last_fec': 0}]})
        self.assertEqual(rx.live('md2abc', 1)['text'], '▆ 52 FX')
        self.assertEqual(rx.dec('MD2ABC', 1), 80)
        self.assertEqual(rx.live('MD3ABC', 1)['text'], '30')
        self.assertIsNone(rx.dec('MD3ABC', 1))
        self.assertIsNone(rx.live('MD4ABC', 1))
        self.assertEqual(rx.cell('MD2ABC', 1), '52 FX')                     # PRIO 99 a unchanged
        self.assertTrue(rx.any_live)


class TestLimitsRow(unittest.TestCase):
    def test_same_range_as_the_core(self):
        from core.ext_process import rx_quality
        self.assertEqual((ld.RXQ_DAYS[1], ld.RXQ_DAYS[2:]), (rx_quality.RXQ_DAYS, tuple(rx_quality.RXQ_DAYS_RANGE)))
        for value, want in ((None, 90), (3, 7), (400, 365), (30, 30), ('30', 90), (True, 90)):
            self.assertEqual(ld.rxq_days(value), want)
        self.assertEqual(ld.current({'parm_rxq_days': 120})['parm_rxq_days'], 120)

    def test_texts_in_every_language(self):
        for lang in range(11):
            for key in ('mh_lim_rxq_days', 'mh_col_rxq', 'mh_tip_rxq'):
                with self.subTest(key=key, lang=lang):
                    text = get_strTab(key, lang)
                    self.assertTrue(text and text != key)
        self.assertEqual(get_strTab('mh_col_rxq', 0), 'Signal')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindowParts(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_heading_fits_80_px_in_every_language(self):
        font = tkfont.nametofont('TkHeadingFont')
        for lang in range(11):
            with self.subTest(lang=lang):
                self.assertLessEqual(font.measure(get_strTab('mh_col_rxq', lang)) * 1.1 + 10, rxc.WIDTH)

    def stand_in(self, cfgs, cells_any=False, port_filter=''):
        from gui.guiMH import guiMH as g
        cols = ('mh_call', 'mh_port', 'mh_proto', 'mh_rxq')
        from tkinter import ttk
        tree = ttk.Treeview(self.root, columns=cols)
        win = NS(_tree=tree, _cols_rxq=cols, _cols_plain=cols[:3], _rxq_any=cells_any,
                 _rx_cells=NS(any_live=False), _port_filter_var=tk.StringVar(self.root, value=port_filter))
        with mock.patch.object(g, '_cfg', lambda _w: NS(get_port_CFGs=lambda: cfgs)):
            g.MHWin._rxq_visibility(win)
        return tuple(tree.cget('displaycolumns'))

    def test_visibility_by_displaycolumns(self):
        self.assertIn('mh_rxq', self.stand_in(DW))
        self.assertNotIn('mh_rxq', self.stand_in(NO_DW))
        self.assertIn('mh_rxq', self.stand_in(NO_DW, cells_any=True))
        self.assertNotIn('mh_rxq', self.stand_in(DW, cells_any=True, port_filter='2'))

    def test_row_tip_without_answer_asks_again_after_the_wait(self):
        """ R78 (test_gui_ask_again_r73): a refused / timed-out ask is never 'nothing' for good """
        from tkinter import ttk
        from gui.guiMH import guiMH as g
        tree = ttk.Treeview(self.root, columns=('mh_call', 'mh_port', 'mh_rxq'))
        iid = tree.insert('', 'end', values=('MD2ABC', '1 AX', '▆ 52'))
        win = NS(_tree=tree, _rxq_tip=NS(column='#3'), _rxq_tips={}, _getTabStr=tr, _rx_cells=None)
        win._rxq_ask = lambda call, port: g.MHWin._rxq_ask(win, call, port)
        asked, clock = [], [100.0]
        with mock.patch.object(g.ui_access, 'core_query_async',
                               lambda _o, name, done, **a: asked.append((name, a, done)) or len(asked)), \
                mock.patch.object(g.time, 'monotonic', lambda: clock[0]):
            self.assertEqual(g.MHWin._rxq_tip_text(win, iid), '')
            self.assertEqual([(n, a) for n, a, _d in asked], [('mh.rxq', {'call': 'MD2ABC', 'port_id': 1}),
                                                             ('ext.rx_quality', {'call': 'MD2ABC', 'port': 1})])
            for _n, _a, done in asked:
                done(False, 'query timed out', None)
            self.assertEqual(g.MHWin._rxq_tip_text(win, iid), '')
            self.assertEqual(len(asked), 2, 'the wait first')
            clock[0] += g.RXQ_TIP_S + 1
            g.MHWin._rxq_tip_text(win, iid)
            self.assertEqual(len(asked), 4, 'asked again after the wait')
            asked[2][2](True, '', {'ts': 1767000000.0, 'last': 52, 'fec': 0, 'dec': 80, 'days': []})
            asked[3][2](False, 'refused', None)                             # below admin: the stored rows
            self.assertIn(f"{tr('dw_rxq_dec')}: 80 %", g.MHWin._rxq_tip_text(win, iid))
            win._rxq_tip = NS(column='#1')
            self.assertEqual(g.MHWin._rxq_tip_text(win, iid), '', 'only over the column')

    def test_limits_dialog_has_the_row_and_fits(self):
        for lang in range(11):
            with self.subTest(lang=lang):
                dlg = ld.MHLimitsDialog(self.root, lambda key, la=lang: get_strTab(key, la), owner=NS())
                self.root.update()
                self.assertIn('parm_rxq_days', dlg.vars)
                self.assertEqual(dlg.vars['parm_rxq_days'].get(), '90')
                self.assertLess(dlg.winfo_reqwidth(), 1280)
                self.assertLess(dlg.winfo_reqheight(), 640)
                dlg.destroy()


if __name__ == '__main__':
    unittest.main()
