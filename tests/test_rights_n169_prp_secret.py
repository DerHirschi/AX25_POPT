import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
"""N169 (doc/protokolle/prp.md 3.2a, DEV-Rechte): the PRP secret only as H = SHA256(password) in prp_pw_sha256,
the SYS password apart in auth_password. M1-M7 of the spec at the level of the rights manager and the PRP auth
handler, with a real PRPRightsManager over a small fake user DB. Counter-checks throughout. Invented calls
MD<n>xxx and invented passwords only."""
import hashlib
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from prp import prp_auth_handler
from prp.prp_auth_handler import PRPAuthHandler, stored_prp_hash
from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from UserDB import prp_secret
from UserDB.rights_manager import PRPRightsManager

PW = 'Altes-Passwort-1'
SYS_NEW = 'Neues-SYS-Passw-2'
PRP_NEW = 'Neues-PRP-Passw-3'


def H(pw) -> bytes:
    return hashlib.sha256(pw.encode()).digest()


class _DB:
    def __init__(self, entries=None):
        self.db = dict(entries or {})
        self.saved = 0

    def get_entry(self, call_str, add_new=False):
        if call_str not in self.db and add_new:
            self.db[call_str] = SimpleNamespace(auth_password=None, prp_pw_sha256=None)
        return self.db.get(call_str)

    def save_data(self):
        self.saved += 1

    save_data_soon = save_data


def _entry(**kw):
    return SimpleNamespace(**dict(dict(auth_password=None, prp_pw_sha256=None), **kw))


def _manager(db):
    return PRPRightsManager(SimpleNamespace(userDB=db))


class Root:
    """ one PRP connection end (as in test_prp_login_reflection) with a real rights manager """
    def __init__(self, rights, peer='MD2XYZ'):
        self.uid = 'U'
        self.to_call_str = peer
        self.port_handler = type('Core', (), {})()     # own login state per test (nonce limits, test_prp_login_*)
        self.own = {}
        self.prp_state_manager = SimpleNamespace(set_own=self.own.__setitem__, set_remote=lambda k, v: None,
                                                 add_pending=lambda *a: None, get_own=self.own.get)
        self.prp_rights = rights
        self.tx = []

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        self.tx.append((opt_id, tx_flag, bytes(data)))

    def sent(self, opt_id, tx_flag):
        return [d for o, t, d in self.tx if o == opt_id and t == tx_flag]


def _login(server_rights, client_pw=None, client_rights=None):
    """ a whole login: client (with a typed password or its stored secret) -> server; True = ACK """
    s, c = Root(server_rights), Root(client_rights or _manager(_DB()))
    sa, ca = PRPAuthHandler(s), PRPAuthHandler(c)
    if not ca.request_login(client_pw):
        return None
    sa.handle_login_req(True, b'')
    ca.handle_login_req(False, s.sent(PRP_OPT_LOGIN_REQ, False)[-1])
    resp = c.sent(PRP_OPT_LOGIN_RESP, True)
    if not resp:
        return None
    sa.handle_login_resp(True, resp[-1])
    return s.sent(PRP_OPT_LOGIN_RESP, False)[-1] == PRP_ACK


