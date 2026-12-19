"""Characterisation tests (DEV-Statistik S1): column mapping and aggregation of the port statistic window
(gui/plots/guiPlotPort.py, _PlotPanel), without building any widget.

The panel reads PortStatistic rows by position; byte and count columns must match the table
(F5 in berichte/BERICHT_STATISTIK_ANALYSE.md: UI/UA counts were swapped, fixed in S2a).
"""
import unittest

from gui.plots.guiPlotPort import _PlotPanel

from stat_fake import COL, row


def _panel(rows):
    panel = _PlotPanel.__new__(_PlotPanel)          # no Tk: only the data part
    panel._cache_rows = rows
    return panel


class TestColumns(unittest.TestCase):

    def test_frame_types(self):
        self.assertEqual(_PlotPanel.FRAME_TYPES,
                         ['I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UA', 'UI', 'FRMR'])

    def test_byte_columns_match_table(self):
        for ft in _PlotPanel.FRAME_TYPES:
            self.assertEqual(_PlotPanel._BYTE_COL[ft], COL[ft], ft)

    def test_count_columns_match_table(self):
        for ft in _PlotPanel.FRAME_TYPES:
            self.assertEqual(_PlotPanel._COUNT_COL[ft], COL[f'n_{ft}'], ft)


class TestTableData(unittest.TestCase):

    def test_sums_per_type(self):
        rows = [row('2026-12-19 10:05:00', I=300, n_I=10, RR=32, n_RR=2, n_UI=5, UI=250, n_UA=1, UA=16),
                row('2026-12-19 10:06:00', I=100, n_I=4)]
        cnt, byt = _panel(rows).get_table_data()
        self.assertEqual((cnt['I'], byt['I']), (14, 400))
        self.assertEqual((cnt['RR'], byt['RR']), (2, 32))
        self.assertEqual((byt['UI'], byt['UA']), (250, 16))
        self.assertEqual((cnt['UI'], cnt['UA']), (5, 1))

    def test_empty_cache(self):
        cnt, byt = _panel(None).get_table_data()
        self.assertEqual(sum(cnt.values()) + sum(byt.values()), 0)

    def test_aggregate_bytes_and_counts(self):
        rows = [row('2026-12-19 10:05:00', I=300, n_I=10, SABM=15, n_SABM=1)]
        panel = _panel(rows)
        self.assertEqual(panel._compute_aggregate(['I', 'SABM'], 'port_data_bytes'), {'I': 300.0, 'SABM': 15.0})
        self.assertEqual(panel._compute_aggregate(['I', 'SABM'], 'port_data_count'), {'I': 10.0, 'SABM': 1.0})


if __name__ == '__main__':
    unittest.main()
