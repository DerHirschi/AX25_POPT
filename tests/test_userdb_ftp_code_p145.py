"""PRIO 145 F3 (FILETRANSFER>USERDB-5/6, RECHTE>FILETRANSFER-2, KOORDINATION): the FTP one-time code secret in the
User-DB (UserDB/ftp_code.py). Only on a base call; made new, saved and given back once; removed; read as bytes by the
FTP server; never in the state, the log, the audit, a sync/UDS update, the copy to another entry or a network answer
(leaks: NEVER_READ). A SYS password change leaves it. Invented calls only.
"""
import base64
import cli  # noqa: F401  (import order)
import json
import logging
import os
import stat
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401
from UserDB import ftp_code


class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.audit = mock.MagicMock()
        p = mock.patch('core.security.get_security', return_value=self.audit)
        p.start()
        self.addCleanup(p.stop)
        self.db = UserDB()
        self.db.get_entry('MD1ABC', add_new=True).Name = 'Erika'


class Make(Base):
    def test_make_read_renew_delete(self):
        secret, err = self.db.ftp_code_make('MD1ABC')
        self.assertEqual(err, '')
        self.assertEqual(len(secret), 32)
        raw = self.db.ftp_code_secret_of('MD1ABC')
        self.assertEqual(len(raw), 20)
        self.assertEqual(base64.b32encode(raw).decode(), secret)
        state = self.db.ftp_code_state('MD1ABC')
        self.assertTrue(state['set'])
        self.assertTrue(state['date'])
        self.assertNotIn(secret, json.dumps(state))
        again, _ = self.db.ftp_code_make('MD1ABC')
        self.assertNotEqual(again, secret)
        self.assertNotEqual(self.db.ftp_code_secret_of('MD1ABC'), raw, 'the old one stops working')
        self.assertTrue(self.db.ftp_code_delete('MD1ABC'))
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))
        self.assertEqual(self.db.ftp_code_state('MD1ABC'), {'set': False, 'date': ''})
        self.assertFalse(self.db.ftp_code_delete('MD1ABC'))

    def test_base_call_only(self):
        self.db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
        for call in ('MD1ABC-7', '', 'MD1ABC\n', 'md1 abc'):
            self.assertEqual(self.db.ftp_code_make(call), ('', 'ftp_code_ssid'), call)
        self.assertIsNone(getattr(self.db.db['MD1ABC-7'], 'ftp_code_secret', None))
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC-7'))
        self.assertEqual(self.db.ftp_code_make('MD9ZZZ'), ('', 'ftp_code_no_entry'))
        self.assertNotIn('MD9ZZZ', self.db.db, 'never makes an entry')

    def test_saved_at_once_file_private(self):
        secret, _ = self.db.ftp_code_make('MD1ABC')
        from UserDB import UserDBmain
        path = UserDBmain.CFG_user_db_json
        self.assertTrue(os.path.isfile(path))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        from UserDB.UserDBmain import UserDB
        self.assertEqual(base64.b32encode(UserDB().ftp_code_secret_of('MD1ABC')).decode(), secret)

    def test_broken_value_is_none_and_warned_without_value(self):
        bad = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ23456!'
        self.db.get_entry('MD1ABC', add_new=False).ftp_code_secret = bad
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))
        self.assertNotIn(bad, ''.join(cm.output))
        self.assertFalse(self.db.ftp_code_state('MD1ABC')['set'])
        for value in ('A' * 31, 'A' * 33, 'a' * 32, 12, None, ''):
            self.assertIsNone(ftp_code.decode(value), value)

    def test_audit_and_log_without_value(self):
        records = []
        handler = logging.Handler()
        handler.emit = lambda r: records.append(r.getMessage())
        logging.getLogger('PoPT').addHandler(handler)
        self.addCleanup(logging.getLogger('PoPT').removeHandler, handler)
        secret, _ = self.db.ftp_code_make('MD1ABC', by='gui')
        self.db.ftp_code_make('MD1ABC', by='gui')
        self.db.ftp_code_delete('MD1ABC', by='gui')
        actions = [c.args[1] for c in self.audit.audit.call_args_list]
        self.assertEqual(actions, ['ftp_code_made', 'ftp_code_renewed', 'ftp_code_removed'])
        self.assertNotIn(secret, repr(self.audit.audit.call_args_list))
        self.assertNotIn(secret, '\n'.join(records))

    def test_sys_password_leaves_it(self):
        from types import SimpleNamespace
        from UserDB.rights_manager import PRPRightsManager
        secret, _ = self.db.ftp_code_make('MD1ABC')
        rm = PRPRightsManager(SimpleNamespace(userDB=self.db))
        with mock.patch('UserDB.rights_manager._audit_password'):
            rm.set_sys_login_password('MD1ABC', 'Neues-SYS-Pw-145')
            rm.clear_sys_login_password('MD1ABC')
        self.assertEqual(base64.b32encode(self.db.ftp_code_secret_of('MD1ABC')).decode(), secret)