class Base(unittest.TestCase):
    def setUp(self):
        for target in ('report_conn', '_sec_login_wait'):
            p = mock.patch.object(prp_auth_handler, target, return_value=None)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager._audit_password')
        self.audit = p.start()
        self.addCleanup(p.stop)
        # the login itself, not the block list or the remote lock (they have their own tests)
        for target, value in (('is_blocked', False),):
            p = mock.patch.object(PRPRightsManager, target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(prp_auth_handler, 'is_remote_locked', return_value=False)
        p.start()
        self.addCleanup(p.stop)


class TestMigrationM1M2(Base):
    def test_m1_clear_text_entry_gets_h_and_keeps_sys(self):
        db = {'MD2XYZ': _entry(auth_password=PW), 'MD3ABC': _entry(), 'ALL': _entry()}
        self.assertEqual(prp_secret.migrate(db), ['MD2XYZ'])
        self.assertEqual(db['MD2XYZ'].prp_pw_sha256, H(PW).hex())
        self.assertEqual(db['MD2XYZ'].auth_password, PW)                       # the SYS password stays
        self.assertIsNone(db['MD3ABC'].prp_pw_sha256)                          # counter-check: no password
        rights = _manager(_DB(db))
        self.assertTrue(_login(rights, PW))                                     # PRP as before
        self.assertEqual(rights.get_auth_password('MD2XYZ'), PW)                # SYS as before
        self.assertFalse(_login(rights, 'Falsches-Passwort'))                   # counter-check

    def test_m2_twice_changes_nothing_and_a_later_sys_change_never_moves_prp(self):
        db = {'MD2XYZ': _entry(auth_password=PW)}
        prp_secret.migrate(db)
        db['MD2XYZ'].auth_password = SYS_NEW                                    # SYS changed after the update
        self.assertEqual(prp_secret.migrate(db), [])
        self.assertEqual(db['MD2XYZ'].prp_pw_sha256, H(PW).hex())
        db['MD2XYZ'].prp_pw_sha256 = 'kaputt'                                   # unreadable: not touched
        self.assertEqual(prp_secret.migrate(db), [])
        self.assertIsNone(_manager(_DB(db)).get_prp_secret('MD2XYZ'))           # ... and no login (fail closed)

    def test_m1_the_user_db_hook_saves_at_once_and_logs_calls_only(self):
        from UserDB.UserDBmain import UserDB
        udb = UserDB.__new__(UserDB)
        import threading
        udb._lock, udb._save_blocked = threading.RLock(), False
        udb.db = {'MD2XYZ': _entry(auth_password=PW)}
        udb.save_data = mock.Mock()
        with self.assertLogs('PoPT', level='INFO') as cm:
            udb._migrate_prp_secrets({'MD2XYZ'})
        udb.save_data.assert_called_once_with()
        self.assertTrue(any('MD2XYZ' in line for line in cm.output))
        self.assertFalse(any(PW in line or H(PW).hex() in line for line in cm.output))
        udb.save_data.reset_mock()
        udb._migrate_prp_secrets({'MD2XYZ'})                                    # second load: nothing to do
        udb.save_data.assert_not_called()
        udb._save_blocked = True                                                # unreadable file: never written
        udb.db = {'MD3ABC': _entry(auth_password=PW)}
        udb._migrate_prp_secrets({'MD3ABC'})
        self.assertIsNone(udb.db['MD3ABC'].prp_pw_sha256)

    def test_the_field_is_saved_and_loaded(self):
        """ the user DB loads only attributes the Client class has: prp_pw_sha256 must be one """
        from UserDB.UserDBmain import Client
        self.assertTrue(hasattr(Client, 'prp_pw_sha256'))
        self.assertIsNone(Client.prp_pw_sha256)


class TestMigrationOnceOnReloadM1(unittest.TestCase):
    """ KOORDINATION>RECHTE-49 MUSS (UserDB): only an entry from before N169 is migrated - the loaded JSON has no
    prp_pw_sha256 key at all. A null saved since N169 means no PRP password and stays so over restarts. """

    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin
        self._mix = TmpDataDirMixin()
        self._mix.setUp()
        self.addCleanup(self._mix.tearDown)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager._audit_password')
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def _write(data):
        with open('data/UserDB.json', 'w') as f:
            json.dump(data, f)

    @staticmethod
    def _disk():
        with open('data/UserDB.json', encoding='utf-8') as f:
            return json.load(f)

    @staticmethod
    def _load():
        from UserDB.UserDBmain import UserDB
        return UserDB()

    def _migrations(self):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('rights', 'prp_pw_migrated')]

    def test_old_file_migrated_exactly_once(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        with self.assertLogs('PoPT', level='INFO') as cm:
            udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, H(PW).hex())
        self.assertEqual(self._disk()['MD2XYZ']['prp_pw_sha256'], H(PW).hex())        # saved at once
        self.assertEqual(len(self._migrations()), 1)
        self.assertTrue(any('N169 migrated' in line for line in cm.output))
        self.sec.audit.reset_mock()
        with self.assertLogs('PoPT', level='INFO') as cm:
            self._load()                                                                # second start
        self.assertEqual(self._migrations(), [])
        self.assertFalse(any('N169' in line for line in cm.output), cm.output)

    def test_removed_prp_password_stays_removed(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        _manager(udb).clear_prp_password('MD2XYZ')
        udb.save_data()
        self.assertIn('prp_pw_sha256', self._disk()['MD2XYZ'])                         # null, but the key is there
        self.sec.audit.reset_mock()
        udb = self._load()
        self.assertIsNone(udb.db['MD2XYZ'].prp_pw_sha256)                             # not H(SYS) again
        self.assertEqual(udb.db['MD2XYZ'].auth_password, PW)
        self.assertIsNone(_manager(udb).get_prp_secret('MD2XYZ'))
        self.assertEqual(self._migrations(), [])

    def test_sys_set_alone_never_becomes_prp(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': None,
                                'prp_pw_sha256': None}})
        udb = self._load()
        self.assertEqual(_manager(udb).set_sys_login_password('MD2XYZ', PW), '')
        udb.save_data()
        udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].auth_password, PW)
        self.assertIsNone(udb.db['MD2XYZ'].prp_pw_sha256)
        self.assertEqual(self._migrations(), [])

    def test_backup_from_before_n169_says_so(self):
        """ SECURITY>RECHTE-33 KANN: the main file is broken, the backup is from before N169 - it is migrated,
        and an INFO line says that a PRP password removed since then may be back """
        from UserDB.UserDBmain import CFG_user_db_json_bak
        with open(CFG_user_db_json_bak, 'w') as f:
            json.dump({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}}, f)
        with open('data/UserDB.json', 'w') as f:
            f.write('{kaputt')
        with self.assertLogs('PoPT', level='INFO') as cm:
            udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, H(PW).hex())
        self.assertTrue(any('migration from the backup' in line for line in cm.output), cm.output)
        self.assertFalse(any(PW in line for line in cm.output))

    def test_legacy_keys(self):
        self.assertEqual(prp_secret.legacy_keys({'A': {'auth_password': 'x'}, 'B': {'prp_pw_sha256': None},
                                                 'C': None, 'D': object()}), {'A', 'D'})
        self.assertEqual(prp_secret.legacy_keys(None), set())


