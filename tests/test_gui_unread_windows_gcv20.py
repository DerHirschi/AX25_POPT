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
from fit_themes import each_theme  # noqa: E402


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

    def test_the_comparison_knows_the_note_by_name(self):
        """ P176 (test_gui_compare_values_p176.NOTE_NAME) and the settings page's cover use the same name """
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        name = repr(unread_note.NOTE_NAME)
        self.assertIn(f'NOTE_NAME = {name}', (root / 'tests' / 'test_gui_compare_values_p176.py').read_text('utf-8'))
        self.assertIn(f'name={name}', (root / 'gui' / 'settings' / 'guiSettingsMain.py').read_text('utf-8'))
        self.assertIn(f'NOTE_NAME = {name}', (root / 'tests' / 'gui_compare' / 'drive.py').read_text('utf-8'))
        self.assertIn(f'name={name}', (root / 'gui' / 'converse_win' / 'window.py').read_text('utf-8'))

    def test_locally_nothing(self):
        mirror = _mirror(None)
        with mirror.reads() as seen:
            mirror._src('beacon_tasks')
        self.assertEqual(seen, set())


class _Loads(_Remote):
    """ a copy that gets every area it is asked for (the core answers) """
    def ensure(self, area):
        super().ensure(area)
        self.held.add(area)


class TestEveryPageSettles(unittest.TestCase):
    """ GCV-23 (KOORDINATION>GUI-327): a page that reads by a query of its own (RX-Echo, MCast ...) is not unread for
    good - every remote readable page of the settings window reports nothing unread once it is built """
    def take(self, name, remote):
        from gui.settings import guiSettingsMain as sm
        fake = NS(after=mock.Mock(), _unread_round_on=False)
        with mock.patch.object(sm, 'mirror_of', return_value=_mirror(remote)), \
                mock.patch.object(sm.SettingsMain, '_cover') as cover, \
                mock.patch.object(sm.SettingsMain, '_show_unread'):
            sm.SettingsMain._take_unread(fake, name)
        return fake._built_unread, cover

    def test_every_remote_page_nothing_unread_after_loading(self):
        from gui.settings.remote_pages import REMOTE_PAGES
        pages = [name for name, page in REMOTE_PAGES.items() if page.kind != 'gui' and page.areas]
        self.assertIn('RX-Echo', pages)
        self.assertIn('MCast', pages)
        for name in pages:
            with self.subTest(page=name):
                unread, cover = self.take(name, _Loads())
                self.assertEqual({}, unread)
                cover.assert_not_called()

    def test_refused_stays_covered_and_is_not_asked_again(self):
        remote = _Remote()
        remote.failed = {'mcast_cfg': "QueryRefused: cfg.get: needs role 'admin'"}
        unread, cover = self.take('MCast', remote)
        self.assertIn('mcast_cfg', unread['MCast'])
        self.assertNotIn('mcast_cfg', remote.ensured)
        self.assertEqual('cfg_page_admin_only', cover.call_args[0][2])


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

    def test_a_dialog_of_a_marked_window_gets_the_note(self):
        """ a dialog over a button (neighbour check, box keys) shows the window's values: the note comes along """
        self.mirror(_Remote())
        top = self.window()
        self.assertTrue(unread_note.mark(top, {'routing'}, None, whole=False))
        dialog = tk.Toplevel(top.winfo_children()[0])
        check = ttk.Checkbutton(dialog)
        check.pack()
        other = tk.Toplevel(self.root)           # a window of its own: no note
        self.root.update()
        self.assertIn('routing', dialog.children[unread_note.NOTE_NAME].cget('text'))
        self.assertTrue(check.instate(['disabled']))
        self.assertNotIn(unread_note.NOTE_NAME, other.children)

    def test_the_note_says_when_the_values_came(self):
        """ not read yet: once the copy holds the areas the note says so (reopen to change), the lock stays """
        remote = _Remote()
        self.mirror(remote)
        top = self.window()
        with mock.patch.object(unread_note, 'RECHECK_MS', 10):
            self.assertTrue(unread_note.mark(top, {'routing'}, None, whole=False))
            remote.held.add('routing')
            for _ in range(30):
                self.root.update()
                top.after(20)
        from fnc.str_fnc import get_strTab
        want = get_strTab('cfg_win_values_came', 1).format(areas='routing')
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=1):
            unread_note._recheck(top, ('routing',), None, 0)
        self.assertEqual(top.children[unread_note.NOTE_NAME].cget('text'), want)
        self.assertTrue(self.check.instate(['disabled']))

    def test_another_window_locks_only_its_settings(self):
        """ MH, routing, signatures: switches and numbers locked, search fields and texts stay """
        self.mirror(_Remote())
        top = self.window()
        spin = ttk.Spinbox(top.winfo_children()[0], from_=0, to=9)
        spin.pack()
        self.assertTrue(unread_note.mark(top, {'beacon_tasks'}, None, whole=False))
        self.assertIn('beacon_tasks', top.children[unread_note.NOTE_NAME].cget('text'))
        self.assertTrue(self.check.instate(['disabled']) and spin.instate(['disabled']))
        self.assertFalse(self.entry.instate(['disabled']))
        self.assertEqual(str(self.text.cget('state')), 'normal')

    def test_eleven_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('cfg_win_unread_note', 'cfg_win_part_refused', 'cfg_win_part_unread', 'cfg_win_values_came'):
            for lang in range(11):
                self.assertIn('x1', get_strTab(key, lang).format(areas='x1'), (key, lang))