class NeverLeaves(Base):
    def test_local_only_not_public(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS, SYSOP_FIELDS
        for field in ('ftp_code_secret', 'ftp_code_set'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertIn(field, self.db.not_public_vars)
            self.assertNotIn(field, [att for _k, att, _m in SYSOP_FIELDS])

    def test_infos_and_copy(self):
        secret, _ = self.db.ftp_code_make('MD1ABC')
        self.assertNotIn(secret, json.dumps(self.db.public_info('MD1ABC')))
        self.assertNotIn(secret, json.dumps(self.db.sysop_info('MD1ABC')))
        self.db.get_entry('MD1NOD', add_new=True)
        self.db.update_var_fm_dbentry('MD1ABC', 'MD1NOD')
        self.assertIsNone(self.db.db['MD1NOD'].ftp_code_secret)

    def test_sync_import_never_sets_it(self):
        secret, _ = self.db.ftp_code_make('MD1ABC')
        try:
            self.db.update('MD1ABC', {'ftp_code_secret': 'A' * 32}, 'U', ts=1797990000)
        except (KeyError, ValueError):
            pass
        self.assertEqual(self.db.db['MD1ABC'].ftp_code_secret, secret)

    def test_network_answer_never_carries_it(self):
        from core.ui_port import leaks
        self.assertTrue(leaks.NEVER_READ.search('ftp_code_secret'))
        self.assertEqual(leaks.redact_result({'ftp_code_secret': 'A' * 32})['ftp_code_secret'], leaks.REDACTED)
        self.assertEqual(leaks.redact({'ftp_code_secret': 'A' * 32})['ftp_code_secret'], leaks.REDACTED)
        self.assertIsNone(leaks.redact_result({'ftp_code_secret': None})['ftp_code_secret'])


class Facade(Base):
    def test_registered_local_admin_secret_once(self):
        from types import SimpleNamespace
        import UserDB.userdb_ui_port  # noqa: F401
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        make, delete, state = COMMANDS['userdb.ftp_code_make'], COMMANDS['userdb.ftp_code_delete'], \
            QUERIES['userdb.ftp_code_state']
        for c in (make, delete, state):
            self.assertEqual(c.role, 'admin')
            self.assertTrue(c.local_only)
        self.assertTrue(make.secret_result)
        core = SimpleNamespace(get_userDB=lambda: self.db)
        got = make.fnc(core, call='MD1ABC')
        self.assertEqual(base64.b32encode(self.db.ftp_code_secret_of('MD1ABC')).decode(), got['secret'])
        self.assertNotIn(got['secret'], json.dumps(state.fnc(core, call='MD1ABC')))
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            make.fnc(core, call='MD1ABC-3')
        delete.fnc(core, call='MD1ABC')
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))


if __name__ == '__main__':
    unittest.main()
