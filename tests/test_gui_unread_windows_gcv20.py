import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-325 (Testwache 31.12.):
- GCV-20: as operator / viewer (cfg.get 'needs role admin') and while an area was not loaded yet (x10), windows of the
  remote GUI showed the factory values as if they were the station's, without a word. One place for every window:
  the toplevel manager notes the core's areas the GUI thread reads while it builds a window (CfgMirror.reads), and a
  window that read one the copy does not hold gets a note (which areas, why) and its input fields read only.
- GCV-23: Settings > RX-Echo read only settings.rx_echo, never the mirror - the remote copy never held rx_echo_cfg,
  so the page always counted as 'shows defaults' and was never saved remotely. It reads the stored rules too now.
Counter-checks: locally (no remote copy) nothing is noted; a window that read only held areas has no note; the
settings window (covers its pages itself) is left alone. Tk parts need a display (xvfb-run -a). No calls."""
import threading
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from cfg import cfg_mirror
from gui.guiMain import unread_note


class _Remote:
    def __init__(self, held=()):
        self.held, self.ensured = set(held), []

    def ensure(self, area):
        self.ensured.append(area)

    def holds(self, area):
        return area in self.held


def _mirror(remote):
    mirror = cfg_mirror.CfgMirror.__new__(cfg_mirror.CfgMirror)
    mirror._remote, mirror._cfg = remote, object()
    return mirror


class TestReads(unittest.TestCase):
    def test_reads_names_the_areas_of_the_block(self):
        mirror = _mirror(_Remote())
        mirror._src('digi_cfg')                         # before the block: not counted
        with mirror.reads() as seen:
            mirror._src('beacon_tasks')
            mirror._src(sorted(cfg_mirror.GUI_AREAS)[0])    # the GUI's own area: never the core's
        mirror._src('mqtt_cfg')
        self.assertEqual(seen, {'beacon_tasks'})

    def test_other_threads_are_not_counted(self):
        mirror = _mirror(_Remote())
        with mirror.reads() as seen:
            worker = threading.Thread(target=mirror._src, args=('beacon_tasks',))
            worker.start()
            worker.join()
        self.assertEqual(seen, set())

    def test_the_note_finds_the_main_windows_mirror(self):
        """ the real lookup, unpatched (an import error there opened no window at all) """
        mirror = _mirror(_Remote())
        self.assertIs(unread_note._mirror(NS(cfg_mirror=mirror)), mirror)
        with unread_note.watch(NS(cfg_mirror=mirror)) as seen:
            mirror._src('beacon_tasks')
        self.assertEqual(seen, {'beacon_tasks'})

    def test_locally_nothing(self):
        mirror = _mirror(None)
        with mirror.reads() as seen:
            mirror._src('beacon_tasks')
        self.assertEqual(seen, set())


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def window(self, manager='pack'):
        top = tk.Toplevel(self.root)
        frame = ttk.Frame(top)
        getattr(frame, manager)()
        self.entry, self.check = ttk.Entry(frame), ttk.Checkbutton(frame)
        self.text, self.button = tk.Text(frame, height=2), ttk.Button(frame, text='Close')
        for widget in (self.entry, self.check, self.text, self.button):
            widget.pack()
        top.update_idletasks()
        return top

    def mirror(self, remote):
        mirror = _mirror(remote)
        patcher = mock.patch.object(unread_note, '_mirror', return_value=mirror)
        patcher.start()
        self.addCleanup(patcher.stop)
        return mirror


class TestMark(_Tk):
    def test_a_window_without_the_core_values_says_so_and_is_read_only(self):
        self.mirror(_Remote(held={'digi_cfg'}))
        top = self.window()
        self.assertTrue(unread_note.mark(top, {'digi_cfg', 'beacon_tasks'}, None))
        note = top.children[unread_note.NOTE_NAME]
        self.assertIn('beacon_tasks', note.cget('text'))
        self.assertNotIn('digi_cfg', note.cget('text'))
        self.assertEqual(top.pack_slaves()[0], note)                    # above the content
        self.assertTrue(self.entry.instate(['disabled']) and self.check.instate(['disabled']))
        self.assertEqual(str(self.text.cget('state')), 'disabled')
        self.assertFalse(self.button.instate(['disabled']))            # closing stays

    def test_refused_for_the_role(self):
        from fnc.str_fnc import get_strTab
        remote = _Remote()
        remote.failed = {'beacon_tasks': "QueryRefused: cfg.get: needs role 'admin'"}
        self.mirror(remote)
        top = self.window()
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=1):
            unread_note.mark(top, {'beacon_tasks'}, None)
        self.assertEqual(top.children[unread_note.NOTE_NAME].cget('text'),
                         get_strTab('cfg_page_admin_only', 1).format(areas='beacon_tasks'))

    def test_grid_window_gets_the_note_below(self):
        self.mirror(_Remote())
        top = self.window('grid')
        unread_note.mark(top, {'beacon_tasks'}, None)
        self.assertEqual(top.children[unread_note.NOTE_NAME].winfo_manager(), 'grid')

    def test_held_areas_and_locally_no_note(self):
        """ counter-checks """
        self.mirror(_Remote(held={'beacon_tasks'}))
        top = self.window()
        self.assertFalse(unread_note.mark(top, {'beacon_tasks'}, None))
        self.mirror(None)
        self.assertFalse(unread_note.mark(top, {'beacon_tasks'}, None))
        self.assertNotIn(unread_note.NOTE_NAME, top.children)
        self.assertFalse(self.entry.instate(['disabled']))

    def test_the_settings_window_is_left_alone(self):
        self.mirror(_Remote())
        top = self.window()
        top._built_unread = {}
        self.assertFalse(unread_note.mark(top, {'beacon_tasks'}, None))

    def test_eleven_languages(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            self.assertIn('x1', get_strTab('cfg_win_unread_note', lang).format(areas='x1'))


class TestManager(_Tk):
    def test_build_window_marks_the_new_window(self):
        from gui.guiMain import guiMain_ToplevelManager as tm
        manager = NS(_gui_root=None, the_win=None)
        remote = _Remote()
        mirror = self.mirror(remote)

        def build():
            manager.the_win = self.window()
            mirror._src('beacon_tasks')                 # what the window reads while it is built
        self.assertTrue(tm._build_window(manager, 'the_win', build))
        self.assertIn(unread_note.NOTE_NAME, manager.the_win.children)


try:
    from test_cfg_ftext_rxecho_settings import TabsTest
except ImportError:             # pragma: no cover
    TabsTest = None


if TabsTest is not None:
    class TestRxEchoReadsTheMirror(TabsTest):
        """ GCV-23 """
        def test_the_stored_rules_are_read_over_the_mirror(self):
            from gui.settings import cfg_write
            real = cfg_write.mirror_of
            names = []

            class Spy:
                def __init__(self, inner):
                    self._inner = inner

                def __getattr__(self, name):
                    names.append(name)
                    return getattr(self._inner, name)
            with mock.patch.object(cfg_write, 'mirror_of', lambda win: Spy(real(win))):
                self._echo_tab([0, 1])
            self.assertIn('get_rx_echo_links', names)          # before: only on a save


def load_tests(loader, _tests, _pattern):
    """ the own tests only - TestRxEchoReadsTheMirror would run every test of TabsTest again """
    suite = unittest.TestSuite()
    for cls in (TestReads, TestMark, TestManager):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    if TabsTest is not None:
        suite.addTest(TestRxEchoReadsTheMirror('test_the_stored_rules_are_read_over_the_mirror'))
    return suite


if __name__ == '__main__':
    unittest.main()
