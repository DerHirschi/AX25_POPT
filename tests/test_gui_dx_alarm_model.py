import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G7: DX alarm table in the MH window - alarm time and reason columns (Tk-free model + table fill)."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from cfg.string_tab import STR_TABLE
from gui.guiMH.dx_alarm_model import alarm_row, reason_text

TR = {'dxa_reason_new': 'New station', 'dxa_reason_lastseen': 'Back after {} days',
      'dxa_reason_dist': 'Distance', 'dxa_reason_trace': 'APRS tracer'}.get
FMT = lambda t: t.strftime('%d.%m.%y %H:%M:%S')
TS = datetime(2026, 12, 19, 14, 30, 0)


def hist(**kw):
    ent = {'ts': TS, 'port_id': 0, 'call_str': 'MD1TES', 'via': '', 'path': ['DIGI1'], 'loc': 'JO00AA',
           'dist': 123, 'typ': 'MHEARD', 'key': 'x'}
    ent.update(kw)
    return ent


class TestModel(unittest.TestCase):
    def test_reasons(self):
        self.assertEqual(reason_text(hist(), TR), '')                         # older entry: no reason
        self.assertEqual(reason_text(hist(reason='new'), TR), 'New station')
        self.assertEqual(reason_text(hist(reason='lastseen', unseen_days=12), TR), 'Back after 12 days')
        self.assertEqual(reason_text(hist(reason='lastseen', unseen_days='x'), TR), 'Back after 0 days')
        self.assertEqual(reason_text(hist(reason='dist'), TR), 'Distance')
        self.assertEqual(reason_text(hist(typ='TRACE'), TR), 'APRS tracer')
        self.assertEqual(reason_text(hist(reason='other'), TR), '')

    def test_row_with_and_without_mh_entry(self):
        mh = SimpleNamespace(pac_n=7, first_seen=datetime(2026, 12, 1, 8, 0), last_seen=TS)
        row = alarm_row(hist(reason='dist'), mh, TR, FMT)
        self.assertEqual(row, ('MD1TES', '19.12.26 14:30:00', 'Distance', '0', 'JO00AA', '123', '7', 'DIGI1',
                               '01.12.26 08:00:00', '19.12.26 14:30:00'))
        row = alarm_row(hist(ts=None), None, TR, FMT)
        self.assertEqual(row[1], '')
        self.assertEqual(row[6:], ('n/a', 'DIGI1', 'n/a', 'n/a'))

    def test_texts(self):
        for key in ('dxa_col_time', 'dxa_col_reason', 'dxa_reason_new', 'dxa_reason_lastseen', 'dxa_reason_dist',
                    'dxa_reason_trace'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        for txt in STR_TABLE['dxa_reason_lastseen']:
            self.assertIn('3', txt.format(3))


class TestAlarmTableFill(unittest.TestCase):
    def test_rows_match_tree_columns(self):
        import tkinter as tk
        from tkinter import ttk
        from gui.guiMH import guiMH
        try:
            root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        try:
            his = {'a': hist(reason='new'), 'b': hist(call_str='MD2XYZ', port_id=1, typ='TRACE')}
            mh = SimpleNamespace(get_dx_alarm_perma_his=lambda: his,
                                 mh_get_data_fm_call=lambda call, port: None,
                                 get_sort_mh_entry=lambda: {})     # Fern-S2: one mh.list read
            columns = ('mh_call', 'mh_alarm_ts', 'mh_alarm_reason', 'mh_port', 'mh_loc', 'mh_dist', 'mh_nPackets',
                       'mh_route', 'mh_first_seen', 'mh_last_seen')
            tree = ttk.Treeview(root, columns=columns, show='headings')
            from gui.gui_classes.guiCL_tables import PagedTree
            fake = SimpleNamespace(get_mh=lambda: mh, _port_filter_var=SimpleNamespace(get=lambda: ''),
                                   _old_alarm_his_len=-1, _alarm_tree_data=[], _alarm_tree=tree,
                                   _alarm_pages=PagedTree(tree),
                                   _getTabStr=lambda k: STR_TABLE[k][1])
            guiMH.MHWin._format_alarm_tree_data(fake, False)
            guiMH.MHWin._update_alarm_tree(fake)
            rows = [tree.item(i, 'values') for i in tree.get_children()]
            self.assertEqual([r[0] for r in rows], ['MD2XYZ', 'MD1TES'])         # newest first
            self.assertEqual([r[2] for r in rows], ['APRS tracer', 'New station'])
            self.assertTrue(all(len(r) == len(columns) for r in rows))
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
