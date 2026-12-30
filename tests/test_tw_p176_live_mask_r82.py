"""
KOORDINATION>TESTWACHE-192: the PRIO 176 comparison masks live values. PortStat "Disk free" moved from 45.7 to 45.6 %
between the local and the remote take; a row with that label (every GUI language) has its numbers masked, other rows
keep theirs, and the label itself is never masked away. Tk-free.
"""
import unittest

from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from tests.gui_compare import snap


class TestLiveRowMask(unittest.TestCase):

    def test_disk_free_takes_compare_equal(self):
        a = snap.mask_live_row(['sensors', 'Disk free', '45.7 %', ''])
        b = snap.mask_live_row(['sensors', 'Disk free', '45.6 %', ''])
        self.assertEqual(a, b)
        self.assertEqual(a, ['sensors', 'Disk free', '<LIVE> %', ''])

    def test_every_language_of_the_label(self):
        labels = [t for t in STR_TABLE_AUTOMATION['stat_k_sensors_disk_free'] if t]
        self.assertGreaterEqual(len(labels), 2)
        for label in labels:
            with self.subTest(label=label):
                self.assertEqual(snap.mask_live_row(['sensors', label, '12,5 %']), ['sensors', label, '<LIVE> %'])

    def test_other_rows_keep_their_numbers(self):
        row = ['ports', 'Frames', '45.7 %', '3']
        self.assertEqual(snap.mask_live_row(row), row)

    def test_a_label_with_a_digit_stays(self):
        """ the label cell is never touched, even if a language had a digit in it """
        snap_labels = snap.LIVE_LABELS
        self.addCleanup(setattr, snap, 'LIVE_LABELS', snap_labels)
        snap.LIVE_LABELS = frozenset({'Disk 1 free'})
        self.assertEqual(snap.mask_live_row(['Disk 1 free', '7 %']), ['Disk 1 free', '<LIVE> %'])

    def test_snapshot_of_a_tree_uses_it(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        tree = ttk.Treeview(root, columns=('a', 'b', 'c'))
        tree.insert('', 'end', values=('sensors', 'Disk free', '45.7 %'))
        tree.insert('', 'end', values=('ports', 'Frames', '45.7 %'))
        rows = snap._tree_rows(tree)
        self.assertEqual([r[2] for r in rows], [['sensors', 'Disk free', '<LIVE> %'], ['ports', 'Frames', '45.7 %']])


if __name__ == '__main__':
    unittest.main()
