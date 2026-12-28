"""
R75 TB-FG (DEV-TestBBS, BERICHT_R75_FERNGUI_NETZ.md): the remote GUI on a bad network.
TB-FG-1: a query read again in the remote GUI's Tk thread answers from what came last (younger than 2 s as it is,
older with one query_async per name and args behind it); the first read still waits; every command forgets.
TB-FG-2/4: in the remote GUI's Tk thread snapshot() never waits for the network (core_state without a version
was a round trip in every tasker round - 10.6 s while the link stalled; after a new login every snapshot reloaded
synchronously, aprs.state every 650 ms): the held value, one query_async per name, its answer kept.
P151-6 (Testwache): a job_done seen before its ticket was bound was kept over a new login - after a core restart
its job ids begin at 1 again and the old answer went to a new ticket; now forgotten at each new or lost login and
only taken within its own login.
TB-FG-5: on 'lost' the status entry was cut at the window edge (the bar only chose one or two lines on a resize of
its own, not when the entry grew to the longer red text), and windows opened while disconnected were empty
without a word - every window now carries the state in its title (as the main window did since R71).
Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from gui.remote_connect.remote_link import RemoteLink
from gui.remote_connect.session import RemoteSession
from tests.test_gui_remote_connect_r71 import FakeClient, tr

PROFILE = {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'}


class SlowClient:
    """ a remote client behind a slow link: query() waits DELAY_S (the old way), query_async answers in poll() """
    DELAY_S = 0.5
    origin = 'net'

    def __init__(self, versions=None):
        self.versions = dict(versions or {})
        self.sync, self.pending, self.asked, self.calls = [], [], [], []
        self.secret = False             # WEB>GUI-2-14: the mark the station gives its answers
        self._gen = 1

    def snapshot_version(self, name):
        return self.versions.get(name, 0)

    def query(self, name, **args):
        import time
        self.sync.append(name)
        time.sleep(self.DELAY_S)
        return {'name': name, 'sync': True}

    def query_marked(self, name, **args):
        return self.query(name, **args), self.secret

    def query_async(self, name, args, done, owner=None, marked=False):
        self.asked.append(name)
        self.pending.append((name, done, marked))
        return len(self.asked)

    def call(self, name, **args):
        self.calls.append(name)
        return 7

    def poll(self):
        while self.pending:
            name, done, marked = self.pending.pop(0)
            value = {'name': name, 'v': self.versions.get(name, 0)}
            done(True, '', (value, self.secret) if marked else value)


def main_with(client):
    return NS(ui_client=client)


class TestSnapshotNeverWaits(unittest.TestCase):
    """ TB-FG-2/4 """

    def setUp(self):
        from gui.guiMain import ui_access as ua
        self.ua = ua
        self.client = SlowClient({'aprs.state': 3})
        self.main = main_with(self.client)
        patches = [mock.patch.object(ua, 'main_of', lambda owner: owner),
                   mock.patch.object(ua, '_collector_of', lambda owner: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def timed(self, name):
        import time
        t0 = time.monotonic()
        value = self.ua.snapshot(self.main, name)
        return value, time.monotonic() - t0

    def test_no_round_trip_in_the_tk_thread(self):
        value, took = self.timed('core_state')              # no version (0): before, a round trip every round
        self.assertIsNone(value)
        self.assertLess(took, 0.1)
        self.assertEqual((self.client.sync, self.client.asked), ([], ['core_state']))
        for _ in range(5):                                  # one fetch on the way: never a second one
            self.assertIsNone(self.timed('core_state')[0])
        self.assertEqual(self.client.asked, ['core_state'])
        self.client.poll()
        self.assertEqual(self.ua.held_snapshot(self.main, 'core_state'), {'name': 'core_state', 'v': 0})
        value, took = self.timed('core_state')              # the held answer at once, a new fetch behind it
        self.assertEqual(value, {'name': 'core_state', 'v': 0})
        self.assertLess(took, 0.1)
        self.assertEqual(self.client.sync, [])

    def test_version_kept_until_it_changes(self):
        self.timed('aprs.state')
        self.client.poll()
        for _ in range(3):
            self.assertEqual(self.timed('aprs.state')[0], {'name': 'aprs.state', 'v': 3})
        self.assertEqual(self.client.asked, ['aprs.state'])  # same version: no fetch
        self.client.versions['aprs.state'] = 4
        self.assertEqual(self.timed('aprs.state')[0]['v'], 3)      # the old one while the new comes
        self.client.poll()
        self.assertEqual(self.timed('aprs.state')[0]['v'], 4)
        self.assertEqual(self.client.sync, [])

    def test_new_login_reloads_without_waiting(self):
        self.timed('channels')
        self.client.poll()
        self.ua.forget_login(self.client)
        value, took = self.timed('channels')
        self.assertLess(took, 0.1)
        self.assertEqual(self.client.sync, [])

    def test_locally_and_in_other_threads_the_old_way(self):
        import threading
        self.client.origin = 'local'
        self.client.DELAY_S = 0
        self.assertEqual(self.ua.snapshot(self.main, 'core_state'), {'name': 'core_state', 'sync': True})
        self.client.origin = 'net'
        got = []
        t = threading.Thread(target=lambda: got.append(self.ua.snapshot(self.main, 'monitor')))
        t.start()
        t.join(5)
        self.assertEqual(got, [{'name': 'monitor', 'sync': True}])

    def test_lost_answer_asked_again(self):
        self.timed('core_state')
        self.client.pending.clear()                         # its done never comes
        import time
        later = time.monotonic() + self.ua.SNAP_PENDING_MAX_S + 1
        with mock.patch('time.monotonic', return_value=later):
            self.ua.snapshot(self.main, 'core_state')
        self.assertEqual(self.client.asked, ['core_state', 'core_state'])


class TestQueryReadAgain(TestSnapshotNeverWaits):
    """ TB-FG-1 """

    def setUp(self):
        super().setUp()
        self.client.DELAY_S = 0.3

    def read(self, name='userdb.calls', **args):
        import time
        t0 = time.monotonic()
        value = self.ua.core_query(self.main, name, **args)
        return value, time.monotonic() - t0

    def later(self, s):
        import time
        return mock.patch('time.monotonic', return_value=time.monotonic() + s)

    def test_first_read_waits_then_kept(self):
        value, took = self.read()
        self.assertEqual(value, {'name': 'userdb.calls', 'sync': True})
        self.assertGreaterEqual(took, 0.25)                 # the first read: as before
        for _ in range(3):
            value, took = self.read()
            self.assertLess(took, 0.1)
        self.assertEqual((len(self.client.sync), self.client.asked), (1, []))

    def test_old_answer_at_once_fetch_behind_it(self):
        self.read()
        with self.later(self.ua.QUERY_FRESH_S + 1):
            value, took = self.read()
            self.assertEqual(value['sync'], True)           # the old one at once
            self.assertLess(took, 0.1)
            self.read()
        self.assertEqual(self.client.asked, ['userdb.calls'])     # one fetch, not one per read
        self.client.poll()
        self.assertEqual(self.read()[0], {'name': 'userdb.calls', 'v': 0})
        self.assertEqual(len(self.client.sync), 1)

    def test_failed_fetch_not_sent_again_every_read(self):
        self.read()
        with self.later(self.ua.QUERY_FRESH_S + 1):
            self.read()
        name, done, _marked = self.client.pending.pop()
        done(False, 'QueryRefused: too many open queries', None)
        with self.later(self.ua.QUERY_FRESH_S + 2):
            for _ in range(5):
                self.read()
        self.assertEqual(self.client.asked, ['userdb.calls'])      # no new fetch per read
        with self.later(self.ua.QUERY_PENDING_MAX_S + self.ua.QUERY_FRESH_S + 5):
            self.read()
        self.assertEqual(len(self.client.asked), 2)               # later again

    def test_bounded(self):
        self.client.DELAY_S = 0
        with mock.patch.object(self.ua, 'QUERIES_KEPT_MAX', 3):
            for ch in range(5):
                self.read('channel', ch_id=ch)
        kept = self.client.__dict__['_gui_queries']
        self.assertEqual(len(kept), 3)
        from gui.guiMain.ui_query_cache import args_key
        self.assertEqual([k[1] for k in kept], [args_key({'ch_id': c}) for c in (2, 3, 4)])    # the oldest went

    def test_secret_answer_never_kept(self):
        """ SECURITY>GUI-2-23: a secret answer read twice - the second read goes to the core again """
        self.client.secret = True
        self.read()
        self.read()
        self.assertEqual(len(self.client.sync), 2)

    def test_unmarked_answer_never_kept(self):
        self.client.query_marked = None                 # an older client: no mark - nothing kept
        self.read()
        self.read()
        self.assertEqual(len(self.client.sync), 2)

    def test_secret_refresh_answer_dropped(self):
        self.read()
        with self.later(self.ua.QUERY_FRESH_S + 1):
            self.read()
        self.client.secret = True                       # the new answer is a secret now (admin, plain transport)
        self.client.poll()
        self.read()
        self.assertEqual(len(self.client.sync), 2)      # not kept: asked of the core

    def test_mark_comes_with_each_answer(self):
        """ SECURITY>GUI-2-24 KANN 1: two queries side by side, one secret - the secret one is never kept """
        self.read('a')
        self.read('b')
        with self.later(self.ua.QUERY_FRESH_S + 1):
            self.read('a')
            self.read('b')
        (na, da, ma), (nb, db, mb) = self.client.pending
        self.assertTrue(ma and mb)                      # the refresh asks for the mark
        da(True, '', ({'name': 'a', 'v': 1}, True))     # a: secret now
        db(True, '', ({'name': 'b', 'v': 1}, False))
        self.client.pending.clear()
        n = len(self.client.sync)
        self.assertEqual(self.read('b')[0], {'name': 'b', 'v': 1})
        self.assertEqual(len(self.client.sync), n)      # b kept
        self.read('a')
        self.assertEqual(len(self.client.sync), n + 1)  # a asked of the core again

    def test_refreshes_in_flight_bounded(self):
        """ WEB>GUI-2-16: the refreshes pass the gate - at most REFRESH_MAX at once, the rest waits """
        names = [f'q{i}' for i in range(5)]
        for n in names:
            self.read(n)
        with self.later(self.ua.QUERY_FRESH_S + 1):
            for n in names:
                value, took = self.read(n)
                self.assertLess(took, 0.1)              # every read: the old answer at once
        self.assertEqual(len(self.client.asked), self.ua.REFRESH_MAX)
        self.client.poll()                              # those answered: places free again
        with self.later(self.ua.QUERY_FRESH_S + 1):
            for n in names:
                self.read(n)
        self.assertEqual(len(self.client.asked), 2 * self.ua.REFRESH_MAX)
        self.assertEqual(len(self.client.sync), 5)      # never a round trip for those

    def test_lost_refresh_stops_counting(self):
        for n in ('a', 'b', 'c'):
            self.read(n)
        with self.later(self.ua.QUERY_FRESH_S + 1):
            for n in ('a', 'b', 'c'):
                self.read(n)
        self.assertEqual(len(self.client.asked), 2)
        self.client.pending.clear()                     # their done never comes
        with self.later(self.ua.QUERY_PENDING_MAX_S + self.ua.QUERY_FRESH_S + 2):
            self.read('c')
        self.assertEqual(self.client.asked[-1], 'c')

    def test_new_generation_forgets(self):
        """ reconnect / resume / lost (the client's login generation) """
        self.read()
        self.client._gen += 1
        self.read()
        self.assertEqual(len(self.client.sync), 2)

    def test_args_kept_apart(self):
        self.read('channel', ch_id=1)
        self.read('channel', ch_id=2)
        self.assertEqual(len(self.client.sync), 2)

    def test_a_command_forgets(self):
        self.read()
        self.ua.transport(self.client.call, 'cfg.set', 'cfg.set', area='x')
        self.read()
        self.assertEqual(len(self.client.sync), 2)          # a read after a write: never the value from before

    def test_a_new_login_forgets(self):
        self.read()
        self.ua.forget_login(self.client)
        self.read()
        self.assertEqual(len(self.client.sync), 2)

    def test_locally_every_read_asks(self):
        self.client.origin = 'local'
        self.client.DELAY_S = 0
        self.read()
        self.read()
        self.assertEqual(len(self.client.sync), 2)


class TestResumingState(unittest.TestCase):
    """ TB-FG-2 GUI side: the client's new state 'resuming' (DEV-Web) """

    def test_known_read_only_no_password(self):
        from gui.remote_connect import connect_model as cm
        self.assertIn('resuming', cm.STATES)
        self.assertTrue(cm.read_only('resuming'))
        self.assertFalse(cm.asks_password('resuming', 'connection_closed'))

    def test_status_text_not_closed(self):
        from gui.remote_connect import connect_model as cm
        def tr(k):
            return '{} {} {} {} {}' if k == 'rcon_tip' else k
        short, full = cm.status_text(tr, 'resuming', 'MD2ABC', 'admin')
        self.assertIn('rcon_st_resuming', short)
        self.assertIn('rcon_st_resuming', full)
        self.assertNotIn('rcon_st_closed', short + full)

    def test_text_in_every_language(self):
        from cfg.string_tab_remote import STR_TABLE_REMOTE as tab
        self.assertEqual(len(tab['rcon_st_resuming']), len(tab['rcon_st_lost']))
        self.assertTrue(all(tab['rcon_st_resuming']))

    def test_client_states_known_to_the_gui(self):
        from core.ui_port.net import client
        from gui.remote_connect import connect_model as cm
        self.assertEqual([s for s in client.STATES if s not in cm.STATES], [])


class TestEarlyJobDoneOfAnOlderLogin(unittest.TestCase):
    """ P151-6 """

    def client(self):
        from core.ui_port.net.client import NetClient
        c = NetClient('127.0.0.1', 10093, tls=False)
        self.addCleanup(c.close)
        return c

    def bind(self, c, job_id):
        got = []
        ticket = c._tickets.new('channel', lambda *a: got.append(a), None, 10.0)
        c._ctl_request = lambda gen, way, body, sent_matters=False: (200, {'ok': True, 'job_id': job_id})
        c._send_query(c._gen, ticket, 'channel', {'name': 'channel'})
        c.poll()
        return got

    def test_forgotten_at_a_new_login(self):
        c = self.client()
        c._take_event('job_done', {'id': 1, 'ok': True, 'error': '', 'result': 'old'}, c._gen)
        self.assertIn(1, c._recent)
        with mock.patch.object(c, '_ensure_sender'):
            c.login_async('MD2ABC', 'pw-MD2-long-1', lambda *a: None)
        self.assertEqual(dict(c._recent), {})
        self.assertEqual(self.bind(c, 1), [])           # the new ticket waits for its own job_done

    def test_forgotten_when_lost(self):
        c = self.client()
        with c._lock:
            c._set_state('connected', '')                # a login that works, then the link is gone
        c._take_event('job_done', {'id': 2, 'ok': True, 'result': 'old'}, c._gen)
        c._lost(c._gen, 'connection_closed')
        self.assertEqual(c.state, 'lost')
        self.assertEqual(dict(c._recent), {})

    def test_event_of_an_older_login_dropped(self):
        c = self.client()
        old = c._gen
        with c._lock:
            c._gen += 1
        c._take_event('job_done', {'id': 3, 'ok': True, 'result': 'old'}, old)
        self.assertEqual(dict(c._recent), {})
        c._take_event('job_done', {'id': 3, 'ok': True, 'error': '', 'result': 'new'}, c._gen)
        self.assertEqual(self.bind(c, 3), [(True, '', 'new')])

    def test_early_entry_of_another_login_not_taken(self):
        c = self.client()
        c._take_event('job_done', {'id': 4, 'ok': True, 'result': 'old'}, c._gen)
        with c._lock:
            c._gen += 1                                 # a login change that did not go through _forget_recent
        self.assertEqual(self.bind(c, 4), [])


class _Bar:
    def __init__(self):
        self.shown = []

    def show_remote(self, short, full='', alarm=False, on_click=None):
        self.shown.append((short, alarm))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.root.withdraw()
        self.addCleanup(self._end)

    def _end(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass


class TestWindowTitles(TkCase):
    """ TB-FG-5 b """

    def setUp(self):
        super().setUp()
        self.client = FakeClient()
        self.session = RemoteSession(self.client, dict(PROFILE), {'role': 'operator'})
        self.link = RemoteLink(self.root, _Bar(), tr, store=None).attach(self.session)
        self.lost = f" – {tr('rcon_st_lost')}"

    def test_open_windows_marked_while_lost(self):
        mh = tk.Toplevel(self.root)
        mh.title('MyHeard')
        inner = tk.Toplevel(mh)                     # a dialog of a window
        inner.title('Filter')
        self.client.emit(state='lost', why='connection_closed')
        self.assertEqual((mh.title(), inner.title()), ('MyHeard' + self.lost, 'Filter' + self.lost))
        self.client.emit(state='connected')
        self.session.logged_in_again({'role': 'operator'})
        self.assertEqual((mh.title(), inner.title()), ('MyHeard', 'Filter'))

    def test_window_opened_while_lost_marked_within_a_round(self):
        self.client.emit(state='lost', why='connection_closed')
        late = tk.Toplevel(self.root)
        late.title('User-Datenbank')
        self.link._mark_round()
        self.assertEqual(late.title(), 'User-Datenbank' + self.lost)

    def test_own_title_change_keeps_the_mark_once(self):
        self.client.emit(state='lost', why='connection_closed')
        win = tk.Toplevel(self.root)
        win.title('Routing')
        self.link.mark_windows()
        self.link.mark_windows()
        self.assertEqual(win.title(), 'Routing' + self.lost)    # not twice
        win.title('Routing – Netz')                             # the window sets a title of its own
        self.link.mark_windows()
        self.assertEqual(win.title(), 'Routing – Netz' + self.lost)

    def test_nothing_while_connected(self):
        win = tk.Toplevel(self.root)
        win.title('MyHeard')
        self.link.mark_windows()
        self.assertEqual(win.title(), 'MyHeard')


class TestStatusEntryNotCut(TkCase):
    """ TB-FG-5 a: the longer red entry takes the second line instead of being cut """

    def test_lost_entry_wraps(self):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as M
        from tests.test_gui_main_status_bars import _Gui
        self.root.deiconify()
        holder = ttk.Frame(self.root, width=1400, height=60)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        bar = M.ConnStatusBar(_Gui(self.root), holder)
        bar.pack(fill='x')
        with mock.patch.object(M, 'core_query', return_value=None):
            bar.update_station_info()
        bar._stat_info_timer_var.set('00:00:00')
        bar.show_remote('⇄ MD2ABC op', 'tip')
        self.root.update()
        one_line = bar._head.winfo_reqwidth() + bar._tail.winfo_reqwidth()
        holder.configure(width=one_line + 4)            # just one line with the short entry
        self.root.update()
        bar.apply_size()
        self.root.update()
        self.assertFalse(bar.wrapped)
        long_text = '⚠ ' + tr('rcon_st_lost') + ' (MD2ABC)'
        bar.show_remote(long_text, 'tip', alarm=True)   # no resize of the bar: only the entry grew
        self.root.update()
        self.assertTrue(bar.wrapped)
        label = bar.remote_label
        self.assertLessEqual(label.winfo_rootx() + label.winfo_width(), bar.winfo_rootx() + bar.winfo_width() + 1)
        self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth())

if __name__ == '__main__':
    unittest.main()