class TestApartM3M4(Base):
    def setUp(self):
        super().setUp()
        self.db = _DB({'MD2XYZ': _entry(auth_password=PW)})
        prp_secret.migrate(self.db.db)
        self.rights = _manager(self.db)

    def test_m3_prp_alone_sys_empty_is_off(self):
        self.rights.clear_sys_login_password('MD2XYZ')
        self.assertIsNone(self.rights.get_auth_password('MD2XYZ'))              # SYS off (fail closed)
        self.assertFalse(self.rights.has_sys_login_password('MD2XYZ'))
        self.assertTrue(_login(self.rights, PW))                                # PRP still works

    def test_m4_sys_alone_leaves_prp(self):
        self.assertEqual(self.rights.set_sys_login_password('MD2XYZ-7', SYS_NEW), '')
        self.assertEqual(self.db.db['MD2XYZ'].auth_password, SYS_NEW)
        self.assertTrue(_login(self.rights, PW))                                # PRP unchanged
        self.assertFalse(_login(self.rights, SYS_NEW))                          # counter-check
        self.assertIn('8', self.rights.set_sys_login_password('MD2XYZ', 'kurz'))

    def test_prp_alone_leaves_sys(self):
        self.assertEqual(self.rights.set_prp_password('MD2XYZ', PRP_NEW), '')
        self.assertEqual(self.rights.get_auth_password('MD2XYZ'), PW)           # SYS unchanged
        self.assertTrue(_login(self.rights, PRP_NEW))
        self.assertFalse(_login(self.rights, PW))
        self.rights.clear_prp_password('MD2XYZ')
        self.assertFalse(self.rights.has_prp_password('MD2XYZ'))
        self.assertIsNone(_login(self.rights, None, client_rights=self.rights))  # no stored secret: no login
        self.assertEqual(self.rights.get_auth_password('MD2XYZ'), PW)           # SYS still there

    def test_client_auto_login_answers_with_the_stored_h(self):
        client_db = _DB({'MD2XYZ': _entry(prp_pw_sha256=H(PW).hex())})      # the peer's secret, as H only
        self.assertTrue(_login(self.rights, None, client_rights=_manager(client_db)))

    def test_a_changed_secret_ends_the_open_login(self):
        s = Root(self.rights)
        sa, ca = PRPAuthHandler(s), PRPAuthHandler(Root(_manager(_DB())))
        ca.request_login(PW)
        sa.handle_login_req(True, b'')
        ca.handle_login_req(False, s.sent(PRP_OPT_LOGIN_REQ, False)[-1])
        sa.handle_login_resp(True, ca._prp_root.sent(PRP_OPT_LOGIN_RESP, True)[-1])
        with mock.patch.object(prp_auth_handler, 'lock_generation', return_value=sa._login_gen), \
                mock.patch.object(sa, '_end_login'):
            self.assertEqual(sa._login_end_reason(), '')
            self.rights.set_sys_login_password('MD2XYZ', SYS_NEW)            # SYS only: the PRP login holds
            self.assertEqual(sa._login_end_reason(), '')
            self.rights.set_prp_password('MD2XYZ', PRP_NEW)
            self.assertEqual(sa._login_end_reason(), 'PRP password changed or removed')