@each_theme
class TestNoteFit(_Tk):
    """ the note line in 11 languages x 6 themes, +10 % fonts, a narrow and a wide window: all of it shown """
    AREAS = 'aprs_ais, aprs_digi, aprs_igate, aprs_srv, port_cfgs, stat_cfgs'

    def test_note_fit_every_language(self):
        from test_bbs_settings_bs3 import wider_fonts
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        worst = None
        with wider_fonts(self.root):
            for key in ('cfg_win_unread_note', 'cfg_page_admin_only', 'cfg_win_part_refused', 'cfg_win_part_unread',
                            'cfg_win_values_came'):
                for lang in range(11):
                    for width, height in ((420, 320), (900, 320), (1280, 720), (1536, 810)):
                        top = self.window()
                        top.geometry(f'{width}x{height}')
                        top.update()
                        text = get_strTab(key, lang).format(areas=self.AREAS)
                        note = unread_note._note(top, text)
                        top.update()
                        rest = min(top.winfo_width() - (note.winfo_x() + note.winfo_width()),
                                   note.winfo_height() - note.winfo_reqheight())
                        self.assertGreaterEqual(rest, -guiCL_fit.TOLERANCE, (key, lang, width, height))
                        worst = rest if worst is None else min(worst, rest)
                        top.destroy()
        print(f'FIT-REST GCV-20 note line: tightest rest {worst} px')


try:
    from test_gui_settings_nav import _Window
except ImportError:             # pragma: no cover
    _Window = unittest.TestCase


@each_theme
class TestCoverFit(_Window):
    """ the cover of a settings page built without the core's values: 11 languages x 6 themes, +10 % fonts,
    1280x720 and 1536x810 - the reason shown whole on the page """
    AREAS = ['guestbook', 'log_cfg', 'shutdown_cfg', 'unit_cfg']          # the page with the most areas

    def test_cover_fit_every_language(self):
        from test_bbs_settings_bs3 import wider_fonts
        from gui.gui_classes import guiCL_fit
        from gui.settings import guiSettingsMain as sm
        worst = None
        with wider_fonts(self.root):
            for lang in range(11):
                win = self.window(lang)
                win.show_tab('general_settings')
                page = win.page('general_settings')
                for key in ('cfg_page_unread_note', 'cfg_page_admin_only'):
                    sm.SettingsMain._cover(win, 'general_settings', key, self.AREAS)
                    for width, height in ((1280, 720), (1536, 810)):
                        win.geometry(f'{width}x{height}+0+0')
                        for _ in range(3):
                            win.update()
                        note = [w for c in page.place_slaves() for w in c.place_slaves()
                                if w.winfo_name() == unread_note.NOTE_NAME][-1]
                        rest = min(note.winfo_x(), page.winfo_width() - note.winfo_x() - note.winfo_width(),
                                   page.winfo_height() - note.winfo_y() - note.winfo_height(),
                                   note.winfo_width() - note.winfo_reqwidth())
                        self.assertGreaterEqual(rest, -guiCL_fit.TOLERANCE, (key, lang, width))
                        worst = rest if worst is None else min(worst, rest)
                win.destroy()
        print(f'FIT-REST GCV-20 settings page cover: tightest rest {worst} px')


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
    for cls in (TestReads, TestEveryPageSettles, TestMark, TestManager, TestNoteFit, TestCoverFit):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    if TabsTest is not None:
        suite.addTest(TestRxEchoReadsTheMirror('test_the_stored_rules_are_read_over_the_mirror'))
    return suite


if __name__ == '__main__':
    unittest.main()
