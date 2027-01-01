"""KOORDINATION>GUI-2-176 (R83, user): the core ended, the remote GUI showed the old figures of the statistics for
1 h 43 min without a word. Now, while the login is gone:
  * a band at the top of the main window: 'connection to the core lost (why, hh:mm)', button 'Reconnect ...';
  * every window's title: 'no connection - as of hh:mm';
  * the settings shut OK / Save (and save nothing when called anyway); menu 'Reconnect ...' active only then;
and after the new login (relogin on the same client): the band goes, the titles lose the mark, the settings open
again, every window with remote_reconnected() reads again, the role stays; the event collector ends the waiters
of the old login, reads the station's config again and draws the main window anew (resync).
Values invented (calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n). Tk parts need a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from cfg.string_tab_remote import STR_TABLE_REMOTE
from cfg.string_tab_remote_lost import _FULL_REMOTE_LOST
from gui.guiMain import menubar_model as mb
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.remote_connect import remote_link
from gui.remote_connect.lost_banner import LostBanner
from gui.remote_connect.remote_link import RemoteLink
from gui.remote_connect.session import RemoteSession
from tests.display_ok import display_ok
from tests.test_gui_remote_connect_r71 import FakeClient, tr

PROFILE = {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'}


class _Bar:
    def __init__(self):
        self.shown = []

    def show_remote(self, short, full='', alarm=False, on_click=None):
        self.shown.append((short, alarm))


class TestTexts(unittest.TestCase):
    def test_eleven_languages_and_placeholders(self):
        for key, row in _FULL_REMOTE_LOST.items():
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
                self.assertEqual(STR_TABLE_REMOTE[key], row)
        for text in _FULL_REMOTE_LOST['rcon_lost_banner']:
            self.assertEqual(text.format(why='W', time='T').count('W'), 1, text)
        for text in _FULL_REMOTE_LOST['rcon_stale_since']:
            self.assertIn('T', text.format('T'))

    def test_menu_entry_remote_window_only(self):
        self.assertIn(mb.REMOTE_RECONNECT, mb.REMOTE_WINDOW_ONLY)


@unittest.skipUnless(display_ok(), 'needs a display')
class TestLostAndBack(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.pane = tk.Frame(self.root)
        self.pane.pack(fill='both', expand=True)
        self.client = FakeClient()
        self.session = RemoteSession(self.client, dict(PROFILE), {'role': 'operator'})
        self.link = RemoteLink(self.root, _Bar(), tr, store=None)
        self.reconnects = []
        self.link.banner = LostBanner(self.root, tr, lambda: self.reconnects.append(1), before=self.pane)
        self.reread = []
        self.link.on_reconnected = lambda: self.reread.append('main')
        self.link.attach(self.session)
        self.root.remote_link = self.link
        self.stats = tk.Toplevel(self.root)
        self.stats.title('Statistik')
        self.stats.remote_lost = lambda lost: self.reread.append(('lost', lost))
        self.stats.remote_reconnected = lambda: self.reread.append('stats')

    def tearDown(self):
        self.root.destroy()

    def lose(self, why='remote_off'):
        self.client.emit(state='lost', why=why)
        self.root.update_idletasks()

    def test_band_title_and_hooks_while_lost(self):
        self.assertFalse(self.link.banner.shown)
        before = time.time()
        self.lose()
        self.assertTrue(self.link.banner.shown)
        self.assertGreaterEqual(self.link.lost_since, before - 1)
        hhmm = self.link.since_text()
        self.assertRegex(hhmm, r'^\d\d:\d\d$')
        self.assertIn(hhmm, self.link.banner.text)
        self.assertIn(tr('rcon_why_remote_off').rstrip('.'), self.link.banner.text)
        self.assertEqual(str(self.link.banner.frame.pack_info().get('side')), 'top')
        self.assertEqual(self.root.pack_slaves()[0], self.link.banner.frame)       # above the main pane
        stale = tr('rcon_stale_since').format(hhmm)
        self.assertTrue(self.stats.title().endswith(stale), self.stats.title())
        self.assertIn(stale, self.root.title())
        self.assertEqual(self.reread, [('lost', True)])
        self.assertTrue(remote_link.is_lost(self.root))
        self.assertTrue(remote_link.is_lost(NS(_root_win=self.root)))

    def test_the_time_stays_the_one_of_the_loss(self):
        self.lose()
        first = self.link.lost_since
        self.client.emit(state='lost', why='remote_off')       # a second event of the same loss
        self.assertEqual(self.link.lost_since, first)
        self.assertEqual(self.reread, [('lost', True)])

    def test_back_after_the_new_login(self):
        self.lose()
        self.link.banner.button.invoke()
        self.assertEqual(self.reconnects, [1])
        self.client.emit(state='connected', why='relogin')
        self.session.logged_in_again({'role': 'operator'})
        self.root.update_idletasks()
        self.assertFalse(self.link.banner.shown)
        self.assertIsNone(self.link.lost_since)
        self.assertEqual(self.stats.title(), 'MD2ABC · Statistik')
        self.assertEqual(self.reread, [('lost', True), ('lost', False), 'stats', 'main'])     # once
        self.assertEqual(self.session.role, 'operator')
        self.assertFalse(remote_link.is_lost(self.root))

    def test_reconnect_only_while_lost(self):
        with mock.patch.object(self.link, 'clicked', return_value='dlg') as clicked:
            self.assertIsNone(self.link.reconnect())
            self.lose()
            self.assertEqual(self.link.reconnect(), 'dlg')
            clicked.assert_called_once_with()

    def test_new_certificate_names_it_on_the_button(self):
        self.lose(why='cert_changed')
        self.assertEqual(self.link.banner.button.cget('text'), tr('rcon_reconnect_new'))

    def test_local_window_is_never_lost(self):
        self.assertFalse(remote_link.is_lost(NS()))


@unittest.skipUnless(display_ok(), 'needs a display')
class TestSettingsShut(unittest.TestCase):
    """ the settings window's OK / Save (guiSettingsMain.SettingsMain.remote_lost / _save_btn) """

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def _win(self, lost: bool):
        from gui.settings.guiSettingsMain import SettingsMain
        ok, save = ttk.Button(self.root), ttk.Button(self.root)
        msgs = []
        win = NS(_write_btns=(ok, save), _lang=0,
                 _root_win=NS(remote_link=NS(lost=lost), sysMsg_to_monitor=msgs.append),
                 _save_cfg=mock.Mock(return_value=None))
        return SettingsMain, win, ok, save, msgs

    def test_buttons_shut_and_open(self):
        cls, win, ok, save, _msgs = self._win(True)
        cls.remote_lost(win, True)
        self.assertTrue(ok.instate(['disabled']) and save.instate(['disabled']))
        cls.remote_lost(win, False)
        self.assertFalse(ok.instate(['disabled']) or save.instate(['disabled']))

    def test_save_writes_nothing_while_lost(self):
        cls, win, _ok, _save, msgs = self._win(True)
        self.assertFalse(cls._save_btn(win))
        win._save_cfg.assert_not_called()
        self.assertEqual(len(msgs), 1)