class TestOnlySysFieldNoLogin(Base):
    """ SECURITY>RECHTE-32 SOLL 1: a rights object that has only the SYS field (no get_prp_secret) gives no PRP
    login with that password, as server and as client """

    def test_server_without_getter_refuses(self):
        rights = SimpleNamespace(get_auth_password=lambda c: PW, is_blocked=lambda c: False)
        self.assertNotEqual(_login(rights, client_pw=PW), True)

    def test_client_without_getter_does_not_answer(self):
        client = SimpleNamespace(get_auth_password=lambda c: PW, is_blocked=lambda c: False)
        a = PRPAuthHandler(Root(client))
        self.assertFalse(a.request_login(None))


class TestWayBackM5(Base):
    def test_m5_old_reader_sees_auth_password(self):
        """ an older PoPT: only auth_password, for PRP and SYS - SYS goes on, PRP with the SYS password """
        db = {'MD2XYZ': _entry(auth_password=PW)}
        prp_secret.migrate(db)
        rights = _manager(_DB(db))
        rights.set_prp_password('MD2XYZ', PRP_NEW)
        # the old version checks PRP against auth_password: modelled as a secret taken from that field
        old_pw = lambda call: db['MD2XYZ'].auth_password       # noqa: E731
        old = SimpleNamespace(get_auth_password=old_pw, get_prp_secret=secret_of(old_pw), is_blocked=lambda c: False)
        self.assertEqual(old.get_auth_password('MD2XYZ'), PW)                   # SYS of the old version
        self.assertTrue(_login(old, PW))                                        # old PRP: the SYS password
        self.assertFalse(_login(old, PRP_NEW))
        self.assertEqual(stored_prp_hash(rights, 'MD2XYZ'), H(PRP_NEW))         # back again: the secret is there


class TestNoClearTextM6(Base):
    def test_m6_setting_prp_leaves_no_clear_text(self):
        db = _DB()
        rights = _manager(db)
        with self.assertLogs('PoPT', level='INFO') as cm:
            self.assertEqual(rights.set_prp_password('MD2XYZ', PRP_NEW), '')
        dump = json.dumps({k: vars(v) for k, v in db.db.items()})
        self.assertNotIn(PRP_NEW, dump)
        self.assertIn(H(PRP_NEW).hex(), dump)
        self.assertIsNone(db.db['MD2XYZ'].auth_password)
        self.assertFalse(any(PRP_NEW in line or H(PRP_NEW).hex() in line for line in cm.output))
        self.assertNotIn(PRP_NEW, repr(self.audit.call_args_list))
        self.assertNotIn(H(PRP_NEW).hex(), repr(self.audit.call_args_list))

    def test_overview_rows(self):
        from UserDB.rights_manager import rights_overview
        db = _DB({'MD2XYZ': _entry(auth_password=PW), 'MD3ABC': _entry(prp_pw_sha256=H(PW).hex())})
        rows = {r['call']: r for r in rights_overview(db, {}, {})['calls']}
        self.assertEqual((rows['MD2XYZ']['prp_pw'], rows['MD2XYZ']['sys_pw']), (False, True))
        self.assertEqual((rows['MD3ABC']['prp_pw'], rows['MD3ABC']['sys_pw']), (True, False))


