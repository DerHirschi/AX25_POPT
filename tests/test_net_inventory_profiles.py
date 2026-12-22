"""T1 (R40, PRIO 62 SP1 / 63): profiles learned from own connections -> net_node_profile (core/net_inventory/profiles.py).

Conditions of the coordination are the test list: catalogue values only, own connections only (feeder
note_profile_seen), inventory switch (feed off unless a running inventory registered it), software_change only
after 2 equal observations, no text of the remote station stored. Calls invented (MD<n>xxx).
"""
import unittest
from unittest import mock

from core.net_inventory import profiles as prof
from core.net_inventory.memory_store import MemoryStore
from core.net_inventory.inventory import NetInventory

NOW = 1798000000


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def make(store=None, own=()):
    feed = prof.ProfileFeed()
    clock = Clock()
    inv = NetInventory(store or MemoryStore(), cfg={'enabled': True}, clock=clock, sleep=mock.Mock(),
                       own_bases=lambda: own)
    inv.register_profiles(feed)
    return inv, feed, clock


class RuleTest(unittest.TestCase):
    def obs(self, pid, ver='', ts=NOW, call='MD1ABC'):
        return prof.observation(call, pid, ver, ts, now=NOW)

    def test_catalogue_values_only(self):
        o = self.obs('bpq', '6.0.25')
        self.assertEqual((o['sw_family'], o['prompt_style'], o['login_style']), ('BPQ', 'brace', 'bpq_password'))
        self.assertEqual(set(o), {'callsign', 'profile_id', 'sw_family', 'sw_version', 'prompt_style',
                                  'login_style', 'ts'})
        self.assertIsNone(self.obs('Not/an id'))
        self.assertIsNone(prof.observation('not a call', 'bpq', '', NOW, NOW))
        self.assertEqual(self.obs('bpq', 'v1 <script>')['sw_version'], '')              # not a version
        self.assertEqual(self.obs('nosuchprofile')['sw_family'], '')                   # unknown file: id only
        self.assertEqual(self.obs('bpq', ts=NOW - 30 * 86400)['ts'], NOW)               # out of window

    def test_confirm_before_change(self):
        row, ev = prof.apply_observation(None, self.obs('bpq', '6.0.24'))
        self.assertEqual((row['confirm_n'], row['cand_key'], ev), (1, None, None))
        row, ev = prof.apply_observation(row, self.obs('bpq', '6.0.24', NOW + 10))
        self.assertEqual((row['confirm_n'], row['last_seen'], ev), (2, NOW + 10, None))
        row, ev = prof.apply_observation(row, self.obs('tnn', '1.79', NOW + 20))       # one odd banner
        self.assertEqual((row['profile_id'], row['cand_key'], row['cand_n'], ev), ('bpq', 'tnn 1.79', 1, None))
        row, ev = prof.apply_observation(row, self.obs('bpq', '6.0.24', NOW + 30))     # back: candidate gone
        self.assertEqual((row['profile_id'], row['cand_key'], row['confirm_n']), ('bpq', None, 3))
        row, _ = prof.apply_observation(row, self.obs('bpq', '6.0.25', NOW + 40))
        row, ev = prof.apply_observation(row, self.obs('bpq', '6.0.25', NOW + 50))     # second equal: change
        self.assertEqual((row['sw_version'], row['confirm_n'], row['cand_key']), ('6.0.25', 2, None))
        self.assertEqual((ev['kind'], ev['old'], ev['new'], ev['src']),
                         ('software_change', 'bpq 6.0.24', 'bpq 6.0.25', 'BAN'))
        self.assertEqual(row['first_seen'], NOW)

    def test_generic_says_nothing(self):
        row, _ = prof.apply_observation(None, self.obs('generic'))
        row, ev = prof.apply_observation(row, self.obs('fbb', '7.0.11', NOW + 5))      # first knowledge: at once
        self.assertEqual((row['profile_id'], row['confirm_n'], ev), ('fbb', 1, None))
        row2, ev = prof.apply_observation(row, self.obs('generic', '', NOW + 9))
        self.assertEqual((row2['profile_id'], row2['cand_key'], row2['last_seen'], ev), ('fbb', None, NOW + 9, None))