class TestCollectorAfterRelogin(unittest.TestCase):
    """ ui_events_tk.TkUiCollector._ev_client_state: only a relogin ends the old waiters, rereads, redraws """

    def _fake(self):
        calls = []
        mirror = NS(logged_in_again=lambda: calls.append('cfg'))
        fake = NS(lost_client=lambda: calls.append('waiters') or 0, _gui=NS(cfg_mirror=mirror),
                  _ev_resync=lambda f: calls.append(('resync', f.get('dropped'))))
        return fake, calls

    def test_relogin(self):
        fake, calls = self._fake()
        TkUiCollector._ev_client_state(fake, {'state': 'connected', 'why': 'relogin'})
        self.assertEqual(calls, ['waiters', 'cfg', ('resync', 0)])

    def test_nothing_on_other_states(self):
        fake, calls = self._fake()
        for f in ({'state': 'connected', 'why': 'login'}, {'state': 'lost', 'why': 'remote_off'},
                  {'state': 'events_lost'}, {}):
            TkUiCollector._ev_client_state(fake, f)
        self.assertEqual(calls, [])

    def test_mirror_rereads_every_area_of_the_station(self):
        from cfg.cfg_mirror import CfgMirror
        mirror = CfgMirror.__new__(CfgMirror)
        mirror._remote = mock.Mock()
        mirror.logged_in_again()
        mirror._remote.prefetch.assert_called_once_with()
        mirror._remote = None
        mirror.logged_in_again()            # a local mirror: nothing



from test_gui_net_client_r71 import PW, Base, wait_for  # noqa: E402  (a real listener over loopback)


@unittest.skipUnless(display_ok(), 'needs a display')
class TestOnTheNet(Base):
    """ real NetClient against a real listener: the station ends the login (remote_off) - the band and the marks
        come, a query fails meanwhile; 'Reconnect' (relogin, the password again) - the band goes, the role is the
        same, the channels are read again """

    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def ask(self, c):
        got = []
        c.query_async('channels', {}, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        return got[0][0]

    def test_lost_then_back(self):
        c, _events, (_ok, _err, info, _n) = self.logged_in()
        session = RemoteSession(c, dict(PROFILE), info)
        link = RemoteLink(self.root, _Bar(), tr, store=None)
        link.banner = LostBanner(self.root, tr, link.reconnect)
        link.attach(session)
        role = session.role
        win = tk.Toplevel(self.root)
        win.title('Statistik')
        self.assertTrue(self.ask(c))
        store = self.listener.api.store
        store.end(store.logins()[0], 'remote_off')
        wait_for(self, c, lambda: session.state == 'lost')
        self.assertTrue(link.banner.shown)
        self.assertIn(link.since_text(), win.title())
        self.assertFalse(self.ask(c))                       # no data of the core meanwhile
        got = []
        c.relogin_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got and c.state == 'connected')
        session.logged_in_again(got[0][2])
        self.assertFalse(link.banner.shown)
        self.assertEqual(session.role, role)
        self.assertNotIn(link.since_text() or '§', win.title())
        self.assertTrue(self.ask(c))                        # read again after the new login


if __name__ == '__main__':
    unittest.main()
