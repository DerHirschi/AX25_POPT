import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-28 (KOORDINATION>GUI-329, TESTWACHE-204): a settings page open while the core changes the config of its areas.
Unchanged page -> it shows the new value; page with input -> the note 'changed in the core - reload?', nothing
overwritten, the button reloads. Locally on the real window (DX mode page, POPT_CFG's own versions) and remotely
(a mirror whose versions the core's cfg_changed moves). The own save is no change in the core.
Counter-check: the window before GCV-28 keeps the old value and shows no note (assertions, not an import).
"""
import time
import tkinter as tk
import unittest
from unittest import mock

from gui.settings import core_changed
from fit_themes import each_theme  # noqa: E402

NOTE = 'gcv28_core_changed'
PAGE = 'dx_mode_settings'


class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class _Versions:
    """ a mirror's version() """
    def __init__(self, **v):
        self.v = dict(v)

    def version(self, area):
        return self.v.get(area)


class TestWatch(unittest.TestCase):
    def test_a_change_in_the_core_is_seen(self):
        mirror, watch = _Versions(dx_mode_cfg=3), core_changed.Watch()
        watch.take(PAGE, mirror)
        self.assertEqual({}, watch.look(mirror))
        mirror.v['dx_mode_cfg'] = 4
        self.assertEqual({PAGE: ['dx_mode_cfg']}, watch.look(mirror))

    def test_the_own_save_is_no_change(self):
        clock = _Clock()
        mirror, watch = _Versions(dx_mode_cfg=3), core_changed.Watch(clock)
        mirror.remote = True
        watch.take(PAGE, mirror)
        watch.saved({'dx_mode_cfg'}, mirror)
        mirror.v['dx_mode_cfg'] = 4                 # a remote copy hears its own write a little later
        self.assertEqual({}, watch.look(mirror))
        mirror.v['dx_mode_cfg'] = 5                 # the next step at once: a change of another
        self.assertEqual({PAGE: ['dx_mode_cfg']}, watch.look(mirror))

    def test_the_own_grace_ends(self):
        clock = _Clock()
        mirror, watch = _Versions(dx_mode_cfg=3), core_changed.Watch(clock)
        mirror.remote = True
        watch.take(PAGE, mirror)
        watch.saved({'dx_mode_cfg'}, mirror)
        clock.t += core_changed.OWN_GRACE_S + 1
        mirror.v['dx_mode_cfg'] = 4
        self.assertEqual({PAGE: ['dx_mode_cfg']}, watch.look(mirror))

    def test_locally_the_save_counted_already(self):
        mirror, watch = _Versions(dx_mode_cfg=3), core_changed.Watch(_Clock())
        watch.take(PAGE, mirror)
        mirror.v['dx_mode_cfg'] = 4                 # the own write, counted before on_done
        watch.saved({'dx_mode_cfg'}, mirror)
        mirror.v['dx_mode_cfg'] = 5                 # the core right after it
        self.assertEqual({PAGE: ['dx_mode_cfg']}, watch.look(mirror))

    def test_a_gui_page_and_an_unknown_version_are_not_watched(self):
        mirror, watch = _Versions(), core_changed.Watch()
        watch.take('F-Text', mirror)
        watch.take(PAGE, mirror)                    # no version known yet
        self.assertNotIn('F-Text', watch.taken)
        mirror.v['dx_mode_cfg'] = 1
        self.assertEqual({}, watch.look(mirror))

    def test_a_page_that_cannot_tell_keeps_its_input(self):
        self.assertIs(core_changed.UNKNOWN, core_changed.page_input(object()))
        self.assertIs(core_changed.UNKNOWN, core_changed.page_input(mock.Mock(has_changes=mock.Mock(
            side_effect=RuntimeError('broken')))))
        self.assertIs(False, core_changed.page_input(mock.Mock(has_changes=lambda: False)))


try:
    from test_gui_settings_nav import _Window
except ImportError:                 # pragma: no cover
    _Window = unittest.TestCase


def _find(widget, name):
    if widget.winfo_name() == name:
        return widget
    for child in widget.winfo_children():
        found = _find(child, name)
        if found is not None:
            return found
    return None


class _Open(_Window):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        self.cfg = POPT_CFG
        self.cfg.set_dx_mode_cfg(dict(self.cfg.get_dx_mode_cfg(), tail_min=44))

    def open(self, lang=0, size=(1280, 720)):
        win = self.window(lang, size)
        win.show_tab(PAGE)
        win.update()
        return win

    @staticmethod
    def page(win):
        return win.page(PAGE)

    @staticmethod
    def shown(win):
        return int(SettingsHelp.tail(win.page(PAGE)))

    @staticmethod
    def wait(win, seconds=core_changed.ROUND_MS / 1000 * 2.5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            win.update()
            time.sleep(0.02)

    def core_sets(self, value):
        before = self.cfg.versions.get('dx_mode_cfg')
        self.cfg.set_dx_mode_cfg(dict(self.cfg.get_dx_mode_cfg(), tail_min=value))     # the core (DxMode.set_cfg)
        self.assertNotEqual(before, self.cfg.versions.get('dx_mode_cfg'))               # a writer counts its area

    @staticmethod
    def note(win):
        note = _find(win, NOTE)
        return note.cget('text') if note is not None and note.winfo_manager() else ''


class SettingsHelp:
    @staticmethod
    def tail(page):
        return page._vars['tail_min'].get()


class TestLocal(_Open):
    def test_unchanged_page_shows_the_new_value(self):
        win = self.open()
        self.assertEqual(44, self.shown(win))
        self.core_sets(51)
        self.wait(win)
        self.assertEqual(51, self.shown(win))       # GCV-28: was 44 for 30 s (counter-check)
        self.assertEqual('', self.note(win))
        self.assertEqual(PAGE, win._tabControl.select())

    def test_page_with_input_says_so_and_overwrites_nothing(self):
        win = self.open()
        self.page(win)._vars['tail_min'].set('60')
        self.core_sets(51)
        self.wait(win)
        self.assertEqual(60, self.shown(win))       # the input stays
        self.assertIn('dx_mode_cfg', self.note(win))
        self.assertEqual(51, self.cfg.get_dx_mode_cfg()['tail_min'])
        win._core_reload.invoke()                   # the note's button: the page on the core's value
        win.update()
        self.assertEqual(51, self.shown(win))
        self.assertEqual('', self.note(win))

    def test_the_own_save_is_no_change_in_the_core(self):
        win = self.open()
        self.page(win)._vars['tail_min'].set('60')
        from gui.settings.guiDxModeSettings import DxModeSettings
        with mock.patch.object(DxModeSettings, '_dx', return_value=None):      # no core: straight into POPT_CFG
            self.assertEqual('', win._save_cfg())        # the save of OK / Save (no input errors)
        self.wait(win)
        self.assertEqual(60, self.cfg.get_dx_mode_cfg()['tail_min'])
        self.assertEqual('', self.note(win))
        self.page(win)._vars['tail_min'].set('70')     # input after the save
        self.core_sets(52)
        self.wait(win)
        self.assertIn('dx_mode_cfg', self.note(win))
        self.assertEqual(70, self.shown(win))


class _RemoteMirror:
    """ the remote GUI's mirror as the window sees it: the core's versions, moved by cfg_changed """
    def __init__(self, real):
        self._real = real
        self.v = {}

    def version(self, area):
        return self.v.get(area, 1)

    def __getattr__(self, name):
        return getattr(self._real, name)


class TestRemote(_Open):
    def setUp(self):
        super().setUp()
        from gui.settings import guiSettingsMain as gsm
        from gui.settings.cfg_write import mirror_of
        self.mirror = None
        real = mirror_of

        def remote(win):
            if self.mirror is None:
                self.mirror = _RemoteMirror(real(win))
            return self.mirror
        patcher = mock.patch.object(gsm, 'mirror_of', side_effect=remote)
        patcher.start()
        self.addCleanup(patcher.stop)

    def core_changed_event(self, value):
        """ the core's cfg_changed: the copy holds the new value and the core's new version """
        self.cfg._config['dx_mode_cfg'] = dict(self.cfg._config['dx_mode_cfg'], tail_min=value)
        self.mirror.v['dx_mode_cfg'] = self.mirror.version('dx_mode_cfg') + 1

    def test_unchanged_page_shows_the_new_value(self):
        win = self.open()
        self.core_changed_event(51)
        self.wait(win)
        self.assertEqual(51, self.shown(win))
        self.assertEqual('', self.note(win))

    def test_page_with_input_says_so(self):
        win = self.open()
        self.page(win)._vars['tail_min'].set('60')
        self.core_changed_event(51)
        self.wait(win)
        self.assertEqual(60, self.shown(win))
        self.assertIn('dx_mode_cfg', self.note(win))


@each_theme
class TestNoteFit(_Open):
    """ the note beside the buttons: 11 languages x 6 themes, +10 % fonts, 1280x720 and 1024x640 """
    AREAS = ['guestbook', 'log_cfg', 'shutdown_cfg', 'unit_cfg']        # the page with the most areas

    def test_note_fit_every_language(self):
        from test_bbs_settings_bs3 import wider_fonts
        from gui.gui_classes import guiCL_fit
        worst = None
        with wider_fonts(self.root):
            for lang in range(11):
                win = self.open(lang)
                for size in ((1280, 720), (1024, 640)):
                    win.geometry(f'{size[0]}x{size[1]}+0+0')
                    win._core_watch.stale[PAGE] = list(self.AREAS)
                    win._show_core_note()
                    for _ in range(3):
                        win.update()
                    note = _find(win, NOTE)
                    bar = note.master
                    shown = [w for w in bar.winfo_children() if w.winfo_manager()]
                    left = [w.winfo_x() + w.winfo_width() for w in shown if w.winfo_x() < note.winfo_x()]
                    rest = min([bar.winfo_width() - max(w.winfo_x() + w.winfo_width() for w in shown),
                                note.winfo_x() - max(left)]                 # no overlap with OK / Save
                               + [w.winfo_width() - w.winfo_reqwidth() for w in shown]
                               + [w.winfo_height() - w.winfo_reqheight() for w in shown])
                    self.assertGreaterEqual(rest, -guiCL_fit.TOLERANCE, (lang, size))
                    worst = rest if worst is None else min(worst, rest)
                win.destroy()
        print(f'FIT-REST GCV-28 core changed note: tightest rest {worst} px')


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for cls in (TestWatch, TestLocal, TestRemote, TestNoteFit):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    return suite


if __name__ == '__main__':
    unittest.main()
