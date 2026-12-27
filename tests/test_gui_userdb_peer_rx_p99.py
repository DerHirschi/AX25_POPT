import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 99 (DW_EMPFANGSGUETE 7, KOORDINATION): the reception quality of a station in the user DB window, tab
"Stations", frame "Learned link parameters" - below the table for the chosen port one line with the level
median (range), n and the FX.25 share (texts of DEV-Direwolf's rx_quality_view, the same as in the MH cell) and the
level over time as a small line. Built from the reception samples rx_level / rx_fec of the peer_params record
(DEV-AX25). Counter checks: a record without reception samples (no Dire Wolf port) shows nothing of it; broken
samples are skipped, never an error. Calls invented (MD<n>xxx)."""
import unittest

from gui.UserDB import peer_rx_view as rxv
from UserDB import peer_params as pp
from tests import test_gui_userdb_peer_params as tp

T = {'dw_rxq_level': 'Receive level', 'dw_rxq_fx25': 'FX.25 share'}.get


def rx_record(levels, fecs=(), port=0):
    rec = pp.empty_record('MD2ABC', port, now=1000)
    rec['samples']['rx_level'] = [[v, 1.0, 1000 + i * 600, 0] for i, v in enumerate(levels)]
    rec['samples']['rx_fec'] = [[v, 1.0, 1000 + i * 600, 0] for i, v in enumerate(fecs)]
    return rec


class TestView(unittest.TestCase):
    def test_summary_in_the_shape_of_ext_rx_quality(self):
        rec = rx_record([50, 40, 60, 52], [1, 0, 0, 1])
        self.assertEqual(rxv.summary_of(rec), {
            'rx_level': {'med': 51.0, 'lo': 40, 'hi': 60, 'n': 4}, 'last_level': 52,
            'rx_fec': {'fx25_share': 0.5, 'n': 4}, 'last_fec': 1})
        self.assertEqual(rxv.line(rec, T), 'Receive level: 51 (40–60), n=4 · FX.25 share: 50 %, n=4')
        self.assertEqual(rxv.series(rec), [(1000, 50), (1600, 40), (2200, 60), (2800, 52)])

    def test_spark_line_lowest_at_the_bottom(self):
        pts = rxv.spark_points([(0, 40), (10, 60), (20, 50)], 100, 30, pad=0)
        self.assertEqual(pts, [0.0, 30.0, 50.0, 0.0, 100.0, 15.0])
        self.assertEqual(rxv.spark_points([(0, 50), (0, 50)], 100, 30, pad=0), [0.0, 15.0, 100.0, 15.0])
        self.assertEqual(rxv.spark_points([(0, 50)], 100, 30), [])

    def test_counter_check_no_reception_samples_nothing(self):
        rec = tp.record('MD2ABC', 0, rx=False)
        self.assertIsNone(rxv.summary_of(rec))
        self.assertEqual((rxv.line(rec, T), rxv.series(rec)), ('', []))
        for broken in (None, {}, {'samples': None}, {'samples': {'rx_level': [['x', 1, 2, 0], [5], None, [True, 1, 1, 0]]}}):
            self.assertIsNone(rxv.summary_of(broken), broken)
            self.assertEqual(rxv.series(broken), [])
        rec = rx_record([], [0, 0])                                 # FEC only: the share, no level row
        self.assertEqual(rxv.line(rec, T), 'FX.25 share: 0 %, n=2')


class TestFrame(tp._Base):
    def test_line_and_time_course_of_the_chosen_port(self):
        self.store.records[self.call][1] = tp.record(self.call, 0)            # port 0 (shown first) with reception
        self.store.records[self.call][0] = tp.record(self.call, 1, rx=False)
        win = self.open()
        frame = win._peer_params_frame
        self.wait(frame)
        self.root.update()
        self.assertEqual(frame._port_var.get(), '0')
        self.assertIn('Receive level: ', frame._rx_var.get())
        self.assertIn('FX.25 share: 25 %, n=12', frame._rx_var.get())
        self.assertEqual(frame._rx_box.winfo_manager(), 'grid')
        self.assertTrue(frame._spark.find_withtag('rx_level'))
        self.assertIn(' – ', frame._spark_tip)
        frame._port_var.set('1')                                    # counter check: no reception samples there
        frame._show_port()
        self.assertEqual((frame._rx_var.get(), frame._rx_box.winfo_manager()), ('', ''))
        self.assertFalse(frame._spark.find_withtag('rx_level'))
        frame.show('')                                              # nothing chosen: nothing of it
        self.assertEqual(frame._rx_box.winfo_manager(), '')


if __name__ == '__main__':
    unittest.main()
