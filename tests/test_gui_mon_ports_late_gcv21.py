import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION (GCV-21, Testwache, remote GUI): the port check boxes of the monitor filter were built once from the
port mirror of the build time. At a remote GUI that mirror came later (3 of 5 runs: none yet), and the boxes stayed
missing until a restart. Also: the stored 'monitor off' of a port was dropped while its port was not known, and
written back as [] by the next save.
Now: when the port mirror comes or changes, every port has its variable (a stored 'off' kept) and the boxes are
drawn again, their on/off kept; without the port mirror a stored 'off' is written back as it was.
Counter-checks: with the port mirror read, a deleted port loses its 'off' as before; a user switch before the
mirror came is saved. Calls: none, ports only."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain import guiMain as gm
from gui.guiMain.frames import side_monitor as sm


def _mirror(ports, unread=()):
    return NS(get_port_CFGs=lambda: {p: {} for p in ports}, unread=lambda areas: [a for a in areas if a in unread])


class _Main:
    """ the main window parts of the change, on the real methods """
    mon_port_on_var = gm.PoPT_GUI_Main.mon_port_on_var
    mon_ports_changed = gm.PoPT_GUI_Main.mon_ports_changed
    _mon_ports_off_now = gm.PoPT_GUI_Main._mon_ports_off_now
    cfg_reloaded = gm.PoPT_GUI_Main.cfg_reloaded

    def __init__(self, root, stored_off=()):
        self.main_win = root
        self.mon_port_on_vars = {}
        self._mon_ports_off = set(stored_off)
        self.redraws = 0
        self.tabbed_sideFrame = self.tabbed_sideFrame2 = None

    def request_mon_redraw(self):
        self.redraws += 1

    def set_text_tags(self):
        pass


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestStoredOff(_Tk):
    def test_save_before_the_ports_came_keeps_the_stored_off(self):
        main = _Main(self.root, stored_off={2, 5})
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([], unread={'port_cfgs'})):
            self.assertEqual(main._mon_ports_off_now(), [2, 5])        # before: [] - lost

    def test_a_switch_before_the_ports_came_is_saved_with_them(self):
        main = _Main(self.root, stored_off={2})
        main.mon_port_on_var(1).set(False)                             # its first frame came, the user switched it
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([], unread={'port_cfgs'})):
            self.assertEqual(main._mon_ports_off_now(), [1, 2])

    def test_a_port_coming_late_starts_off_when_stored_so(self):
        main = _Main(self.root, stored_off={2})
        self.assertFalse(main.mon_port_on_var(2).get())                # before: on - the stored 'off' lost
        self.assertTrue(main.mon_port_on_var(1).get())

    def test_with_the_ports_read_a_deleted_port_loses_its_off(self):
        main = _Main(self.root, stored_off={2, 5})
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([0, 2])):
            main.mon_ports_changed()
            main.mon_port_on_vars[0].set(False)
            self.assertEqual(main._mon_ports_off_now(), [0, 2])        # 5 is no port any more
            main.mon_port_on_vars[2].set(True)
            self.assertEqual(main._mon_ports_off_now(), [0])           # the user's switch wins


class TestBoxesDrawnAgain(_Tk):
    def _side(self, main):
        side = NS(_getTabStr=lambda k: k, _root_class=main)
        filt = ttk.LabelFrame(self.root, text='filter')
        filt.pack()
        side._mon_port_box = filt
        sm.draw_mon_ports(side, sorted(main.mon_port_on_vars))         # built before the ports came: none
        main.tabbed_sideFrame = side
        return side

    @staticmethod
    def _labels(side):
        return [box.cget('text') for box in side._mon_port_checks if box.winfo_exists()]

    def test_boxes_come_with_the_port_mirror_and_keep_their_state(self):
        main = _Main(self.root, stored_off={1})
        side = self._side(main)
        self.assertEqual(self._labels(side), [])
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([0, 1, 3])):
            self.assertFalse(main.cfg_reloaded(['port_cfgs']))          # GUI-281: the port mirror came
            self.assertEqual(self._labels(side), ['Port 0', 'Port 1', 'Port 3'])
            self.assertFalse(main.mon_port_on_vars[1].get())             # stored off
            main.mon_port_on_vars[3].set(False)                          # the user switches
            main.mon_ports_changed()                                     # the ports change again
        self.assertEqual(self._labels(side), ['Port 0', 'Port 1', 'Port 3'])
        self.assertEqual(len(side._mon_port_checks), 3)                  # the old boxes are gone, not doubled
        self.assertEqual({p: v.get() for p, v in main.mon_port_on_vars.items()}, {0: True, 1: False, 3: False})

    def test_other_areas_do_not_redraw(self):
        main = _Main(self.root)
        side = self._side(main)
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([0])):
            main.cfg_reloaded(['stat_cfgs'])
        self.assertEqual(self._labels(side), [])

    def test_settings_saved_redraws_too(self):
        """ a port set up locally in the settings: update_mon_port_id (called after the save) redraws """
        from gui.guiMain.frames.guiMain_TabbedSideFrame import TabbedSideFrame
        main = _Main(self.root)
        side = self._side(main)
        side._port_ids = lambda: ['0', '1']
        side._mon_call_ent = mock.MagicMock()
        with mock.patch.object(gm, 'mirror_of', return_value=_mirror([0, 1])):
            TabbedSideFrame.update_mon_port_id(side)
        self.assertEqual(self._labels(side), ['Port 0', 'Port 1'])


if __name__ == '__main__':
    unittest.main()
