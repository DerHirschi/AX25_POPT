import cli  # noqa: F401  (import order: avoids circular imports)
""" F6 (KOORDINATION>GUI-246, live log 2.127.93: 'GUI-Tasker: overload' ~6500 times a day, median 0.25 s): the
overload line of the GUI tasker names its slowest part like the core tasker ('slowest=<part> <s> s'). Each part the
loop guards is timed; a part's own time leaves out its guarded sub parts, the name is the path ('1_sec/qso_win').
No Tk (over the stand-in of test_gui_tasker_overload_log). """
import time
import unittest

from test_gui_tasker_overload_log import SLOW, make_tasker, overload_lines


class TestSlowestPart(unittest.TestCase):
    def test_window_part_named_in_the_line(self):
        lines = overload_lines(make_tasker(window_s=SLOW))
        gui = [m for lvl, m in lines if m.startswith('GUI-Tasker: overload')]
        self.assertEqual(len(gui), 1, lines)
        self.assertIn(', slowest=toplevel_prio ', gui[0])
        took = float(gui[0].split('slowest=toplevel_prio ')[1].split(' s')[0])
        self.assertGreaterEqual(took, round(SLOW, 2) - 0.01)

    def test_core_part_named_in_the_debug_line(self):
        lines = overload_lines(make_tasker(core_s=SLOW))
        gui = [m for _l, m in lines if m.startswith('GUI-Tasker: overload')]
        self.assertIn('slowest=popt_core_task ', gui[0])

    def test_own_time_without_sub_parts(self):
        tasker = make_tasker()
        tasker._slowest = (0.0, '')

        def inner():
            time.sleep(0.06)

        def outer():
            time.sleep(0.01)
            tasker._guarded('inner', inner)
        tasker._guarded('outer', outer)
        own, name = tasker._slowest
        self.assertEqual(name, 'outer/inner')
        self.assertGreaterEqual(own, 0.05)
        self.assertEqual((tasker._part_names, tasker._part_child), ([], []))     # nothing left over

    def test_parent_with_the_most_own_time(self):
        tasker = make_tasker()
        tasker._slowest = (0.0, '')

        def outer():
            tasker._guarded('inner', time.sleep, 0.01)
            time.sleep(0.06)
        tasker._guarded('outer', outer)
        self.assertEqual(tasker._slowest[1], 'outer')

    def test_failing_part_still_timed_and_unwound(self):
        tasker = make_tasker()
        tasker._slowest = (0.0, '')

        def bad():
            time.sleep(0.02)
            raise ValueError('x')
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(tasker._guarded('bad', bad))
        self.assertEqual(tasker._slowest[1], 'bad')
        self.assertEqual((tasker._part_names, tasker._part_child), ([], []))

    def test_without_init_like_the_stand_ins(self):
        """ tests build the tasker with __new__ (no __init__): _guarded still works """
        from gui.guiMain.guiMain_Tasker import GuiTasker
        tasker = GuiTasker.__new__(GuiTasker)
        self.assertEqual(tasker._guarded('x', lambda: 5), 5)
        self.assertEqual(tasker._slowest[1], 'x')


if __name__ == '__main__':
    unittest.main()
