import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""A15 (N165, R83, DEV-Core measurement A15_MESSUNG_200MS_R83): at 200 ms the remote GUI still froze up to 3 s -
23 waiting queries in the Tk thread, most of them the FIRST read of a kept answer (QueryCache, RoundQuery), the
rest single reads (channel, prp.chan, the APRS monitor's tables, ft.ask_available). Now:
  - QueryCache(first_async=True) / RoundQuery(first_async=True): the first read gives the default and asks
    over query_async (MH lists, routing.ports, schema sources, FT manager)
  - ft.ask_available fire and forget, the channel row from the channels snapshot, the PRP admin's uid from
    prp.station_states, the APRS monitor's pages and tabs over query_async (aprs_ui.ask / kept)
Tk-free. Counter-check: on the base each read here waited (client.query)."""
import inspect
import re
import unittest
from unittest import mock

from gui.guiMain import ui_access, ui_query_cache
from gui.guiMain.ui_round import RoundQuery
from round_world import RoundWorld


class TestQueryCacheFirstAsync(unittest.TestCase):
    def cache(self, with_async=True, first_async=True):
        self.waits, self.sent, self.done = [], [], {}

        def ask(name, _default=None, **args):
            self.waits.append(name)
            return 'waited'

        def ask_async(name, args, done):
            self.sent.append(name)
            self.done[name] = done
            return len(self.sent)
        return ui_query_cache.QueryCache(ask, ask_async if with_async else None, lambda t: None,
                                         first_async=first_async)

    def test_first_read_never_waits(self):
        cache = self.cache()
        self.assertEqual(cache.get('routing.ports', {}), {})
        self.assertEqual(cache.get('routing.ports', {}), {})          # one ticket on its way, not two
        self.assertEqual((self.waits, self.sent), ([], ['routing.ports']))
        self.done['routing.ports'](True, '', {'1': ['AXIP', 'AXIP']})
        self.assertEqual(cache.get('routing.ports', {}), {'1': ['AXIP', 'AXIP']})
        self.assertEqual(self.waits, [])

    def test_without_ask_async_the_old_way(self):
        cache = self.cache(with_async=False)
        self.assertEqual(cache.get('routing.ports', {}), 'waited')
        self.assertEqual(self.waits, ['routing.ports'])

    def test_default_off_waits_as_before(self):
        cache = self.cache(first_async=False)
        self.assertEqual(cache.get('routing.ports', {}), 'waited')
        self.assertEqual(self.waits, ['routing.ports'])

    def test_drop_asks_again_without_waiting(self):
        cache = self.cache()
        cache.get('mh.list', [])
        self.done['mh.list'](True, '', ['a'])
        self.assertEqual(cache.drop('mh.list'), 1)
        self.assertEqual(cache.get('mh.list', []), [])
        self.assertEqual((self.waits, self.sent), ([], ['mh.list', 'mh.list']))


class TestRoundQueryFirstAsync(unittest.TestCase):
    def setUp(self):
        self.world = RoundWorld(self, {'ft.paths': lambda core: {'log_file': '/tmp/x.log'}})

    def test_first_get_asks_without_waiting(self):
        got = []
        q = RoundQuery(self.world.main, 'ft.paths', on_answer=lambda v: got.append(v), first_async=True)
        self.assertIsNone(q.get())
        self.assertTrue(self.world.settle())
        self.assertEqual(got, [{'log_file': '/tmp/x.log'}])
        self.assertEqual(q.get(), {'log_file': '/tmp/x.log'})
        self.assertEqual(self.world.waited, [])
        q.close()

    def test_start_sends_without_a_read(self):
        q = RoundQuery(self.world.main, 'ft.paths', first_async=True)
        self.assertTrue(q.start())
        self.assertFalse(q.start())                 # once
        self.assertTrue(self.world.settle())
        self.assertEqual(q.get(), {'log_file': '/tmp/x.log'})
        self.assertEqual((self.world.waited, self.world.sent.count('ft.paths')), ([], 2))
        self.assertFalse(RoundQuery(self.world.main, 'ft.paths').start())     # without first_async: nothing
        q.close()

    def test_default_waits_once_as_before(self):
        q = RoundQuery(self.world.main, 'ft.paths')
        self.assertEqual(q.get(), {'log_file': '/tmp/x.log'})
        self.assertEqual(self.world.waited, ['ft.paths'])
        q.close()


class TestSingleReads(unittest.TestCase):
    def test_ft_ask_available_fire_and_forget(self):
        self.assertIn('ft.ask_available', ui_access.FIRE_AND_FORGET)

    def test_channel_from_the_snapshot(self):
        """ the user DB button of the main window and the user DB's 'from channel': channel_snap, not channel_row
        (a waiting query 'channel' each, ~0.4 s at 200 ms) """
        from gui.guiMain import guiMain_ToplevelManager as tm
        from gui.UserDB import guiUserDB
        self.assertNotIn('channel_row(', inspect.getsource(tm.ToplevelManager.open_user_db_win))
        self.assertIn('channel_snap(', inspect.getsource(tm.ToplevelManager.open_user_db_win))
        src = inspect.getsource(guiUserDB.UserDB._select_entry_fm_ch_id)
        self.assertNotIn('channel_row(', src)
        self.assertIn('channel_snap(', src)

    def test_prp_admin_asks_no_prp_chan(self):
        from gui.prp.admin import admin_window
        self.assertNotIn("'prp.chan'", inspect.getsource(admin_window.PRPAdminWindow._current_channel_uid))


class _MonPage:
    """ the APRS monitor's _page without its window """
    def __init__(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        self.win = AISmonitor.__new__(AISmonitor)
        self.win._fill_gen, self.win._quit = 0, False


class TestAprsMonitorPages(unittest.TestCase):
    def setUp(self):
        self.mon = _MonPage().win
        self.dones = []
        self.taken = []

    def ask_async(self, win, name, done, **args):
        self.dones.append(done)
        return len(self.dones)

    def test_page_without_waiting(self):
        from gui.aprs import aprs_ui
        with mock.patch.object(aprs_ui, 'query_async', self.ask_async), \
                mock.patch.object(aprs_ui, 'query', side_effect=AssertionError('waited')):
            self.assertEqual(self.mon._page('aprs.rx_buffer', 0, self.taken.append), -1)
            self.dones[0](True, '', {'rows': []})
        self.assertEqual(self.taken, [{'rows': []}])

    def test_refused_page_is_none(self):
        from gui.aprs import aprs_ui
        with mock.patch.object(aprs_ui, 'query_async', self.ask_async):
            self.mon._page('aprs.mon_tables', 0, self.taken.append)
            self.dones[0](False, 'refused')
        self.assertEqual(self.taken, [None])

    def test_old_page_dropped(self):
        """ the buffer deleted (or the window closed) while a page was on its way: not drawn """
        from gui.aprs import aprs_ui
        with mock.patch.object(aprs_ui, 'query_async', self.ask_async):
            self.mon._page('aprs.rx_buffer', 0, self.taken.append)
            self.mon._fill_gen += 1
            self.dones[0](True, '', {'rows': []})
            self.mon._page('aprs.rx_buffer', 0, self.taken.append)
            self.mon._quit = True
            self.dones[1](True, '', {'rows': []})
        self.assertEqual(self.taken, [])

    def test_without_query_async_the_old_way(self):
        from gui.aprs import aprs_ui
        with mock.patch.object(aprs_ui, 'query_async', return_value=0), \
                mock.patch.object(aprs_ui, 'query', return_value={'rows': [1]}):
            self.assertEqual(self.mon._page('aprs.rx_buffer', 0, lambda p: len(p['rows'])), 1)

    def test_tabs_ask_without_waiting(self):
        """ DIGI, own IGate and IGate tab: aprs_ui.ask (shown when the answer came), mon_stats kept """
        from gui.aprs.guiAPRS_Monitor import (guiAPRSmon_DIGI_Tab, guiAPRSmon_IGate_Tab, guiAPRSmon_ownIGate_Mon,
                                              mon_core)
        for mod, name in ((guiAPRSmon_DIGI_Tab, 'aprs.digi_mon'), (guiAPRSmon_IGate_Tab, 'aprs.igates'),
                          (guiAPRSmon_ownIGate_Mon, 'aprs.igate_mon')):
            src = inspect.getsource(mod)
            self.assertIn("aprs_ui.ask(", src, mod.__name__)
            self.assertIsNone(re.search(r"aprs_ui\.query\([^,]+, '" + re.escape(name) + "'", src), mod.__name__)
        self.assertIn("aprs_ui.kept(", inspect.getsource(mon_core))

    def test_stats_tab_redrawn_when_its_first_answer_came(self):
        """ the analysis tab is drawn when built (None at first: kept); the first answer redraws it also while another
        tab is shown - not 'APRS not active' until the tab is chosen """
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        for empty, redrawn in ((True, 1), (False, 0)):
            mon = mock.Mock(spec=['_quit', '_refresh_stats_tab', '_stats_tab', '_detail'])
            mon._quit = False
            mon._stats_tab.empty = empty
            mon._detail.pack_data = None
            AISmonitor._telemetry_came(mon)
            self.assertEqual(mon._stats_tab.refresh.call_count, redrawn, empty)
            mon._refresh_stats_tab.assert_called_once_with()

    def test_ask_failed_only_without_answer(self):
        from gui.aprs import aprs_ui
        for ok, value, shown, failed in ((False, None, [], [1]), (True, None, [None], []), (True, [3], [[3]], [])):
            got, fails = [], []
            with mock.patch.object(aprs_ui, 'query_async', side_effect=lambda _w, _n, done, **_a: done(ok, '', value)
                                   or 1):
                aprs_ui.ask(object(), 'aprs.digi_mon', got.append, failed=lambda: fails.append(1))
            self.assertEqual((got, fails), (shown, failed), (ok, value))

    def test_tab_asks_again_after_a_timeout(self):
        """ no answer: the first fill is asked again after the wait (ask_again), an answer fills and ends it; an answer
        None (no APRS) is no failure """
        from gui.aprs import aprs_ui
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon_DIGI_Tab import APRSmonDIGIMonTree
        later, filled, answers = [], [], [(False, None), (False, None), (True, ['p1'])]
        tab = mock.Mock(spec=['_aprsMon_root', 'digi_tree', 'digi_tree_update', 'after', 'winfo_exists', 'init_tree'])
        tab._aprsMon_root = mock.Mock(_quit=False)
        tab.digi_tree.winfo_exists.return_value = True
        tab.winfo_exists.return_value = True
        tab.digi_tree_update.side_effect = lambda pack, init: filled.append(pack)
        tab.after.side_effect = lambda ms, fnc: later.append((ms, fnc))
        tab.init_tree.side_effect = lambda: APRSmonDIGIMonTree.init_tree(tab)
        def ask(_w, _n, done, **_a):
            ok, value = answers.pop(0)
            done(ok, '', value)
            return 1
        with mock.patch.object(aprs_ui, 'query_async', side_effect=ask), \
                mock.patch.object(aprs_ui, 'unpacked', side_effect=lambda v: v):
            APRSmonDIGIMonTree.init_tree(tab)
            self.assertEqual(len(later), 1)                 # asked again after the wait, nothing filled
            self.assertEqual(filled, [])
            self.assertEqual(later[0][0], 2000)
            later.pop(0)[1]()
            self.assertEqual(later[0][0], 4000)             # the wait grows
            later.pop(0)[1]()
            self.assertEqual((filled, later), (['p1'], []))  # the answer filled, no more asks


if __name__ == '__main__':
    unittest.main()