class TestSsidM7(Base):
    def test_m7_fallback_to_the_ssid_entry_and_removal_on_all(self):
        db = _DB({'MD2XYZ': _entry(), 'MD2XYZ-7': _entry(auth_password=PW, prp_pw_sha256=H(PW).hex())})
        rights = _manager(db)
        self.assertEqual(rights.get_prp_secret('MD2XYZ-7'), H(PW))
        self.assertEqual(rights.get_auth_password('MD2XYZ-7'), PW)
        self.assertTrue(rights.has_prp_password('MD2XYZ'))
        rights.set_prp_password('MD2XYZ-7', PRP_NEW)                            # base call; the SSID one goes
        self.assertEqual(db.db['MD2XYZ'].prp_pw_sha256, H(PRP_NEW).hex())
        self.assertIsNone(db.db['MD2XYZ-7'].prp_pw_sha256)
        self.assertEqual(db.db['MD2XYZ-7'].auth_password, PW)                   # SYS of the SSID untouched
        rights.set_sys_login_password('MD2XYZ', SYS_NEW)
        self.assertIsNone(db.db['MD2XYZ-7'].auth_password)
        rights.clear_prp_password('MD2XYZ-7')
        self.assertIsNone(rights.get_prp_secret('MD2XYZ-7'))
        self.assertEqual(rights.get_auth_password('MD2XYZ-7'), SYS_NEW)


from prp_secret_fake import secret_of     # noqa: E402  an old reader in M5
from cfg.log_helpers import _THROTTLE     # noqa: E402  the throttled lines of stored_prp_hash


class TestHashHelper(unittest.TestCase):
    def test_secret_bytes_only_takes_64_hex(self):
        self.assertEqual(prp_secret.secret_bytes(H(PW).hex().upper()), H(PW))
        for bad in (None, '', 'x' * 64, H(PW).hex()[:63], 7, b'\x00' * 32):
            with self.subTest(bad=bad):
                self.assertIsNone(prp_secret.secret_bytes(bad))

    def test_stored_prp_hash_of_rights_objects(self):
        self.assertEqual(stored_prp_hash(SimpleNamespace(get_prp_secret=lambda c: H(PW)), 'X'), H(PW))
        self.assertIsNone(stored_prp_hash(SimpleNamespace(get_prp_secret=lambda c: None,
                                                          get_auth_password=lambda c: PW), 'X'))   # no fallback
        # SECURITY>RECHTE-32 SOLL 1: without get_prp_secret no PRP secret - never H of the SYS field
        self.assertIsNone(stored_prp_hash(SimpleNamespace(get_auth_password=lambda c: PW), 'X'))
        self.assertIsNone(stored_prp_hash(SimpleNamespace(get_auth_password=lambda c: None), 'X'))
        self.assertIsNone(stored_prp_hash(None, 'X'))
        self.assertEqual(PRP_NACK, b'F')

    def test_wrong_secret_never_falls_back_to_sys(self):
        """ PRP>RECHTE-7 A1: a getter that gives a wrong form or raises means no PRP login - never the SYS field,
        and the log line has no value """
        def boom(call):
            raise ValueError(PW)
        for value in (b'\x01' * 31, 'ab' * 32, 7, boom):
            with self.subTest(value=value):
                rights = SimpleNamespace(get_prp_secret=value if callable(value) else (lambda c, v=value: v),
                                         get_auth_password=lambda c: PW)
                _THROTTLE.reset()
                with self.assertLogs(level='WARNING') as cm:
                    self.assertIsNone(stored_prp_hash(rights, 'X'))
                self.assertNotIn(PW, ' '.join(cm.output))


if __name__ == '__main__':
    unittest.main()
