"""Ratchet (R67, KOORDINATION>USERDB-82): no way out of the station carries the PRP/SYS password (auth_password)
or its coming hash (prp_pw_sha256: hex SHA256 of the password, an attribute of the client entry, as secret as
the password; DEV-Rechte N169, RECHTE>USERDB-14). Each way sets both fields on an entry and looks for them in
what goes out: UDS1 (fetch and offer), the UDB GET file, USER/UDB on the CLI, the PRP admin client (GET_USERDB),
the config export, the ui port queries that may leave the station (Fern-GUI / web) and the station dump and
the tasker profile (they must not read the user DB at all). Invented calls and values.
"""
import os
import re
import unittest

import cli  # noqa: F401  (import order, as the other ui port tests)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401
from UserDB.sync import merge, uds1, udb_file

SECRET_FIELDS = ('auth_password', 'prp_pw_sha256')
PW = 'Zq9pwMarkQ7'                       # invented, found by text search
HASH = '5eC7' * 16                        # the same for the hash field
CALL = 'MD5ABC'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def leaks(data) -> bool:
    text = data.decode('utf-8', 'replace') if isinstance(data, (bytes, bytearray)) else repr(data)
    return PW in text or HASH in text or HASH.lower() in text


def armed(db, call=CALL):
    db.update(call, {'name': 'Erika', 'qth': 'Musterstadt'}, 'U', ts=1797990000, create=True)
    ent = db.get_entry(call, add_new=False)
    ent.auth_password = PW
    ent.prp_pw_sha256 = HASH
    return ent


def uds1_bodies(parts):
    """ what a partner reads: every part decoded (compressed bodies too) plus the raw bytes """
    out = []
    for part in parts:
        out.append(part)
        msg = uds1.decode(part)
        out.append(repr(msg.records))
    return out


class Ratchet(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        armed(self.db)

    def test_counter_check_marker_is_found(self):
        """ the search works: the entry itself holds both """
        ent = self.db.get_entry(CALL, add_new=False)
        self.assertTrue(leaks(vars(ent)))

    def test_uds1_delta_and_parts(self):
        recs, _more, to = merge.export_delta(self.db, 0)
        self.assertTrue(recs)
        self.assertFalse(leaks(recs))
        for z3 in (False, True):
            kw = {'z3': z3} if 'z3' in uds1.encode_parts.__code__.co_varnames else {}
            parts = uds1.encode_parts('DATA', 'MD2BBB', 1798000000, {'r': str(to)}, recs, **kw)
            for item in uds1_bodies(parts):
                self.assertFalse(leaks(item))

    def test_udb_get_file(self):
        built = udb_file.build_file(self.db, 'MD2BBB', 1798000000)
        data = built[0] if isinstance(built, tuple) else built
        self.assertTrue(data)
        self.assertFalse(leaks(data))
        self.assertFalse(leaks(repr(udb_file.read_file(data, 'MD2BBB').records)))

    def test_cli_user_info(self):
        for info in (self.db.public_info(CALL), self.db.sysop_info(CALL)):
            self.assertTrue(info)
            self.assertFalse(leaks(info))

    def test_prp_admin_get_userdb(self):
        from UserDB.UserDBmain import USER_DB
        from prp.prp_admin.prp_admin_modules.prpAdminMod_userdb import AdminUserDBModule
        armed(USER_DB, 'MD5ABD')
        try:
            mod = AdminUserDBModule.__new__(AdminUserDBModule)
            for req in ({'op': 'get', 'call': 'MD5ABD'}, {'op': 'get'}):
                out = mod._handle_get(req)
                self.assertIn(b'MD5ABD', out)
                self.assertFalse(leaks(out))
        finally:
            USER_DB.del_entry('MD5ABD') if hasattr(USER_DB, 'del_entry') else None

    def test_config_export_with_secrets(self):
        from cfg import cfg_transfer
        from cfg.popt_config import Main_CFG
        from UserDB.UserDBmain import USER_DB
        armed(USER_DB, 'MD5ABE')
        doc = cfg_transfer.build_export(Main_CFG(), None, with_secrets=True)
        self.assertFalse(leaks(cfg_transfer.dumps_export(doc)))

    def test_ui_port_queries_with_the_secret_are_local_admin(self):
        """ Fern-GUI / web: a query of the user DB areas that returns one of the fields stays local and admin """
        import UserDB.userdb_ui_port, UserDB.rights_ui_port, UserDB.userdb_sync_ui_port  # noqa: F401
        import UserDB.addressbook_ui_port  # noqa: F401
        from core.ui_port.queries import QUERIES
        from test_ui_port_s2_facade import fake_core
        core = fake_core()
        core.get_userDB = lambda: self.db
        ran, carrying = 0, []
        for name, q in sorted(QUERIES.items()):
            if not getattr(q.fnc, '__module__', '').startswith('UserDB.'):
                continue
            args = {}
            for arg, typ in q.args.items():
                typ = typ[0] if isinstance(typ, tuple) else typ
                args[arg] = CALL if typ is str else (0 if typ is int else None)
            try:
                result = q.fnc(core, **{k: v for k, v in args.items() if v is not None})
            except Exception:           # needs more of the core than the fake has: not this ratchet's job
                continue
            ran += 1
            if leaks(result):
                carrying.append(name)
                self.assertTrue(q.local_only, name)
                self.assertEqual(q.role, 'admin', name)
        self.assertGreater(ran, 5)
        self.assertEqual(carrying, ['userdb.access'])     # the sysop's own rights tab, local only

    def test_fields_are_local_only_and_not_public(self):
        """ a secret field of the client entry is local only (never copied, U16) and not public; prp_pw_sha256
            joins LOCAL_ONLY_FIELDS with its Client attribute (DEV-Rechte N169: LOCAL_ONLY_FIELDS holds Client
            fields only, test_userdb_store) - this test then holds it there """
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS, Client
        for field in SECRET_FIELDS:
            self.assertIn(field, self.db.not_public_vars)
            if hasattr(Client, field):
                self.assertIn(field, LOCAL_ONLY_FIELDS)
        self.assertIn('auth_password', LOCAL_ONLY_FIELDS)

    def test_dump_and_profile_do_not_read_the_user_db(self):
        for rel in ('core/diag/station_dump.py', 'gui/guiMain/tasker_profile.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            self.assertIsNone(re.search(r'UserDB|USER_DB|get_userDB|' + '|'.join(SECRET_FIELDS), src), rel)


if __name__ == '__main__':
    unittest.main()
