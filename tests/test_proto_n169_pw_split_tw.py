"""
N169 (KOORDINATION, RECHTE-108), doc/protokolle/prp.md 3.2a (ff9c791b7): PRP secret and SYS password apart.
prp_pw_sha256 = hex SHA256(password UTF-8), PRP only; auth_password = SYS password in clear text, SYS only.
Spec tests M1-M7 of DEV-Testwache from the spec text, plus the points of KOORDINATION: migration once (also at the
second load), way back with the old field name, SYS empty + PRP set = SYS off, no clear text and no hash in logs
or audit lines.
Names from DEV-Rechte (RECHTE>TESTWACHE-3, 7cd3fa16f) in block A; the migration through the real load step. Passwords made up, calls MD<n>xxx.
"""
import hashlib
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB import rights_manager as rmod
from UserDB.rights_manager import PRPRightsManager

PW = 'Geheim-Test-169a'
PW2 = 'Anderes-Test-169b'
H = hashlib.sha256(PW.encode('utf-8')).hexdigest()
H2 = hashlib.sha256(PW2.encode('utf-8')).hexdigest()


# ---------------------------------------------------------------- A: adapter (names from DEV-Rechte)
def _pick(obj, *names):
    return next((getattr(obj, n) for n in names if callable(getattr(obj, n, None))), None)


def _raw_as_saved(db):
    """ the file as the load step reads it: an entry without a PRP secret comes from before N169 (key missing),
    one with a secret was saved since N169 (key there) """
    return {k: ({'auth_password': e.auth_password} if not e.prp_pw_sha256
                else {'auth_password': e.auth_password, 'prp_pw_sha256': e.prp_pw_sha256}) for k, e in db.db.items()}


def _migrate(db, raw=None):
    """ the real load step UserDB._migrate_prp_secrets (with its log and audit lines) on a UserDB without __init__.
    7e4bd655a (RECHTE-49): only the keys of legacy_keys(file) are migrated; raw = the file as loaded """
    import inspect
    import threading
    from UserDB.UserDBmain import UserDB
    u = UserDB.__new__(UserDB)
    u.db, u._lock, u._save_blocked = db.db, threading.RLock(), False
    u.save_data = lambda *a, **k: None
    if len(inspect.signature(UserDB._migrate_prp_secrets).parameters) > 1:
        from UserDB.prp_secret import legacy_keys
        u._migrate_prp_secrets(legacy_keys(_raw_as_saved(db) if raw is None else raw))
    else:
        u._migrate_prp_secrets()


class A:
    """ names from DEV-Rechte (RECHTE>TESTWACHE-3, 7cd3fa16f) """
    get_prp = staticmethod(lambda rm, call: (lambda v: v.hex() if v else v)(rm.get_prp_secret(call)))
    get_sys = staticmethod(lambda rm, call: rm.get_sys_login_password(call))
    set_prp = staticmethod(lambda rm, call, pw: rm.set_prp_password(call, pw))
    set_sys = staticmethod(lambda rm, call, pw: rm.set_sys_login_password(call, pw))
    migrate = staticmethod(lambda db, raw=None: _migrate(db, raw))


BUILT = all(callable(getattr(PRPRightsManager, n, None))
            for n in ('get_prp_secret', 'get_sys_login_password', 'set_sys_login_password'))
WHY = 'N169 not built (get_prp_secret / set_sys_login_password missing)'


class _DB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        if call_str in self.db:
            return self.db[call_str]
        if add_new:
            self.db[call_str] = _entry()
            return self.db[call_str]
        return None


def _entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None, prp_pw_sha256=None, sys_pw='')
    base.update(kw)
    return SimpleNamespace(**base)


@unittest.skipUnless(BUILT, WHY)
class Base(unittest.TestCase):
    def setUp(self):
        self.audits = []
        sec = mock.Mock()
        sec.audit = lambda *a, **k: self.audits.append((a, k))
        for target, new in (('core.security.get_security', lambda: sec), ('UserDB.rights_manager._save_change',
                                                                           lambda *a, **k: None)):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    def rm(self, entries):
        rm = PRPRightsManager.__new__(PRPRightsManager)
        rm._prp_root = None
        rm._user_db = _DB(entries)
        rm._predefined_levels = {}
        rm._global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []}
        return rm

    def no_secret(self, text, what):
        for s in (PW, PW2, H, H2, H[:16], H2[:16]):
            self.assertNotIn(s, text, f'{what} holds a password or hash')


