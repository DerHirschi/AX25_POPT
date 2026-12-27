"""R72 hunt in the remote GUI: what the GUI kept of a login must not outlive it when the same window logs in again
(relogin on the same NetClient after a lost login, maybe on a core that started again).

  * ui_access kept, per client object, the names refused as local only and the snapshots with their versions:
    an operator that became admin got those names never asked again; after a restart of the core (its versions
    begin at 1 again) an old snapshot with the same number was taken as new. forget_login() drops both, the
    session calls it when the login is back.
  * ui_snap_versions.SnapVersions kept the larger version of every name: the new core's smaller ones were all
    dropped - channels, ports and the rest stayed the old ones. It subscribed only snapshot_changed, and a
    NetClient subscription filters by kinds, so even a resync never reached it. Now resync and client_state
    (a new login) come and start the versions again.
Real NetClient against a real listener over loopback (tests/test_gui_net_client_r71); calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from core.ui_port.net.client import _NetSub
from gui.guiMain import ui_access
from gui.guiMain.ui_snap_versions import KINDS, SnapVersions
from gui.remote_connect.session import RemoteSession
from test_gui_net_client_r71 import PW, Base, wait_for
from test_gui_remote_connect_r71 import FakeClient


class TestForgetLogin(unittest.TestCase):
    def test_session_back_drops_what_was_kept_of_the_login_before(self):
        client = FakeClient()
        ui_access.local_only_refused(client).add('monitor')
        client.__dict__['_gui_snapshots'] = {'ports': (1, {'old': True})}
        session = RemoteSession(client, {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'},
                                {'role': 'operator'})
        session.logged_in_again({'role': 'admin'})
        self.assertEqual(ui_access.local_only_refused(client), set())
        self.assertNotIn('_gui_snapshots', client.__dict__)

    def test_a_client_without_dict_is_fine(self):
        ui_access.forget_login(object())


class TestSnapVersionsKinds(unittest.TestCase):
    def test_a_net_subscription_lets_resync_and_client_state_through(self):
        sub = _NetSub(lambda *a: None, KINDS, 'tk-snapshots')
        for kind in ('snapshot_changed', 'resync', 'client_state'):
            self.assertTrue(sub.wants(kind), kind)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestReloginOnTheNet(Base):
    def test_new_login_starts_the_versions_again(self):
        c, _events, _ = self.logged_in()
        sv = SnapVersions(clock=Clock())
        self.assertTrue(sv.attach(c))
        self.assertEqual(sv.version(c, 'channels', lambda name: 5000), 5000)    # as from a core running long
        self.assertEqual(sv.version(c, 'channels', lambda name: 3), 5000)       # kept (no event, not stale)
        store = self.listener.api.store
        store.end(store.logins()[0], 'idle')
        wait_for(self, c, lambda: c.state == 'lost')
        got = []
        c.relogin_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got and c.state == 'connected')
        wait_for(self, c, lambda: sv.drain(0.5, 100) >= 0 and sv.logins == 1)
        self.assertEqual(sv.version(c, 'channels', lambda name: 3), 3)          # the new core's version
        self.assertEqual(sv.resyncs, 0)

    def test_resync_of_the_client_reaches_it(self):
        c, _events, _ = self.logged_in()
        sv = SnapVersions(clock=Clock())
        sv.attach(c)
        sv.version(c, 'channels', lambda name: 7)
        c._resync(c._gen, None)                         # what the client does when the station says resync
        wait_for(self, c, lambda: sv.drain(0.5, 100) >= 0 and sv.resyncs == 1)
        self.assertEqual(sv.version(c, 'channels', lambda name: 8), 8)


if __name__ == '__main__':
    unittest.main()
