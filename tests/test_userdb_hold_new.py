"""Härte-Review R40 SOLL-1 (DEV-Security, DEV-Telnet): a Telnet guest login must not leave a lasting User-DB entry.

UserDB.hold_new(call)/release_new(call): while a call is held get_entry(add_new=True) creates nothing (None);
existing entries stay. Counted per call, at most HOLD_NEW_MAX calls (more -> False, the guest is refused), a hold
falls away after HOLD_NEW_TTL. Calls invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin


class HoldNewTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import UserDB.UserDBmain as udb
        self.udb = udb
        self.db = udb.UserDB()
        self.now = [1798000000.0]
        self.db._hold_clock = lambda: self.now[0]

    def test_held_call_gets_no_entry_existing_stays(self):
        self.assertIsNotNone(self.db.get_entry('MD1OLD', add_new=True))
        self.assertTrue(self.db.hold_new('md2gst'))
        self.assertTrue(self.db.hold_new('MD1OLD'))
        self.assertIsNone(self.db.get_entry('MD2GST', add_new=True))
        self.assertIsNone(self.db.get_entry('MD2GST', add_new=True, with_ssid=True))
        self.assertNotIn('MD2GST', self.db.db)
        self.assertIs(self.db.get_entry('MD1OLD'), self.db.db['MD1OLD'])         # existing entry: as before
        self.db.release_new('MD2GST')
        self.assertIsNotNone(self.db.get_entry('MD2GST'))                        # free again

    def test_base_hold_covers_ssids(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        for call in ('MD2GST-1', 'MD2GST-15'):
            with self.subTest(call=call):
                self.assertIsNone(self.db.get_entry(call, add_new=True))
                self.assertIsNone(self.db.get_entry(call, add_new=True, with_ssid=True))
        self.assertEqual([c for c in self.db.db if c.startswith('MD2GST')], [])
        self.assertTrue(self.db.hold_new('MD3GST-2'))                            # an SSID hold: only that call
        self.assertIsNotNone(self.db.get_entry('MD3GST-3'))
        self.assertIsNone(self.db.get_entry('MD3GST-2'))

    def test_counted_per_call(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        self.assertTrue(self.db.hold_new('MD2GST'))                              # second session, same call
        self.db.release_new('MD2GST')
        self.assertIsNone(self.db.get_entry('MD2GST'))                           # one session still on
        self.db.release_new('MD2GST')
        self.db.release_new('MD2GST')                                            # one too many: ignored
        self.db.release_new('MD9UNK')
        self.assertIsNotNone(self.db.get_entry('MD2GST'))

    def test_limit_fails_closed(self):
        with mock.patch.object(self.udb, 'HOLD_NEW_MAX', 2):
            self.assertTrue(self.db.hold_new('MD1AAA'))
            self.assertTrue(self.db.hold_new('MD1BBB'))
            self.assertFalse(self.db.hold_new('MD1CCC'))
            self.assertTrue(self.db.hold_new('MD1AAA'))                          # a held call may count up
        for bad in ('', None, 'not a call', 5):
            with self.subTest(bad=bad):
                self.assertFalse(self.db.hold_new(bad))

    def test_hold_expires(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        self.now[0] += self.udb.HOLD_NEW_TTL - 1
        self.assertIsNone(self.db.get_entry('MD2GST'))
        self.now[0] += 2
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertIsNotNone(self.db.get_entry('MD2GST'))
        self.assertIn('expired', logs.output[0])
        self.assertNotIn('MD2GST', logs.output[0])                               # no call in the log

    def test_no_entry_is_none_not_false(self):
        """ ax25Connection._set_user_db_ent checks 'is None': a beacon call must not give False. """
        beacon = next(c for c in self.udb.MH_BEACON_FILTER if c not in self.db.db)    # 'ALL' exists at start
        self.assertIsNone(self.db.get_entry(beacon, add_new=True))


class ConnectionWithoutEntryTest(unittest.TestCase):
    """ ax25Connection copes with get_entry() -> None (held guest call), as with a beacon call. """

    def test_set_user_db_ent_and_distance(self):
        import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
        from ax25.ax25_l3.ax25Connection import AX25Conn
        conn = SimpleNamespace(to_call_str='MD2GST', _userDB=mock.Mock(get_entry=mock.Mock(return_value=None)),
                               user_db_ent='old', last_connect='x', _my_locator='JO00AA')
        conn.set_distance = lambda: AX25Conn.set_distance(conn)
        AX25Conn._set_user_db_ent(conn)
        self.assertIsNone(conn.user_db_ent)
        self.assertEqual(conn.last_connect, 'x')
        AX25Conn.set_distance(conn)


if __name__ == '__main__':
    unittest.main()
