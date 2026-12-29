import cli  # noqa: F401  (import order: avoids circular imports)
""" KOORDINATION>GUI-281 (R80, from GUI-279 / SECURITY>GUI-42/43): the factory mark of the remote GUI's config copy
goes with the windows, not with the session.

- the copy: a tainted area whose station value came is named once (factory_reloaded); the GUI names the windows
  open then that did not draw again (release_factory); the area stays refused until the last of them closed
  (window_closed); none: the mark ends at once. Then a window opened after the load saves as any other - also a
  value set back to its factory value on purpose (the false alarm of R79, SECURITY>GUI-43 SOLL).
- the GUI's round (gui/guiMain/cfg_factory_tk.tasker, real Toplevels): a window with cfg_reloaded(area) -> True
  drew again and holds nothing, the others hold the mark until <Destroy>.
- the settings window draws its pages again (no unsaved input) or keeps the input and holds the mark.
Counter-check: on the R79 copy the area stayed refused for the session. """
import os
import tkinter as tk
import unittest
from unittest import mock

from cfg import cfg_mirror as M
from test_cfg_remote_copy_load_gui279 import BusyClient, _Base, wait
from tests.display_ok import display_ok

STATION = {'ais_run': True, 'ais_host': ['***', 10093], 'ais_lat': 52.5, 'ais_lon': 13.4}


class _Copy(_Base):
    def loaded_after_factory(self):
        """ a window read the factory copy, then the station value came -> (mirror, client, sent, factory) """
        client = BusyClient(busy=True, values={'aprs_ais': dict(STATION)})
        mirror, _local = self.mirror(client)
        factory = mirror.get_CFG_aprs_ais()
        client.busy = False
        self.assertTrue(wait(lambda: 'aprs_ais' in mirror._remote.loaded))
        sent = []
        client.call = lambda name, **args: sent.append((name, args)) or 1
        return mirror, client, sent, factory

    def reset_lat(self, mirror, factory):
        """ a window opened after the load sets ais_lat back to its factory value on purpose """
        value = mirror.get_CFG_aprs_ais()
        value['ais_lat'] = factory['ais_lat']
        mirror.set('aprs_ais', value)


