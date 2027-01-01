import cli  # noqa: F401  (import order: avoids circular imports)
"""
GCV-26/27 (TESTWACHE-204 live updates, KOORDINATION>GUI-2-180). GCV-26: the side tabs Connects / Kanal / MH of the
remote GUI followed 9.5 ... > 20 s late (locally ~1 s, the main window 2 s). Cause: the core sent snapshot_changed of
a local_only snapshot (connections, channel_states, mh_recent) only to its local clients - DEV-Core sends it to every
client that may read the snapshot (KOORDINATION decision: no polling in the remote GUI). GUI part: a side tab reads
the snapshot in every round, a new version is fetched without waiting and shown the round after; the page Kanal sets
its fields again when the core's values of the channel changed (on_ch_stat_change ran only at the status event, with
the held old row).
GCV-27: the operator's channel button stayed '1' and red after a connect, one change behind - the buttons draw at the
status event from the held 'channels', the fetched new one drew nothing; now its coming draws them again.
Counter-check (old ui_access / side frame / main window): nothing drawn when the answer comes, the Kanal fields
never set again. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from tests.test_remote_gui_bad_net_fg import SlowClient


class _Remote(unittest.TestCase):
    def setUp(self):
        from gui.guiMain import ui_access as ua
        self.ua = ua
        self.client = SlowClient({'connections': 5, 'channels': 2})
        self.drawn = []
        self.main = NS(ui_client=self.client, snapshot_came=self.drawn.append)
        for p in (mock.patch.object(ua, 'main_of', lambda owner: owner),
                  mock.patch.object(ua, '_collector_of', lambda owner: None)):
            p.start()
            self.addCleanup(p.stop)

    def read(self, name):
        return self.ua.snapshot(self.main, name)


class TestCameDraws(_Remote):
    def test_side_tab_follows_the_version_within_a_round(self):
        """ snapshot_changed (the core sends it to the remote admin too, KOORDINATION decision): the side tab's
            next round fetches without waiting, the round after shows it """
        self.read('connections')
        self.client.poll()
        self.client.versions['connections'] = 6
        self.assertEqual(self.read('connections')['v'], 5)          # the held one while the new one comes
        self.client.poll()
        self.assertEqual(self.read('connections')['v'], 6)
        self.assertEqual(self.client.sync, [])

    def test_new_value_drawn_same_value_not(self):
        self.read('channels')
        self.client.poll()
        self.assertEqual(self.drawn, ['channels'])          # first value
        self.client.versions['channels'] = 3
        self.read('channels')
        self.client.poll()                                  # same content ({'name', 'v'} differs: v 3)
        self.assertEqual(self.drawn, ['channels', 'channels'])
        self.client.versions['channels'] = 4

        def same():
            while self.client.pending:
                name, done, _m = self.client.pending.pop(0)
                done(True, '', {'name': 'channels', 'v': 3})
        self.read('channels')
        same()
        self.assertEqual(self.drawn, ['channels', 'channels'])      # nothing new: not drawn again


class TestMainWindowDraws(unittest.TestCase):
    def test_channels_came_draws_the_buttons(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        calls = []
        fake = NS(ch_status_update=lambda: calls.append('ch'), conn_btn_update=lambda: calls.append('btn'))
        PoPT_GUI_Main.snapshot_came(fake, 'channels')
        PoPT_GUI_Main.snapshot_came(fake, 'mh_recent')
        self.assertEqual(calls, ['ch', 'btn'])

    def test_channel_states_came_draws_the_buttons(self):
        """ GCV-39 (CORE-502, x10 disconnect): a late channel_states answer draws the buttons again """
        from gui.guiMain.guiMain import PoPT_GUI_Main
        calls = []
        fake = NS(ch_status_update=lambda: calls.append('ch'), conn_btn_update=lambda: calls.append('btn'))
        PoPT_GUI_Main.snapshot_came(fake, 'channel_states')
        self.assertEqual(calls, ['ch'])


class TestKanalFollows(unittest.TestCase):
    def side(self, rows):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        self.set_calls = []
        fake = NS(_root_class=NS(channel_index=1), KANAL_KEYS=SideTabbedFrame.KANAL_KEYS,
                  on_ch_stat_change=lambda: self.set_calls.append(1))
        p = mock.patch('gui.guiMain.frames.guiMain_TabbedSideFrame.channel_state', lambda owner, ch: rows.get(ch))
        p.start()
        self.addCleanup(p.stop)
        return fake, SideTabbedFrame._kanal_follow

    def test_set_again_when_the_core_values_change_only(self):
        row = {'max_frame': 1, 'pac_len': 128, 'rnr': False, 'link_holder': False, 'cli_remote': True,
               't2_set_ms': 1700, 't2_auto': False, 'rtt_last': 0.1, 'tx_buff': 0}
        rows = {}
        fake, follow = self.side(rows)
        follow(fake)                                        # no connection yet
        rows[1] = dict(row)
        follow(fake)                                        # connected: set
        for i in range(5):                                  # counters move: not set again (the user's edit stays)
            rows[1] = dict(row, rtt_last=0.2 + i, tx_buff=i)
            follow(fake)
        rows[1] = dict(row, max_frame=3, pac_len=160, t2_auto=True, t2_set_ms=2888)
        follow(fake)                                        # the core's values: set
        del rows[1]
        follow(fake)                                        # disconnected: set (fields off)
        self.assertEqual(len(self.set_calls), 4)



def _login(test, role, names=frozenset({'channels'})):
    from gui.guiMain import ui_access
    p = mock.patch.object(ui_access, '_MAIN_CLIENT', [NS(query_names=names, role=role)])
    p.start()
    test.addCleanup(p.stop)


class TestSidePages(unittest.TestCase):
    """ GCV-27/31/36: remote operator / viewer - the side pages whose source the role may not read (Connects,
    Routing, BBS, Tracer, PRP) lie under a cover with the shared note line and ask nothing; the PRP page never says
    'No PRP station'; admin and local as before """
    ADMIN = frozenset({'channels', 'routing.status', 'prp.chan', 'aprs.traces', 'bbs.state', 'connections'})

    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._root_class = NS()
        side._pages = {p: ttk.Frame(self.root) for p in SideTabbedFrame.PAGE_SOURCES}
        side._sub_nbs = {}
        from fnc.str_fnc import get_strTab
        side._getTabStr = lambda k: get_strTab(k, 0)
        self.side = side

    def cover(self, page):
        return self.side.__dict__.get('_role_covers', {}).get(page)

    def test_operator_viewer_cover_with_note(self):
        from gui.guiMain.unread_note import role_text
        for role in ('operator', 'viewer'):
            _login(self, role, names=frozenset({'channels'}))
            for page in self.side.PAGE_SOURCES:
                self.assertTrue(self.side._page_refused(page), (role, page))
                cover = self.cover(page)
                self.assertTrue(cover.winfo_manager(), (role, page))
                label = cover.winfo_children()[0]
                self.assertEqual(label.cget('text'), role_text(self.side._full_text(page)), page)

    def test_tasker_asks_nothing_on_a_covered_page(self):
        _login(self, 'operator', names=frozenset({'channels'}))
        self.side._page_now = lambda: 'routing'
        with mock.patch('gui.guiMain.frames.guiMain_TabbedSideFrame.boxmail_tick'), \
                mock.patch.object(self.side, '_update_routing_status', create=True) as upd:
            self.assertFalse(self.side.tasker())
        upd.assert_not_called()

    def test_admin_and_local_without_cover(self):
        _login(self, 'admin', names=self.ADMIN)
        for page in self.side.PAGE_SOURCES:
            self.assertFalse(self.side._page_refused(page), page)
            self.assertIsNone(self.cover(page), page)
        self.assertFalse(self.side._page_refused('mh'))                      # a page without source: never

    def test_cover_goes_when_the_login_may_read(self):
        _login(self, 'viewer', names=frozenset({'channels'}))
        self.assertTrue(self.side._page_refused('bbs'))
        _login(self, 'admin', names=self.ADMIN)
        self.assertFalse(self.side._page_refused('bbs'))
        self.assertEqual(self.cover('bbs').winfo_manager(), '')


class TestKanalNeutral(unittest.TestCase):
    """ GCV-27: remote operator / viewer may not read channel_states - the Kanal tab shows no build-time values
    (MaxFrame 1, PacLen 128, T2 1700) for a channel with a connection; admin / local as before """
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._root_class = NS()
        side._max_frame_var = tk.StringVar(self.root, value='1')
        side._pac_len_var = tk.IntVar(self.root, value=128)
        side._t2_var = tk.StringVar(self.root, value='1700')
        self.side = side
        p = mock.patch('gui.guiMain.ui_access.channel_snap', lambda owner, ch: {'to_call': 'MD5ABC'} if ch == 1 else None)
        p.start()
        self.addCleanup(p.stop)

    def values(self):
        s = self.side
        return s._max_frame_var.get(), str(self.root.globalgetvar(s._pac_len_var._name)), s._t2_var.get()

    def test_operator_viewer_neutral(self):
        for role in ('operator', 'viewer'):
            _login(self, role)
            self.assertTrue(self.side._kanal_refused(1) or self.values() == ('', '', ''), role)
            self.assertEqual(self.values(), ('', '', ''), role)
            self.assertFalse(self.side._kanal_refused(1))               # nothing set again each round

    def test_admin_and_without_connection_as_before(self):
        _login(self, 'admin')
        self.assertFalse(self.side._kanal_refused(1))
        _login(self, 'operator')
        self.assertFalse(self.side._kanal_refused(2))                   # no connection on channel 2
        self.assertEqual(self.values(), ('1', '128', '1700'))


if __name__ == '__main__':
    unittest.main()
