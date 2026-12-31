import cli  # noqa: F401  (import order: avoids circular imports)
""" GUI-285 (user, R81): the remote GUI showed the whole QSO text in one colour - the main window built the QSO
tags while the station's stations were not read yet (factory copy, no station): no TX-/RX- tag of a station call,
its text kept the window's base colour. Now: the tags again when the stations came (GUI-281's tasker asks the main
window's object) and when a call without tag shows while the station list changed since. """
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import guiMain_QsoFrame as Q
from tests.display_ok import display_ok

STATION = {'stat_parm_qso_col_text_tx': '#123456', 'stat_parm_qso_col_text_rx': '#654321',
           'stat_parm_qso_col_bg': '#0a0b0c'}


class FakeMirror:
    def __init__(self):
        self.stations = {}

    def get_stat_CFGs(self):
        return dict(self.stations)

    def get_stat_CFG_keys(self):
        return list(self.stations)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestQsoTags(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.mirror = FakeMirror()
        patcher = mock.patch.object(Q, 'mirror_of', lambda _owner: self.mirror)
        patcher.start()
        self.addCleanup(patcher.stop)
        frame = Q.QsoFrame.__new__(Q.QsoFrame)
        frame._gui_root = SimpleNamespace(text_size=10)
        frame._qso_txt = tk.Text(self.root)
        frame._all_tag_calls = []
        frame._ansi_fonts = {}
        frame._ansi_tags = set()
        self.frame = frame
        frame.set_tags()                        # built on the factory copy: no station yet

    def fg(self, tag):
        return self.frame._qso_txt.tag_cget(tag, 'foreground')

    def test_built_without_stations_the_call_gets_its_colours_when_they_came(self):
        self.assertNotIn('TX-MD5ABC', self.frame._qso_txt.tag_names())  # the old state: no tag, the base colour
        self.mirror.stations = {'MD5ABC': STATION}
        ch_var = SimpleNamespace(last_tag_name='')
        conn = SimpleNamespace(ch_index=1)
        self.assertEqual(self.frame._tag_call(conn, ch_var, 'MD5ABC', 'MD5ABC'), 'MD5ABC')
        self.assertEqual(self.fg('TX-MD5ABC'), '#123456')
        self.assertEqual(self.fg('RX-MD5ABC'), '#654321')
        self.assertEqual(self.frame._qso_txt.tag_cget('TX-MD5ABC', 'background'), '#0a0b0c')
        self.assertEqual(ch_var.last_tag_name, 'MD5ABC')       # a channel switch later keeps the call

    def test_set_tags_again_takes_the_new_colours(self):
        self.mirror.stations = {'MD5ABC': STATION}
        self.frame.set_tags()
        self.mirror.stations = {'MD5ABC': dict(STATION, stat_parm_qso_col_text_tx='#abcdef')}
        self.frame.set_tags()
        self.assertEqual(self.fg('TX-MD5ABC'), '#abcdef')

    def test_an_unknown_call_with_the_same_stations_reads_nothing_again(self):
        """ a local link uplink (CORE-53): no station call - the tags are not built for every frame """
        self.mirror.stations = {'MD5ABC': STATION}
        self.frame.set_tags()
        with mock.patch.object(self.frame, 'set_tags') as again:
            call = self.frame._tag_call(SimpleNamespace(ch_index=0), SimpleNamespace(last_tag_name=''),
                                        'MD5ZZZ', 'MD5ZZZ')
        again.assert_not_called()
        self.assertEqual(call, 'NOCALL')


class TestMainWindow(unittest.TestCase):
    def test_stations_or_ports_came_tags_again_and_the_mark_stays(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        for areas, called in ((('stat_cfgs',), 1), (('port_cfgs', 'aprs_ais'), 1), (('aprs_ais',), 0)):
            win = SimpleNamespace(set_text_tags=mock.Mock(), mon_ports_changed=mock.Mock())
            self.assertFalse(PoPT_GUI_Main.cfg_reloaded(win, areas))      # GUI-44: holds the mark
            self.assertEqual(win.set_text_tags.call_count, called, areas)
            # GCV-21 (2d7a89ea9): the port mirror came - the monitor's port boxes are drawn again, only then
            self.assertEqual(win.mon_ports_changed.call_count, int('port_cfgs' in areas), areas)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestTasker(unittest.TestCase):
    def test_the_tasker_tells_the_main_windows_object(self):
        from gui.guiMain import cfg_factory_tk as F
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        told = []
        mirror = mock.Mock()
        mirror.factory_reloaded.return_value = ['stat_cfgs']
        gui = SimpleNamespace(cfg_mirror=mirror, main_win=root, cfg_reloaded=lambda areas: told.append(areas))
        self.assertEqual(F.tasker(gui), ['stat_cfgs'])
        self.assertEqual(told, [('stat_cfgs',)])
        mirror.release_factory.assert_called_once_with('stat_cfgs', [F.token_of(root)])   # still holds


if __name__ == '__main__':
    unittest.main()
