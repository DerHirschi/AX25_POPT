import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
"""
R67, SECURITY>PRP-62 SOLL 2 (KOORDINATION, soft way): the PRP client may still take the peer's SYS password
(sys_pw) when its entry has no PRP secret, but every use logs a throttled WARNING that says where to set the PRP
password; R68 drops the fallback. An update must not break the auto login:
  * an old user DB file (one shared password in auth_password, no key prp_pw_sha256 at all) gets H at the
    migration, the auto login answers with the stored H, no warning;
  * an old entry with sys_pw only gets no H (prp_pw_sha256 is also the peer's secret here), the auto login goes
    on with sys_pw and the warning;
  * counter-checks: an entry saved since N169 (key prp_pw_sha256 there, null) is not migrated (N169 M1 fix); an
    entry with neither secret has no login.
The file dict is loaded as UserDB.__init__ does it (Client from the dict, prp_secret.legacy_keys of the raw file,
migrate only those); the rights manager is the real PRPRightsManager over it. Invented calls (MD<n>xxx) and
invented passwords only; request_login is replaced, nothing is sent.
"""
import hashlib
import unittest
from types import SimpleNamespace

from cfg.cfg_fnc import set_obj_att_fm_dict
from cfg.log_helpers import _THROTTLE
from prp.prp_remote import PRPremote
from tests.log_assert import assert_no_logs
from UserDB import prp_secret
from UserDB.rights_manager import PRPRightsManager
from UserDB.UserDBmain import Client

PEER = 'MD2XYZ'
OLD_PW = 'Altes-Passwort-1'
SYS_PW = 'Baycom-Sys-Pw-2'


class _DB:
    def __init__(self, entries):
        self.db = dict(entries)

    def get_entry(self, call_str, add_new=False):
        return self.db.get(call_str)

    def save_data(self):
        pass

    save_data_soon = save_data


def _raw(**kw):
    """ one entry as the user DB file holds it; an entry from before N169 has no key prp_pw_sha256 """
    return dict(dict(call_str=PEER, Call=PEER, prp_auto_login=True, rights='admin'), **kw)


def _load(raw):
    """ the file dict -> entries and the N169 migration, as UserDB.__init__ does (only the legacy keys) """
    db = {k: set_obj_att_fm_dict(new_obj=Client(), input_obj=v) for k, v in raw.items()}
    migrated = prp_secret.migrate(db, only=prp_secret.legacy_keys(raw))
    return db, migrated


def _remote(db):
    r = PRPremote.__new__(PRPremote)
    sent = []
    r.__dict__.update(_state_manager=SimpleNamespace(get_remote=lambda k: None, pending_states={}),
                      _to_call_str=PEER, no_auto_login_once=False, _uid='MD1AAA:MD2XYZ',
                      _connection=SimpleNamespace(call_unproven=False),
                      _rights=PRPRightsManager(SimpleNamespace(userDB=db)),
                      _prp_auth=SimpleNamespace(request_login=lambda password: sent.append(password) or True))
    return r, sent


class SysPwFallbackTest(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)
        _THROTTLE.reset()

    def test_old_user_db_after_migration_auto_login_with_h_no_warning(self):
        raw = {PEER: _raw(auth_password=OLD_PW)}            # before N169: one shared password, no prp_pw_sha256
        self.assertNotIn('prp_pw_sha256', raw[PEER])
        db, migrated = _load(raw)
        self.assertEqual(migrated, [PEER])
        r, sent = _remote(_DB(db))
        self.assertEqual(r._rights.get_prp_secret(PEER), hashlib.sha256(OLD_PW.encode()).digest())
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertTrue(r.auto_login())
        self.assertEqual(sent, [None])                      # the stored H, never a clear text

    def test_old_sys_pw_only_entry_logs_in_with_a_warning(self):
        db, migrated = _load({PEER: _raw(sys_pw=SYS_PW)})
        self.assertEqual(migrated, [])                      # no H from sys_pw (the peer's secret field)
        r, sent = _remote(_DB(db))
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertTrue(r.auto_login())
        self.assertEqual(sent, [SYS_PW])
        text = '\n'.join(cm.output)
        self.assertIn('with the SYS password', text)
        self.assertIn(f'--set-password {PEER} --for prp', text)
        self.assertNotIn(SYS_PW, text)

    def test_the_warning_is_throttled(self):
        r, sent = _remote(_DB(_load({PEER: _raw(sys_pw=SYS_PW)})[0]))
        with self.assertLogs('PoPT', level='WARNING'):
            r.cmd_login_request()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            r.cmd_login_request()
        self.assertEqual(sent, [SYS_PW, SYS_PW])

    def test_counter_check_entry_saved_since_n169_is_not_migrated(self):
        # the key is there (null): the PRP password was removed on purpose, auth_password is the SYS password only
        db, migrated = _load({PEER: _raw(auth_password=OLD_PW, prp_pw_sha256=None)})
        self.assertEqual(migrated, [])
        r, sent = _remote(_DB(db))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])

    def test_counter_check_neither_secret_no_login(self):
        r, sent = _remote(_DB(_load({PEER: _raw()})[0]))
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])
        self.assertNotIn('with the SYS password', '\n'.join(cm.output))


if __name__ == '__main__':
    unittest.main()
