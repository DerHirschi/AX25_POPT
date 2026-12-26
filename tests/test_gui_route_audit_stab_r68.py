import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 96 stage E 9.3 (doc/protokolle/ROUTING_STABILITAET.md, DEV-GUI): the route audit window shows the nine
stability counters of the neighbour table in four columns (Susp., Refused/Flood, Held n/s, demoted_h; nine would be
~1325 px at 1280x720), the single suspect values in the cell tooltip, '–' for hours before R68; the CSV export
keeps its columns."""
import unittest

TR = '{}'.format


class TestAuditColumns(unittest.TestCase):
    def test_four_columns_and_dash_before_r68(self):
        from gui.route_audit.model import stab_cell, stab_tip
        row = {'tnn64': 2, 'p3': 1, 'p4': 0, 'p5': 1, 'out_refused': 5, 'flood': 2, 'hold_unreach': 3,
               'hold_s': 120, 'demoted_h': 2}
        self.assertEqual([stab_cell(row, c) for c in ('susp', 'ref_flood', 'held', 'demoted_h')],
                         ['4', '5/2', '3/120', '2'])
        old = dict.fromkeys(row)                                   # hours without a record: None
        self.assertEqual([stab_cell(old, c) for c in ('susp', 'ref_flood', 'held', 'demoted_h')], ['–'] * 4)
        self.assertEqual(stab_tip(row, 'susp', TR).splitlines(),
                         ['ra_lb_c_tnn64: 2', 'ra_lb_c_p3: 1', 'ra_lb_c_p4: 0', 'ra_lb_c_p5: 1'])
        self.assertEqual(stab_tip(old, 'susp', TR), '')
        self.assertEqual(stab_tip(row, 'held', TR), '')

    def test_window_width_and_csv(self):
        from gui.route_audit import window as rw
        from gui.route_audit.model import NEIGHBOUR_EXPORT
        self.assertLessEqual(sum(w for _c, _k, w, _a in rw.NBR_COLS), 1150)     # 9 single columns: ~1325 px
        keys = {c: k for c, k, _w, _a in rw.NBR_COLS}
        self.assertTrue(all(c in keys for c in NEIGHBOUR_EXPORT))           # the CSV keeps its columns
        self.assertEqual(rw.NBR_COLS[-1][0], 'last')


if __name__ == '__main__':
    unittest.main()
