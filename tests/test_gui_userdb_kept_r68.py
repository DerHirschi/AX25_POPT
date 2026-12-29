import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #9): the User-DB window and its map keep userdb.own_position,
userdb.state, userdb.calls_page (R75) and userdb.map_points per main window (QueryCache) instead of asking them at every open
and tab - the first read waits, later reads get the kept answer; a command sent through UserDbAccess renews them
(query_async, no wait) once it ran. Other queries (userdb.entry, userdb.access ...) are asked each time as before;
a new client starts empty. Calls invented (MD<n>xxx), Tk-free."""
import unittest
from types import SimpleNamespace

from core.ui_port.client import UiClient
from gui.UserDB import userdb_access
from gui.UserDB.userdb_access import UserDbAccess


class Client(UiClient):
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self):
        self.asked, self.async_asked, self.calls = [], [], []
        self.answers = {'userdb.own_position': {'lat': 50.5, 'lon': 7.1},
                        'userdb.state': {'save_blocked': False, 'peer_params_learning': True},
                        'userdb.calls_page': {'calls': ['MD1ABC', 'MD2XYZ'], 'next': -1, 'total': 2},   # R75: pages
                        'userdb.map_points': {'points': [['MD1ABC', 50.0, 7.0, 'BBS', ['/', '-']]], 'total': 1},
                        'userdb.entry': {'call_str': 'MD1ABC'}}
        self.done_of = {}

    def query(self, name, /, **args):
        self.asked.append((name, args))
        return self.answers.get(name)

    def query_async(self, name, args=None, done=None, owner=None):
        self.async_asked.append(name)
        self.done_of[len(self.async_asked)] = (name, done)
        return len(self.async_asked)

    def call(self, name, /, **args):
        self.calls.append(name)
        return 41


class Base(unittest.TestCase):

    def setUp(self):
        self.client = Client()
        self.waiters = {}
        col = SimpleNamespace(job_waiters=self.waiters)
        self.main = SimpleNamespace(ui_client=self.client, ui_collector=col)
        self.db = UserDbAccess(self.main)

    def names(self):
        return [n for n, _a in self.client.asked]


class TestKept(Base):

    def test_reads_ask_once(self):
        for _ in range(3):
            self.assertEqual(self.db.own_position(), (50.5, 7.1))
            self.assertFalse(self.db.save_blocked())
            self.assertTrue(self.db.peer_params_learning())
            self.assertEqual(self.db.keys(), ['MD1ABC', 'MD2XYZ'])
            self.assertEqual(self.db.map_points(500)[1], 1)
        self.assertEqual(sorted(self.names()),
                         ['userdb.calls_page', 'userdb.map_points', 'userdb.own_position', 'userdb.state'])

    def test_args_apart(self):
        self.db.keys()
        self.db.get_keys_by_typ('SYSOP')
        self.db.get_keys_by_typ('SYSOP')
        self.db.map_points(100)
        self.db.map_points(200)
        self.assertEqual(self.names(), ['userdb.calls_page', 'userdb.calls_page', 'userdb.map_points', 'userdb.map_points'])

    def test_copy_given(self):
        self.db.keys().append('MD9BAD')
        self.assertEqual(self.db.keys(), ['MD1ABC', 'MD2XYZ'])

    def test_other_queries_as_before(self):
        self.db.get_entry('MD1ABC')
        self.db.get_entry('MD1ABC')
        self.assertEqual(self.names(), ['userdb.entry', 'userdb.entry'])

    def test_command_renews_once_it_ran(self):
        self.db.keys()
        got = []
        job = self.db.call('copy_from_sysop', lambda ok, err='': got.append(ok), call='MD2XYZ', sysop='MD1ABC')
        self.assertEqual(job, 41)
        self.assertEqual(self.client.async_asked, [])          # not before the command ran
        self.waiters.pop(job)(True, '')                         # its job_done
        self.assertEqual(got, [True])
        self.assertEqual(self.client.async_asked, ['userdb.calls_page'])     # renewed without waiting
        self.assertEqual(self.names(), ['userdb.calls_page'])

    def test_delete_drops_the_call_list(self):
        """ R81 user find: after entry_delete / entry_new the next list read waits for the new list (no renew of
            the old one, which the window's done would read) """
        for name in ('entry_delete', 'entry_new'):
            with self.subTest(name=name):
                self.db.keys()
                got = []
                job = self.db.call(name, lambda ok, err='': got.append(ok), call='MD2XYZ')
                self.waiters.pop(job)(True, '')
                self.assertEqual(got, [True])
                self.assertEqual(self.client.async_asked, [])
                before = len(self.names())
                self.db.keys()
                self.assertEqual(len(self.names()), before + 1, 'the list was not asked again')

    def test_new_client_starts_empty(self):
        self.db.own_position()
        self.main.ui_client = Client()
        self.db.own_position()
        self.assertEqual(len(self.main.ui_client.asked), 1)

    def test_without_main_window_as_before(self):
        db = UserDbAccess(SimpleNamespace())
        self.assertEqual(db.own_position(), (0.0, 0.0))
        self.assertIsNone(userdb_access._kept(SimpleNamespace()))


if __name__ == '__main__':
    unittest.main()
