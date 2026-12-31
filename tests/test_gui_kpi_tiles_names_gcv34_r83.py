"""GCV-34 (admin part, KOORDINATION): the route audit's tiles differed between the local and the remote GUI in the
P176 comparison (two 'AX.25' tiles 'only remote'). The contents were the same: KpiTiles.set_data rebuilds its tiles
for every answer of a provider, and unnamed tiles got Tk's next numbers (!labelframe25 ...) - their paths depended on
how often the window had drawn before (locally 1, 5, 7, 11, 18 tiles; the remote GUI in other steps). Now a tile is
named by its place (tile0, tile1, ...): the same tiles have the same paths whatever came before, a rebuild with a
changing count (1 -> 18 -> 5) raises nothing and leaves no old tile."""
import tkinter as tk
from tkinter import ttk
import unittest

from core.statistics.types import Kpi


def kpis(n, pid='ax25_routes'):
    return [(pid, Kpi(f'k{i}', 'stat_win_no_data', float(i), 'count', public=False)) for i in range(n)]


class TestKpiTileNames(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def tiles(self):
        from gui.plots.statistic.panels import KpiTiles
        w = KpiTiles(self.root, lambda key: key)
        w.pack()
        return w

    @staticmethod
    def names(w):
        return sorted(str(c).rsplit('.', 1)[-1] for c in w.winfo_children())

    def test_same_paths_whatever_came_before(self):
        steps = self.tiles()
        for n in (1, 5, 7, 11, 18):                # as the local route audit draws them
            steps.set_data(kpis(n))
        once = self.tiles()
        once.set_data(kpis(18))                     # as a GUI that got all answers at once
        self.assertEqual(self.names(steps), self.names(once))
        self.assertEqual(self.names(once), sorted(f'tile{i}' for i in range(18)))

    def test_changing_count_no_old_tile_no_error(self):
        w = self.tiles()
        for n in (1, 18, 5, 0, 3, 18, 1):
            w.set_data(kpis(n))                     # a name of the last build is free again: no TclError
            frames = [c for c in w.winfo_children() if isinstance(c, ttk.LabelFrame)]
            self.assertEqual(len(frames), n)
            self.assertEqual(len(w._frames), n)
            self.assertEqual(len(w.tiles), n)
        self.assertEqual(self.names(w), ['tile0'])

    def test_values_follow_the_place(self):
        w = self.tiles()
        w.set_data(kpis(18))
        w.set_data(kpis(2, pid='aprs_routes'))
        by_name = {str(c).rsplit('.', 1)[-1]: c for c in w.winfo_children()}
        self.assertEqual(sorted(by_name), ['tile0', 'tile1'])
        self.assertEqual(by_name['tile1'].cget('text'), 'aprs_routes')
        self.assertEqual(set(w.tiles), {('aprs_routes', 'k0'), ('aprs_routes', 'k1')})


if __name__ == '__main__':
    unittest.main()