class TestCopy(_Copy):
    def test_named_once(self):
        mirror, _c, _s, _f = self.loaded_after_factory()
        self.assertEqual(mirror.factory_reloaded(), ['aprs_ais'])
        self.assertEqual(mirror.factory_reloaded(), [])

    def test_no_holder_the_mark_ends(self):
        mirror, _c, sent, factory = self.loaded_after_factory()
        mirror.release_factory('aprs_ais', [])
        self.reset_lat(mirror, factory)                             # R79: refused for the session
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])
        self.assertEqual(sent[0][1]['changes'], {'ais_lat': factory['ais_lat']})

    def test_a_holder_keeps_it_until_it_closed(self):
        mirror, _c, sent, factory = self.loaded_after_factory()
        old = dict(factory, ais_run=True)                           # the old window, built on the factory copy
        mirror.release_factory('aprs_ais', [11, 12])
        with self.assertRaises(M.MirrorWriteError):
            mirror.set('aprs_ais', old)
        mirror.window_closed(11)
        with self.assertRaises(M.MirrorWriteError):
            self.reset_lat(mirror, factory)
        self.assertEqual(sent, [])
        mirror.window_closed(12)                                    # the last one closed
        self.reset_lat(mirror, factory)
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])

    def test_not_named_yet_stays_refused(self):
        """ until the GUI named the windows (or without a GUI): fail-closed as R79 """
        mirror, _c, sent, factory = self.loaded_after_factory()
        with self.assertRaises(M.MirrorWriteError):
            self.reset_lat(mirror, factory)
        self.assertEqual(sent, [])

    def test_shown_with_factory_values_again_keeps_the_mark(self):
        mirror, _client, _sent, _factory = self.loaded_after_factory()
        mirror._remote.stand_in.add('aprs_ais')                     # shown with factory values again meanwhile
        mirror.release_factory('aprs_ais', [])
        self.assertIn('aprs_ais', mirror._remote.tainted)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestTasker(_Copy):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_windows_draw_again_or_hold(self):
        from gui.guiMain import cfg_factory_tk as F
        mirror, _c, sent, factory = self.loaded_after_factory()
        drawn = tk.Toplevel(self.root)
        drawn.cfg_reloaded = lambda areas: areas == ('aprs_ais',)  # draws itself again (all areas of the round)
        held = tk.Toplevel(self.root)                               # no cfg_reloaded: holds the factory values
        refuses = tk.Toplevel(self.root)
        refuses.cfg_reloaded = lambda areas: False                 # unsaved input: keeps it
        self.root.cfg_reloaded = lambda areas: True                # a main window that drew again
        gui = mock.Mock(cfg_mirror=mirror, main_win=self.root)
        self.assertEqual(F.tasker(gui), ['aprs_ais'])
        self.assertEqual(mirror._remote.factory_holders['aprs_ais'], {F.token_of(held), F.token_of(refuses)})
        self.assertEqual(F.tasker(gui), [])                         # once
        held.destroy()
        refuses.destroy()
        self.root.update()
        self.assertNotIn('aprs_ais', mirror._remote.tainted)
        self.reset_lat(mirror, factory)
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])
        drawn.destroy()

    def test_once_a_round_all_areas_together(self):
        """ a settings window builds its pages once for all areas that came in one round """
        from gui.guiMain import cfg_factory_tk as F
        calls = []
        mirror = mock.Mock()
        mirror.factory_reloaded.return_value = ['aprs_ais', 'digi_cfg']
        win = tk.Toplevel(self.root)
        self.addCleanup(win.destroy)
        win.cfg_reloaded = lambda areas: calls.append(areas) or True
        self.root.cfg_reloaded = lambda areas: True
        self.assertEqual(F.tasker(mock.Mock(cfg_mirror=mirror, main_win=self.root)), ['aprs_ais', 'digi_cfg'])
        self.assertEqual(calls, [('aprs_ais', 'digi_cfg')])
        self.assertEqual([c.args for c in mirror.release_factory.call_args_list], [('aprs_ais', []), ('digi_cfg', [])])

    def test_the_main_window_holds_unless_it_drew_again(self):
        """ SECURITY>GUI-44 MUSS: its side bars and tabs may hold values of the build time - fail-closed """
        from gui.guiMain import cfg_factory_tk as F
        mirror, _c, sent, factory = self.loaded_after_factory()
        F.tasker(mock.Mock(cfg_mirror=mirror, main_win=self.root))   # no cfg_reloaded on the main window
        self.assertEqual(mirror._remote.factory_holders['aprs_ais'], {F.token_of(self.root)})
        with self.assertRaises(M.MirrorWriteError):
            self.reset_lat(mirror, factory)
        self.assertEqual(sent, [])

    def test_a_window_that_fails_but_exists_holds(self):
        """ KANN 1: a TclError counts as drawn again only if the window is gone """
        from gui.guiMain import cfg_factory_tk as F
        win = tk.Toplevel(self.root)
        self.addCleanup(win.destroy)

        def fails(_area):
            raise tk.TclError('half built')
        win.cfg_reloaded = fails
        self.assertFalse(F._draws_again(win, ('aprs_ais',)))

    def test_without_a_main_window_the_mark_stays(self):
        """ GUI-44 rest KANN: no windows known - never released (fail-closed) """
        from gui.guiMain import cfg_factory_tk as F
        mirror = mock.Mock()
        mirror.factory_reloaded.return_value = ['aprs_ais']
        self.assertEqual(F.tasker(mock.Mock(cfg_mirror=mirror, main_win=None)), [])
        mirror.release_factory.assert_not_called()

    def test_tokens_are_never_used_again(self):
        """ KANN 2: a token per window, not id() (a new window may get the id of a closed one) """
        from gui.guiMain import cfg_factory_tk as F
        tokens = set()
        for _i in range(20):
            win = tk.Toplevel(self.root)
            tokens.add(F.token_of(win))
            self.assertEqual(F.token_of(win), F.token_of(win))
            win.destroy()
        self.assertEqual(len(tokens), 20)

    def test_locally_nothing(self):
        from gui.guiMain import cfg_factory_tk as F
        self.assertEqual(F.tasker(mock.Mock(cfg_mirror=M.CfgMirror(client=None), main_win=self.root)), [])
        self.assertEqual(F.tasker(mock.Mock(spec=[])), [])

    def test_the_round_runs_it(self):
        import inspect
        from gui.guiMain import guiMain_Tasker
        self.assertIn('cfg_factory_tk.tasker', inspect.getsource(guiMain_Tasker.GuiTasker._tasker_1_sec))


class TestSettingsWindow(unittest.TestCase):
    def test_draws_again_without_input_keeps_input(self):
        from gui.settings.guiSettingsMain import SettingsMain
        win = mock.Mock(spec=['has_changes', '_reinit_tabs'])
        win.has_changes.return_value = False
        self.assertTrue(SettingsMain.cfg_reloaded(win, ('aprs_ais', 'digi_cfg')))
        win._reinit_tabs.assert_called_once_with()
        win = mock.Mock(spec=['has_changes', '_reinit_tabs'])
        win.has_changes.return_value = True
        self.assertFalse(SettingsMain.cfg_reloaded(win, ('aprs_ais',)))
        win._reinit_tabs.assert_not_called()


if __name__ == '__main__':
    unittest.main()
