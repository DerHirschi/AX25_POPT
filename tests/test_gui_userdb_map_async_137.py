import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
USERDB-137 (Testwache, P147 under load): the User-DB window asked userdb.map_points waiting in the Tk thread; a
QueryTimeout (0.5 s budget) left the map without station markers and without a word until the next save. Now:
asked without waiting (map_points_async), drawn when the answer is there; only the newest ask draws (a late old
answer overwrites nothing); a failed ask is asked again while the window is open; an answer after the close does
nothing. Calls invented (MD<n>xxx), temp data dir.
"""
import unittest
from unittest import mock

from tests import test_gui_userdb_look as look


def pt(call):
    return [call, 50.0, 8.0, 'NODE', '']


class TestMapAsync(look._Base):
    def setUp(self):
        super().setUp()
        from gui.UserDB.userdb_access import UserDbAccess
        self.asks = []          # (done, failed) per ask

        def ask(_self, _limit, done, failed=None):
            self.asks.append((done, failed))
            return len(self.asks)
        for p in (mock.patch.object(UserDbAccess, 'map_points_async', ask),
                  mock.patch.object(UserDbAccess, 'map_points',
                                    side_effect=AssertionError('map_points waited in the Tk thread'))):
            p.start()
            self.addCleanup(p.stop)

    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def test_no_wait_markers_when_answer_comes(self):
        win = self.make()
        self.assertEqual(1, len(self.asks))
        self.assertNotIn('MD7MAP', win._markers)
        self.asks[0][0]([pt('MD7MAP')], 1)
        self.assertIn('MD7MAP', win._markers)

    def test_late_old_answer_drawn_over_nothing(self):
        win = self.make()
        win._update_map()
        self.asks[1][0]([pt('MD7NEW')], 1)
        self.asks[0][0]([pt('MD7OLD')], 1)
        self.assertIn('MD7NEW', win._markers)
        self.assertNotIn('MD7OLD', win._markers)
        self.asks[0][1]('timeout')                      # an old failure asks nothing again either
        self.assertIsNone(win._map_retry)

    def test_failure_asked_again_not_silently_empty(self):
        from gui.UserDB import guiUserDB as gudb
        win = self.make()
        self.asks[0][1]('userdb.map_points: no answer from the core within 0.5 s')
        self.assertIsNotNone(win._map_retry, 'a failed ask left the map empty for good')
        self.assertEqual(1, len(self.asks))
        with mock.patch.object(gudb, 'MAP_RETRY_MS', 1):
            win._ask_map_points()                       # what the after does
        self.assertEqual(2, len(self.asks))
        self.asks[1][0]([pt('MD7MAP')], 1)
        self.assertIn('MD7MAP', win._markers)

    def test_backs_off_and_caps(self):
        from gui.UserDB import guiUserDB as gudb
        win = self.make()
        delays = []
        with mock.patch.object(win, 'after', side_effect=lambda ms, _f: delays.append(ms) or 'id'):
            for i in range(9):
                self.asks[-1][1]('timeout')
                win._map_retry = None
                win._ask_map_points()
        self.assertEqual(delays[:3], [gudb.MAP_RETRY_MS, 2 * gudb.MAP_RETRY_MS, 4 * gudb.MAP_RETRY_MS])
        self.assertEqual(max(delays), gudb.MAP_RETRY_MAX_MS)

    def test_answer_after_close_does_nothing(self):
        win = self.make()
        self.asks[0][1]('timeout')
        win.destroy_win()
        self.root.update()
        self.assertIsNone(win._map_retry, 'the new ask outlived the window')
        self.asks[0][0]([pt('MD7MAP')], 1)              # no TclError
        self.asks[0][1]('timeout')


class TestAccessFailed(unittest.TestCase):
    def test_failed_called_on_timeout(self):
        from gui.UserDB.userdb_access import UserDbAccess
        from gui.guiMain import ui_access
        got = []
        with mock.patch.object(ui_access, 'core_query_async',
                               side_effect=lambda _o, _n, cb, **_a: cb(False, 'timeout', None) or 7):
            n = UserDbAccess.map_points_async(mock.Mock(_owner=None), 5, lambda *a: got.append(a), got.append)
        self.assertEqual((7, ['timeout']), (n, got))


if __name__ == '__main__':
    unittest.main()
