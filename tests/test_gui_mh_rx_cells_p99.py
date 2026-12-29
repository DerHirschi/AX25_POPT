import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 99 a (DW_EMPFANGSGUETE 7, KOORDINATION): the MH column "quality" - the last receive level of a station per
port with ' FX' / ' IL2P' (DEV-Direwolf's rx_quality_view.text_cell), from ext.rx_cells over query_async with
since = the last version (nothing new: cells None, the shown cells stay). Never waiting in the Tk thread; refused
(no Dire Wolf, a remote client below admin) the cells stay empty and after three refusals it waits longer before
the next ask (NETMAP-LEER R73: never 'no more'); the
window closing cancels the ticket. The column comes after EAX/DAMA, its value is the last one of the row (the
indexes of the others stay). Fit of the MH window: tests/test_gui_userdb_mh_fit. Calls MD<n>xxx."""
import unittest
from unittest import mock

from gui.guiMH import rx_cells as rc

UA = 'gui.guiMH.rx_cells.ui_access'


class Ui:
    def __init__(self):
        self.asked, self.done, self.cancelled = [], {}, []

    def ask(self, _owner, name, done, **args):
        self.asked.append((name, args))
        self.done[len(self.asked)] = done
        return len(self.asked)


class TestRxCells(unittest.TestCase):
    def setUp(self):
        self.ui = Ui()
        for p in (mock.patch(UA + '.core_query_async', self.ui.ask),
                  mock.patch(UA + '.core_query_cancel', lambda _o, t: self.ui.cancelled.append(t))):
            p.start()
            self.addCleanup(p.stop)
        self.rx = rc.RxCells('owner')

    def test_asks_with_the_version_and_keeps_cells_when_nothing_is_new(self):
        self.rx.ask()
        self.rx.ask()                                       # one ticket at a time
        self.assertEqual(self.ui.asked, [('ext.rx_cells', {'since': -1})])
        self.ui.done[1](True, '', {'version': 7, 'cells': [
            {'call': 'md2abc', 'port': 1, 'last_level': 52, 'last_fec': 1},
            {'call': 'MD2ABC', 'port': 1, 'last_level': 30, 'last_fec': 0},     # older: the first one counts
            {'call': 'MD3ABC', 'port': 2, 'last_level': 48.4, 'last_fec': 2},
            {'call': 'MD4ABC', 'port': 1, 'last_level': None}]})               # no level: no cell
        self.assertEqual((self.rx.cell('MD2ABC', 1), self.rx.cell('md3abc', '2')), ('52 FX', '48 IL2P'))
        self.assertEqual((self.rx.cell('MD2ABC', 2), self.rx.cell('MD4ABC', 1), self.rx.cell('MD2ABC', 'x')),
                         ('', '', ''))
        self.rx.ask()
        self.assertEqual(self.ui.asked[-1], ('ext.rx_cells', {'since': 7}))
        self.ui.done[2](True, '', {'version': 7, 'cells': None})                # nothing new
        self.assertEqual(self.rx.cell('MD2ABC', 1), '52 FX')
        self.rx.ask()
        self.ui.done[3](True, '', {'version': 8, 'cells': []})                  # the data are gone (a reset)
        self.assertEqual(self.rx.cell('MD2ABC', 1), '')

    def test_counter_check_refused_stays_empty_waits_after_three_and_asks_again(self):
        clock, real = [100.0], rc.AskAgain
        with mock.patch('gui.guiMH.rx_cells.AskAgain', lambda: real(clock=lambda: clock[0])):
            self.rx = rc.RxCells('owner')
        for n in range(1, rc.REFUSED_MAX + 1):
            self.rx.ask()
            self.ui.done[n](False, 'query timed out', None)
        self.assertFalse(self.rx.off, 'a timeout is not off for good (NETMAP-LEER)')
        self.rx.ask()
        self.assertEqual(len(self.ui.asked), rc.REFUSED_MAX, 'not at once: the wait first')
        self.assertEqual(self.rx.cell('MD2ABC', 1), '')
        clock[0] += 60
        self.rx.ask()
        self.assertEqual(len(self.ui.asked), rc.REFUSED_MAX + 1, 'asked again after the wait')
        self.ui.done[rc.REFUSED_MAX + 1](True, '', {'version': 3, 'cells': [
            {'call': 'MD2ABC', 'port': 1, 'last_level': 40, 'last_fec': 0}]})
        self.assertEqual(self.rx.cell('MD2ABC', 1), '40')
        self.rx.ask()
        self.assertEqual(len(self.ui.asked), rc.REFUSED_MAX + 2, 'an answer: asked at once again')

    def test_broken_answers_change_nothing_and_close_cancels(self):
        self.rx.ask()
        self.ui.done[1](True, '', {'version': 2, 'cells': [None, 'x', {'call': 'MD2ABC'}]})
        self.assertEqual(self.rx.cell('MD2ABC', 1), '')
        self.rx.ask()
        self.rx.close()
        self.assertEqual(self.ui.cancelled, [2])
        self.ui.done[2](True, '', {'version': 3, 'cells': [{'call': 'MD2ABC', 'port': 1, 'last_level': 5}]})
        self.assertEqual(self.rx.cell('MD2ABC', 1), '')     # after close nothing lands
        self.rx.ask()
        self.assertEqual(len(self.ui.asked), 2)


class TestMHColumn(unittest.TestCase):
    def setUp(self):
        from tests import test_gui_userdb_mh_fit as fx
        self.fx = fx
        fit = fx.TestUserDBAndMHFit('test_mh_window_other_themes')     # only its setUp (GUI-2-108: split names)
        fit.setUp()
        self.addCleanup(fit.tearDown)                       # last: the cwd back, the temp dir away
        self.addCleanup(fit.doCleanups)                     # first: the window root and the patches
        self.rw = fit.rw

    def test_column_after_eax_dama_with_the_cell(self):
        from gui.guiMH.guiMH import MHWin
        win = MHWin(self.rw)
        self.addCleanup(self.fx.TestUserDBAndMHFit._close, win)
        shown = list(win._cols_rxq)     # PRIO 162: shown only with a Dire Wolf port or a value (tests there)
        self.assertEqual(shown[shown.index('mh_proto') + 1], 'mh_rxq')
        self.assertEqual(win._tree.heading('mh_rxq', 'text'), win._getTabStr('mh_col_rxq'))
        from types import SimpleNamespace as NS
        from datetime import datetime
        ent = lambda call, port: NS(own_call=call, port_id=port, port='AX', axip_add=('', 0), dx_alarm=False,
                                    locator='JO31', distance=12, proto='', pac_n=3, rej_n=0, route=[],
                                    axip_fail=0, first_seen=datetime(2026, 12, 1), last_seen=datetime(2026, 12, 2))
        win._port_filter_var.set('')
        win._rx_cells._cells = {('MD2ABC', 1): '52 FX'}
        win._format_tree_ent({'a': ent('MD2ABC', 1), 'b': ent('MD3ABC', 1), 'c': ent('MD2ABC', 2)})
        rows = [v for v, _dx in win._tree_data]
        self.assertEqual([r[-1] for r in rows], ['52 FX', '', ''])     # counter checks: other call, other port
        self.assertEqual((rows[0][0], rows[0][1], rows[0][4]), ('MD2ABC', '1 AX', '3'))   # the others in place
        self.assertEqual(len(rows[0]), len(win._tree['columns']))


if __name__ == '__main__':
    unittest.main()
