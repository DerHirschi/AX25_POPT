import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 67 stage 2 (DEV-Statistik): statistics window tables with a call column get 'Monitor: only this call'
and 'Station monitor' in the row menu; greyed on the total row; nothing sends, disconnects or deletes (N5). """
import unittest
from types import SimpleNamespace

import tkinter as tk

import tk_main_thread_gc  # noqa: F401  (Tk freed in the main thread)
from gui.gui_classes import guiCL_row_menu as rm
from gui.plots.statistic.panels import TablePanel
from gui.plots.statistic.window import StatWindow


def tr(key):
    return key


def table_def(first='call'):
    return {'id': 't', 'title_key': 'x', 'columns': [{'id': first, 'title_key': first, 'unit': 'text'},
                                                     {'id': 'frames', 'title_key': 'frames', 'unit': 'count'}]}


class TestStatisticsRowMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('no display')
        cls.root.withdraw()
        rm.install(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.top = tk.Toplevel(self.root)

    def tearDown(self):
        self.top.destroy()

    def _fill(self, panel):
        panel.set_data(SimpleNamespace(rows=[['MD1ABC-7', 12]], total=['Total', 12]))

    @staticmethod
    def _labels(lines):
        return [lab for _k, lab, _e, _p in lines]

    def test_call_table_actions(self):
        got = []
        panel = TablePanel(self.top, table_def(), tr, call_actions=[('rm_filter_call', lambda c: got.append(('f', c))),
                                                                     ('sm_menu', lambda c: got.append(('sm', c)))])
        self._fill(panel)
        lines = panel.tree.menu.lines('0', 'frames')
        labels = self._labels(lines)
        get = panel.tree._getTabStr          # rm_* / sm_* keys are shown translated
        self.assertEqual(labels[:2], [get('rm_filter_call'), get('sm_menu')])
        self.assertIn(get('rm_copy_rows'), labels)
        for low in ('send', 'disc', 'delete', 'del_'):
            self.assertFalse([lab for lab in labels if low in lab.lower()], labels)
        for _k, _lab, enabled, payload in lines[:2]:
            self.assertTrue(enabled)
            payload[0](payload[1])
        self.assertEqual(got, [('f', 'MD1ABC-7'), ('sm', 'MD1ABC-7')])
        total = panel.tree.menu.lines('total', 'call')
        self.assertEqual([e for _k, _l, e, _p in total[:2]], [False, False])

    def test_no_call_column_or_no_actions(self):
        plain = TablePanel(self.top, table_def('port'), tr, call_actions=[('sm_menu', print)])
        self._fill(plain)
        sm = plain.tree._getTabStr('sm_menu')
        self.assertNotIn(sm, self._labels(plain.tree.menu.lines('0', 'port')))
        bare = TablePanel(self.top, table_def(), tr)
        self._fill(bare)
        self.assertNotIn(sm, self._labels(bare.tree.menu.lines('0', 'call')))

    def test_window_actions(self):
        filters, opened, userdb = [], [], []
        root_win = SimpleNamespace(
            mon_filter=SimpleNamespace(to_config=lambda: {}),
            set_mon_filter=lambda cfg: filters.append(cfg),
            toplevel_manager=SimpleNamespace(open_station_monitor=lambda call: opened.append(call),
                                             open_user_db_win=lambda ent_key='': userdb.append(ent_key)))
        fake = SimpleNamespace(_root_win=root_win)
        fake._filter_only_call = lambda call: StatWindow._filter_only_call(fake, call)
        actions = StatWindow._call_actions(fake)
        self.assertEqual([k for k, _cb in actions], ['rm_filter_call', 'sm_menu', 'rm_open_userdb'])   # PRIO 149
        for _k, cb in actions:
            cb('md1abc-7*')
        self.assertEqual((opened, userdb), (['MD1ABC-7'], ['MD1ABC-7']))
        self.assertEqual(filters[0]['calls']['patterns'], ['MD1ABC-7'])
        self.assertTrue(filters[0]['enabled'])
        self.assertEqual(StatWindow._call_actions(SimpleNamespace(_root_win=SimpleNamespace())), [])


if __name__ == '__main__':
    unittest.main()
