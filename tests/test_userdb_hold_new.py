"""Härte-Review R40 SOLL-1 (DEV-Security, DEV-Telnet): a Telnet guest login must not leave a lasting User-DB entry.

UserDB.hold_new(call)/release_new(call): while a call is held get_entry(add_new=True) gives a volatile entry (default
values, ent.volatile, never in db, never saved; SECURITY>USERDB-13), add_new=False gives None; existing entries stay. Counted per call, at most HOLD_NEW_MAX calls (more -> False, the guest is refused), a hold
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
        for kw in ({}, {'with_ssid': True}):
            ent = self.db.get_entry('MD2GST', add_new=True, **kw)
            self.assertTrue(getattr(ent, 'volatile', False))
            self.assertEqual((ent.call_str, ent.Language), ('MD2GST', -1))
        self.assertIsNone(self.db.get_entry('MD2GST', add_new=False))
        self.assertNotIn('MD2GST', self.db.db)
        self.assertFalse(getattr(self.db.get_entry('MD1OLD'), 'volatile', False))
        self.assertIs(self.db.get_entry('MD1OLD'), self.db.db['MD1OLD'])         # existing entry: as before
        self.db.release_new('MD2GST')
        self.assertIsNotNone(self.db.get_entry('MD2GST'))                        # free again

    def test_base_hold_covers_ssids(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        for call in ('MD2GST-1', 'MD2GST-15'):
            with self.subTest(call=call):
                self.assertTrue(self.db.get_entry(call, add_new=True).volatile)
                self.assertTrue(self.db.get_entry(call, add_new=True, with_ssid=True).volatile)
        self.assertEqual([c for c in self.db.db if c.startswith('MD2GST')], [])
        self.assertTrue(self.db.hold_new('MD3GST-2'))                            # an SSID hold: only that call
        self.assertIsNotNone(self.db.get_entry('MD3GST-3'))
        self.assertTrue(self.db.get_entry('MD3GST-2').volatile)

    def test_counted_per_call(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        self.assertTrue(self.db.hold_new('MD2GST'))                              # second session, same call
        self.db.release_new('MD2GST')
        self.assertTrue(self.db.get_entry('MD2GST').volatile)                    # one session still on
        self.db.release_new('MD2GST')
        self.db.release_new('MD2GST')                                            # one too many: ignored
        self.db.release_new('MD9UNK')
        self.assertFalse(getattr(self.db.get_entry('MD2GST'), 'volatile', False))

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
        self.assertTrue(self.db.get_entry('MD2GST').volatile)
        self.now[0] += 2
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertIsNotNone(self.db.get_entry('MD2GST'))
        self.assertIn('expired', logs.output[0])
        self.assertNotIn('MD2GST', logs.output[0])                               # no call in the log

    def test_volatile_never_saved_and_never_shared(self):
        self.assertTrue(self.db.hold_new('MD2GST'))
        a, b = self.db.get_entry('MD2GST'), self.db.get_entry('MD2GST')       # two guests, same call
        self.assertIsNot(a, b)
        a.Name, a.Language, a.sys_pw = 'Gast', 2, 'x'                           # changed by the session
        b2 = self.db.get_entry('MD2GST')
        self.assertEqual((b2.Name, b2.Language, b2.sys_pw), (b.Name, -1, b.sys_pw))   # nothing carried over
        self.db.save_data()
        import cfg.constant as const
        with open(const.CFG_user_db_json, encoding='utf-8') as f:
            self.assertNotIn('MD2GST', f.read())
        self.assertNotIn('MD2GST', self.db.db)
        self.assertIsNone(self.db.get_entry(beacon_call(self), add_new=True))  # beacons: None as before

    def test_no_trace_in_export_or_after_release(self):
        """ KOORDINATION: no entry in DB/file/export, same fields as a new entry, release_new leaves nothing. """
        self.assertTrue(self.db.hold_new('MD2GST'))
        vol = self.db.get_entry('MD2GST')
        real = self.db._build_client('MD2GST')                                 # what a new entry would be
        self.assertEqual(set(vars(vol)) - {'volatile'}, set(vars(real)))
        rows, _more, _rev = self.db.export_changes(0, 10000)                   # sync export (A3 S1)
        self.assertNotIn('MD2GST', [r[0] for r in rows])
        self.assertIsNone(self.db.public_info('MD2GST'))                       # USER / UDB <call>
        self.db.release_new('MD2GST')
        self.assertIsNone(self.db.get_entry('MD2GST', add_new=False))
        self.assertNotIn('MD2GST', self.db.db)
        self.db.save_data()
        import cfg.constant as const
        with open(const.CFG_user_db_json, encoding='utf-8') as f:
            self.assertNotIn('MD2GST', f.read())

    def test_no_entry_is_none_not_false(self):
        """ ax25Connection._set_user_db_ent checks 'is None': a beacon call must not give False. """
        beacon = next(c for c in self.udb.MH_BEACON_FILTER if c not in self.db.db)    # 'ALL' exists at start
        self.assertIsNone(self.db.get_entry(beacon, add_new=True))


def beacon_call(test):
    return next(c for c in test.udb.MH_BEACON_FILTER if c not in test.db.db)


class GuestCliTest(TmpDataDirMixin, unittest.TestCase):
    """ TELNET>USERDB-2: the real CLI is built with the volatile entry of a held guest call. """

    def test_cli_builds_with_volatile_entry(self):
        import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
        import UserDB.UserDBmain as udb
        from cli_fake import make_cli
        db = udb.UserDB()
        self.assertTrue(db.hold_new('MD2GST'))
        ent = db.get_entry('MD2GST')
        with mock.patch('cli_fake.SimpleNamespace', side_effect=lambda **kw: ent):
            c, _sent = make_cli('NODE', call='MD2GST')
        self.assertIs(c._user_db_ent, ent)
        self.assertNotIn('MD2GST', db.db)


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