class M1M2Migration(Base):
    def test_m1_clear_text_entry_migrated_both_logins_same_password(self):
        db = _DB({'MD1ABC': _entry(auth_password=PW)})
        with self.assertLogs(level='DEBUG') as cm:
            logging.getLogger().debug('start')
            A.migrate(db)
        e = db.db['MD1ABC']
        self.assertEqual(e.prp_pw_sha256, H)
        self.assertEqual(e.auth_password, PW, 'auth_password stays: the SYS password from now on')
        rm = self.rm(db.db)
        self.assertEqual(A.get_prp(rm, 'MD1ABC'), H)
        self.assertEqual(A.get_sys(rm, 'MD1ABC'), PW)
        self.assertEqual(len(self.audits), 1, 'one audit line per migrated call')
        self.no_secret(repr(self.audits) + '\n'.join(cm.output), 'audit/log')

    def test_m2_second_run_and_second_load_change_nothing(self):
        db = _DB({'MD1ABC': _entry(auth_password=PW), 'MD2ABC': _entry(auth_password=PW2, prp_pw_sha256=H)})
        A.migrate(db)
        n = len(self.audits)
        A.migrate(db)
        self.assertEqual(len(self.audits), n, 'second run: no new audit line')
        self.assertEqual(db.db['MD1ABC'].prp_pw_sha256, H)
        self.assertEqual(db.db['MD2ABC'].prp_pw_sha256, H, 'an entry with prp_pw_sha256 is not touched again')
        self.assertEqual(db.db['MD2ABC'].auth_password, PW2)

    def test_m5_entry_saved_since_n169_never_migrated(self):
        """ RECHTE-49: a SYS password set after N169 (file key prp_pw_sha256: null) never becomes a PRP secret;
        a removed PRP password stays removed over a restart; the entry from before N169 is migrated """
        try:
            from UserDB.prp_secret import legacy_keys          # noqa: F401
        except ImportError:
            self.skipTest('prp_secret.legacy_keys (RECHTE-49) not built')
        db = _DB({'MD1ABC': _entry(auth_password=PW), 'MD4ABC': _entry(auth_password=PW2)})
        raw = {'MD1ABC': {'auth_password': PW}, 'MD4ABC': {'auth_password': PW2, 'prp_pw_sha256': None}}
        A.migrate(db, raw)
        self.assertEqual(db.db['MD1ABC'].prp_pw_sha256, H, 'from before N169: migrated')
        self.assertFalse(db.db['MD4ABC'].prp_pw_sha256, 'saved since N169 with null: never migrated')
        self.assertEqual(db.db['MD4ABC'].auth_password, PW2, 'the SYS password stays')
        self.assertEqual(len(self.audits), 1)

    def test_m1_entry_without_password_untouched(self):
        db = _DB({'MD3ABC': _entry()})
        A.migrate(db)
        self.assertFalse(db.db['MD3ABC'].prp_pw_sha256)
        self.assertEqual(self.audits, [])


class M3M4Apart(Base):
    def test_m3_prp_alone_sys_off(self):
        rm = self.rm({'MD1ABC': _entry()})
        self.assertEqual(A.set_prp(rm, 'MD1ABC', PW), '')
        e = rm._user_db.db['MD1ABC']
        self.assertEqual(e.prp_pw_sha256, H)
        self.assertFalse(e.auth_password, 'setting PRP never sets SYS')
        self.assertFalse(A.get_sys(rm, 'MD1ABC'), 'SYS empty + PRP set: no SYS login (fail closed)')

    def test_m4_sys_alone_prp_unchanged(self):
        rm = self.rm({'MD1ABC': _entry(prp_pw_sha256=H, auth_password=PW)})
        A.set_sys(rm, 'MD1ABC', PW2)
        e = rm._user_db.db['MD1ABC']
        self.assertEqual(e.auth_password, PW2)
        self.assertEqual(e.prp_pw_sha256, H, 'changing SYS never changes PRP')

    def test_m3_prp_change_keeps_sys(self):
        rm = self.rm({'MD1ABC': _entry(prp_pw_sha256=H, auth_password=PW)})
        A.set_prp(rm, 'MD1ABC', PW2)
        e = rm._user_db.db['MD1ABC']
        self.assertEqual((e.prp_pw_sha256, e.auth_password), (H2, PW))


class M5WayBack(Base):
    def test_m5_old_reader_sys_login(self):
        """ an older PoPT reads only auth_password: after migration and after SYS changed apart it holds SYS """
        db = _DB({'MD1ABC': _entry(auth_password=PW)})
        A.migrate(db)
        rm = self.rm(db.db)
        A.set_prp(rm, 'MD1ABC', PW2)
        old_reader = db.db['MD1ABC'].auth_password       # what the old get_auth_password reads
        self.assertEqual(old_reader, PW, 'old PoPT: SYS goes on, PRP takes the SYS password (known state)')

    def test_m5_update_again_finds_hash(self):
        db = _DB({'MD1ABC': _entry(auth_password=PW, prp_pw_sha256=H2)})
        A.migrate(db)
        self.assertEqual(db.db['MD1ABC'].prp_pw_sha256, H2)


class M6NoClearText(Base):
    def test_m6_set_prp_no_clear_text_anywhere(self):
        rm = self.rm({'MD1ABC': _entry()})
        with self.assertLogs(level='DEBUG') as cm:
            logging.getLogger().debug('start')
            A.set_prp(rm, 'MD1ABC', PW)
        e = rm._user_db.db['MD1ABC']
        self.assertNotIn(PW, repr(vars(e)), 'PRP password in clear text in the entry')
        self.no_secret('\n'.join(cm.output) + repr(self.audits), 'log/audit')

    def test_m6_export_has_no_secret(self):
        from UserDB import UserDBmain
        self.assertIn('prp_pw_sha256', UserDBmain.LOCAL_ONLY_FIELDS, 'the PRP secret never leaves the station')


class M7Ssid(Base):
    def test_m7_ssid_falls_back_to_base_for_both(self):
        rm = self.rm({'MD1ABC': _entry(prp_pw_sha256=H, auth_password=PW), 'MD1ABC-7': _entry()})
        self.assertEqual(A.get_prp(rm, 'MD1ABC-7'), H)
        self.assertEqual(A.get_sys(rm, 'MD1ABC-7'), PW)

    def test_m7_set_on_ssid_goes_to_base(self):
        rm = self.rm({'MD1ABC': _entry(), 'MD1ABC-7': _entry()})
        A.set_prp(rm, 'MD1ABC-7', PW)
        A.set_sys(rm, 'MD1ABC-7', PW2)
        self.assertEqual(rm._user_db.db['MD1ABC'].prp_pw_sha256, H)
        self.assertEqual(rm._user_db.db['MD1ABC'].auth_password, PW2)


if __name__ == '__main__':
    unittest.main()
