""" PRIO 167 (R80): a big routing table is put in by blocks, one per Tk round (SortableTree.set_rows_blocks; the
nodes tab at x50 filled 9100 rows at a stretch, 0.6 s). Small tables as before at once; a newer table drops the rest
of an older one; the sort holds also when only an earlier block changed; busy() lets a block wait (bounded). """
import time
import tkinter as tk
import unittest

from gui.routing import common
from gui.routing.common import SortableTree

COLS = [('name', 'Name', 80), ('n', 'N', 40)]


def _rows(count, offset=0):
    return [(f'MD{i:05d}', (f'MD{i:05d}', (i * 7 + offset) % 1000), ()) for i in range(count)]


class TestRowsBlocks(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.table = SortableTree(self.root, COLS, translate=False)
        self.done = []

    def tearDown(self):
        self.root.destroy()

    def _pump(self, limit=5.0):
        end = time.monotonic() + limit
        while not self.done and time.monotonic() < end:
            self.root.update()

    def _ids(self):
        return list(self.table.tree.get_children(''))

    def test_small_table_at_once(self):
        self.table.set_rows_blocks(_rows(50), done=lambda: self.done.append(1))
        self.assertEqual(len(self._ids()), 50)
        self.assertEqual(self.done, [1])

    def test_big_table_by_blocks_never_all_at_a_stretch(self):
        started = time.monotonic()
        self.table.set_rows_blocks(_rows(3500), done=lambda: self.done.append(1))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(len(self._ids()), common.ROWS_BLOCK, 'only the first block in the call itself')
        self.assertEqual(self.done, [])
        self._pump()
        self.assertEqual(self.done, [1])
        self.assertEqual(len(self._ids()), 3500)

    def test_sort_holds_when_only_an_earlier_block_changed(self):
        self.table._sort = ('n', False)
        rows = _rows(2500)
        self.table.set_rows_blocks(rows, done=lambda: self.done.append(1))
        self._pump()
        self.done.clear()
        changed = list(rows)
        changed[0] = (rows[0][0], (rows[0][1][0], 999999), ())         # first block only
        self.table.set_rows_blocks(changed, done=lambda: self.done.append(1))
        self._pump()
        self.assertEqual(self._ids()[-1], rows[0][0], 'sorted after the last block')

    def test_newer_table_drops_the_rest(self):
        self.table.set_rows_blocks(_rows(3500), done=lambda: self.done.append('old'))
        self.table.set_rows(_rows(10))
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            self.root.update()
        self.assertEqual(len(self._ids()), 10)
        self.assertEqual(self.done, [], 'the older fill does not go on')

    def test_busy_waits_bounded(self):
        busy = [True]
        self.table.set_rows_blocks(_rows(2500), done=lambda: self.done.append(1), busy=lambda: busy[0])
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.root.update()
        self.assertEqual(len(self._ids()), 0, 'waits while busy')
        busy[0] = False
        self._pump()
        self.assertEqual(len(self._ids()), 2500)
        busy[0] = True
        self.done.clear()
        self.table.set_rows_blocks(_rows(2500, offset=1), done=lambda: self.done.append(1), busy=lambda: True)
        self._pump(limit=common.BLOCK_WAIT_MAX_S * 3 + 2)
        self.assertEqual(self.done, [1], 'not longer than BLOCK_WAIT_MAX_S per block')


if __name__ == '__main__':
    unittest.main()
