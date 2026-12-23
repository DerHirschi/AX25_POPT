"""
R47 PRIO 28 (KOORDINATION>GUI-142): pipe, converse and locator windows, second part.

    P1 new pipe tabs were labelled len(tab_list): after a delete two tabs had the same number
    P2 a pipe or converse window that failed to build stayed registered (the next open only lifted it)
    L1 locator: after a calculation the old locator overwrote coordinates the user changed;
       0.0 (equator, Greenwich) counted as missing
Example calls MD<n>xxx only.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock


def _root_or_skip(case):
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        case.skipTest(f'no display: {ex}')
    root.withdraw()
    case.addCleanup(root.destroy)
    return root


class TestPipeTabs(unittest.TestCase):
    def test_tab_numbers_stay_unique_after_delete(self):
        from gui.settings.guiPipeToolSettings import PipeToolSettings
        labels = {}
        notebook = SimpleNamespace(add=lambda frame, text: labels.__setitem__(frame, text),
                                   select=lambda *a: None)
        win = SimpleNamespace(tabControl=notebook, tab_list=[], _tab_no=0)
        tabs = [SimpleNamespace(own_tab=f'f{n}') for n in range(4)]
        for tab in tabs[:3]:
            PipeToolSettings._add_tab(win, tab)
        del win.tab_list[1]
        labels.pop('f1')
        PipeToolSettings._add_tab(win, tabs[3], select=False)
        self.assertEqual(len(set(labels.values())), len(labels), f'two tabs with the same number: {labels}')


class TestFailedBuild(unittest.TestCase):
    def test_pipe_window(self):
        from gui.settings.guiPipeToolSettings import PipeToolSettings
        root = _root_or_skip(self)
        manager = SimpleNamespace(settings_win=None)
        root_win = SimpleNamespace(main_win=root, toplevel_manager=manager)

        def register_then_fail(win, rw):
            rw.toplevel_manager.settings_win = win
            raise RuntimeError('build failed')
        with mock.patch.object(PipeToolSettings, '_build', register_then_fail):
            with self.assertRaises(RuntimeError):
                PipeToolSettings(root_win)
        root.update()
        self.assertIsNone(manager.settings_win, 'the half built pipe window stayed registered')
        self.assertEqual([w for w in root.winfo_children() if isinstance(w, tk.Toplevel)], [])

    def test_converse_window(self):
        from gui.converse_win.window import ConverseWin
        root = _root_or_skip(self)
        manager = SimpleNamespace(converse_win=None)
        root_win = SimpleNamespace(main_win=root, toplevel_manager=manager)
        with mock.patch.object(ConverseWin, '_build', side_effect=RuntimeError('build failed')):
            with self.assertRaises(RuntimeError):
                ConverseWin(root_win, source=lambda: {}, start=lambda target: target())
        root.update()
        self.assertIsNone(manager.converse_win, 'the half built converse window stayed registered')
        self.assertEqual([w for w in root.winfo_children() if isinstance(w, tk.Toplevel)], [])


class TestLocatorSource(unittest.TestCase):
    def test_zero_is_a_place(self):
        from gui.guiLocatorCalc import coord_or_none
        self.assertEqual(coord_or_none('0', 90.0), 0.0)
        self.assertEqual(coord_or_none('0.0', 180.0), 0.0)
        self.assertIsNone(coord_or_none('', 90.0))
        self.assertIsNone(coord_or_none('91', 90.0))

    def test_position_source(self):
        from gui.guiLocatorCalc import position_source
        shown = ('JO62QM', '52.520833', '13.375000')
        self.assertEqual(position_source('JO62QM', '52.520833', '13.375000', shown), 'loc')   # nothing changed
        self.assertEqual(position_source('JO62QM', '48.1', '11.5', shown), 'coords',
                         'changed coordinates were overwritten by the old locator')
        self.assertEqual(position_source('JN58TD', '52.520833', '13.375000', shown), 'loc')
        self.assertEqual(position_source('JN58TD', '48.1', '11.5', shown), 'loc')             # both: locator
        self.assertEqual(position_source('', '0', '0', None), 'coords')                       # Null Island
        self.assertEqual(position_source('JO62QM', '', '', None), 'loc')
        self.assertEqual(position_source('JO62QM', '48.1', '11.5', None), 'loc')               # first run: as before
        self.assertEqual(position_source('', 'x', '1', None), '')

    def test_calculation_follows_changed_coordinates(self):
        from gui import guiLocatorCalc as lc
        root = _root_or_skip(self)
        win = SimpleNamespace()
        for name in ('loc_var_1', 'lat_var_1', 'lon_var_1', 'loc_var_2', 'lat_var_2', 'lon_var_2', 'dist_var'):
            setattr(win, name, tk.StringVar(root, value=''))
        win._update_map = lambda: None
        win._resolve_position = lambda *a: lc.LocatorCalculator._resolve_position(win, *a)
        win.lat_var_1.set('52.52')
        win.lon_var_1.set('13.37')
        win.loc_var_2.set('JN58TD')
        lc.LocatorCalculator.calculate_coordinates(win)
        first = win.loc_var_1.get()
        self.assertTrue(first)
        win.lat_var_1.set('48.14')                           # the user corrects the coordinates
        win.lon_var_1.set('11.58')
        lc.LocatorCalculator.calculate_coordinates(win)
        self.assertNotEqual(win.loc_var_1.get(), first, 'the old locator overwrote the new coordinates')
        self.assertEqual(win.lat_var_1.get(), '48.14')


if __name__ == '__main__':
    unittest.main()