class InventoryTest(unittest.TestCase):
    def test_feed_off_until_registered_and_after_stop(self):
        feed = prof.ProfileFeed()
        self.assertFalse(feed.offer('MD1ABC', 'bpq', '', NOW))
        inv = NetInventory(MemoryStore(), cfg={'enabled': True}, clock=Clock(), sleep=mock.Mock())
        self.assertTrue(inv.register_profiles(feed))
        self.assertTrue(feed.offer('MD1ABC', 'bpq', '', NOW))
        self.assertIn('BAN', inv.summary()['sources'])
        inv.stop(timeout=0)
        self.assertFalse(feed.active)
        self.assertEqual(inv.store.net_node_profile_get(['MD1ABC'])['MD1ABC']['sw_family'], 'BPQ')  # last tick

    def test_store_without_table_collects_nothing(self):
        store = mock.Mock(spec=['net_inventory_write', 'net_station_get'])
        feed = prof.ProfileFeed()
        inv = NetInventory(store, cfg={'enabled': True}, clock=Clock(), sleep=mock.Mock())
        self.assertFalse(inv.register_profiles(feed))
        self.assertFalse(feed.active)

    def test_tick_writes_rows_and_events_one_transaction(self):
        inv, feed, clock = make(own=('MD9OWN',))
        for ver in ('6.0.24', '6.0.25', '6.0.25'):
            feed.offer('md1abc', 'bpq', ver, clock.t)
        feed.offer('MD9OWN-7', 'popt', '', clock.t)                                    # own station: never
        feed.offer('MD2ABC', 'bad id!', '', clock.t)
        inv.tick()
        store = inv.store
        self.assertEqual(sorted(store.node_profile), ['MD1ABC'])
        self.assertEqual(store.node_profile['MD1ABC']['sw_version'], '6.0.25')
        self.assertEqual([e['kind'] for e in store.events], ['software_change'])
        self.assertEqual(store.calls.count('net_inventory_write'), 1)
        self.assertEqual(inv.counts['rejected:profile'], 1)
        for row in store.node_profile.values():
            self.assertEqual(set(row), set(prof.ROW_KEYS))

    def test_queue_limit_and_store_error(self):
        inv, feed, clock = make()
        for i in range(prof.QUEUE_MAX + 5):
            feed.offer('MD1ABC', 'bpq', '', clock.t)
        with self.assertLogs('PoPT', 'WARNING'):
            inv.tick()
        self.assertEqual(inv.counts['dropped:profile_queue'], 5)
        inv.store.net_inventory_write = mock.Mock(side_effect=RuntimeError('db gone'))
        feed.offer('MD1ABC', 'bpq', '', clock.t)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(inv.write_profiles(), 0)
        self.assertEqual(inv.counts['dropped:profile_store'], 1)


class UserDBFeedTest(unittest.TestCase):
    def test_note_profile_seen_feeds_only_when_on(self):
        from UserDB.sysprofile_detect import DetectResult
        import UserDB.UserDBmain as udb
        res = DetectResult('bpq', '6.0.25', 9, ('ident',))
        with mock.patch.object(prof, 'FEED', prof.ProfileFeed()) as feed:
            udb.USER_DB.note_profile_seen('MD7XYZ', res, own_conn=True)                # inventory off
            self.assertEqual(feed.take(), [])
            feed.active = True
            udb.USER_DB.note_profile_seen('MD7XYZ', res)                               # incoming: never
            udb.USER_DB.note_profile_seen('MD7XYZ', res, own_conn=1)                   # only True itself
            udb.USER_DB.note_profile_seen('MD7XYZ', res, own_conn=True)
            udb.USER_DB.note_profile_seen('MD7XYZ', DetectResult('no/id', '', 0, ()), own_conn=True)
            taken = feed.take()
        self.assertEqual([t[:3] for t in taken], [('MD7XYZ', 'bpq', '6.0.25')])



class SQLiteEndToEndTest(unittest.TestCase):
    """ Feed -> NetInventory -> SQL_Database (SQLite) with the net_node_profile of DEV-DB (feature/db d2e1894a). """

    def setUp(self):
        import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
        from db_fixtures import make_memory_db
        self.db = make_memory_db(with_data=False)
        if not callable(getattr(self.db, 'net_node_profile_get', None)):
            self.skipTest('SQL_Database without net_node_profile (DEV-DB not merged yet)')

    def test_change_after_two_and_one_event(self):
        db, feed = self.db, prof.ProfileFeed()
        inv = NetInventory(db, cfg={'enabled': True}, clock=Clock(), sleep=mock.Mock())
        self.assertTrue(inv.register_profiles(feed))
        for ver in ('6.0.24', '6.0.24', '6.0.25'):
            feed.offer('MD1ABC', 'bpq', ver, NOW)
        inv.tick()
        row = db.net_node_profile_get(['MD1ABC'])['MD1ABC']
        self.assertEqual((row['sw_version'], row['cand_key'], row['cand_n']), ('6.0.24', 'bpq 6.0.25', 1))
        feed.offer('MD1ABC', 'bpq', '6.0.25', NOW + 60)
        inv.tick()
        row = db.net_node_profile_get(['MD1ABC'])['MD1ABC']
        self.assertEqual((row['sw_version'], row['cand_key'], row['confirm_n'], row['sw_family']),
                         ('6.0.25', None, 2, 'BPQ'))
        self.assertEqual((row['first_seen'], row['last_seen']), (NOW, NOW + 60))
        self.assertEqual([r[0] for r in db._run("SELECT kind FROM net_event;")], ['software_change'])



class SeenNeverDecidesTest(unittest.TestCase):
    """ Rule of DEV-Security: a detected profile ('seen', inventory) never decides login, password type or rights.
        Guard: the login and rights code does not read it. """
    FILES = ('cli/cli_main/login_pw.py', 'cli/cli_main/cliMain.py', 'UserDB/rights_manager.py',
             'UserDB/rights_freeze.py')
    NAMES = ('sys_profile_seen', 'net_node_profile', 'net_seen_line', 'seen_summary')

    def test_login_and_rights_code_does_not_read_seen(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        checked = 0
        for rel in self.FILES:
            path = os.path.join(root, rel)
            if not os.path.isfile(path):
                continue
            checked += 1
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for name in self.NAMES:
                self.assertNotIn(name, text, f"{rel} reads {name}")
        self.assertEqual(checked, len(self.FILES))          # a moved file must be noticed


if __name__ == '__main__':
    unittest.main()
