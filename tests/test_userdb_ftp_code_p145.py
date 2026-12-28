"""PRIO 145 F3 (FILETRANSFER>USERDB-5/6/8, RECHTE>FILETRANSFER-2, KOORDINATION): the FTP one-time code secret in the
User-DB (UserDB/ftp_code.py, 40 hex). Only on a base call; made new (entry made if missing), saved, the bytes given
back; removed; read as bytes by the FTP server (None for none, broken or blocked); never in the state, the log, the
audit, a sync/UDS update, the copy to another entry or a network answer (leaks: NEVER_READ). A SYS password change
leaves it. The facade is DEV-FileTransfer's. Invented calls only.
"""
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
        raw = self.db.ftp_code_make('MD1ABC')
        self.assertIsInstance(raw, bytes)
        self.assertEqual(len(raw), 20)
        self.assertEqual(self.db.ftp_code_secret_of('MD1ABC'), raw)
        ent = self.db.db['MD1ABC']
        self.assertEqual(ent.ftp_code_secret, raw.hex())
        self.assertRegex(ent.ftp_code_set, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$')
        state = self.db.ftp_code_state('MD1ABC')
        self.assertTrue(state['set'])
        self.assertNotIn(raw.hex(), json.dumps(state))
        again = self.db.ftp_code_make('MD1ABC')
        self.assertNotEqual(again, raw)
        self.assertEqual(self.db.ftp_code_secret_of('MD1ABC'), again, 'the old one is gone')
        self.assertIsNone(self.db.ftp_code_delete('MD1ABC'))
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))
        self.assertIsNone(ent.ftp_code_secret)
        self.assertIsNone(ent.ftp_code_set)
        self.assertIsNone(self.db.ftp_code_delete('MD1ABC'))
        self.assertIsNone(self.db.ftp_code_delete('MD9ZZZ'), 'no entry: no error')
        self.assertNotIn('MD9ZZZ', self.db.db)

    def test_base_call_only(self):
        self.db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
        for call in ('MD1ABC-7', '', 'md1 abc', 'MD1ABCDE', None):
            with self.assertRaises(ValueError, msg=call):
                self.db.ftp_code_make(call)
        self.assertIsNone(getattr(self.db.db['MD1ABC-7'], 'ftp_code_secret', None))
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC-7'))

    def test_make_creates_the_entry_read_never(self):
        self.assertIsNone(self.db.ftp_code_secret_of('MD2NEU'))
        self.assertNotIn('MD2NEU', self.db.db, 'reading never makes an entry')
        raw = self.db.ftp_code_make('MD2NEU')
        self.assertIn('MD2NEU', self.db.db)
        self.assertEqual(self.db.ftp_code_secret_of('MD2NEU'), raw)

    def test_blocked_is_none(self):
        raw = self.db.ftp_code_make('MD1ABC')
        self.db.db['MD1ABC'].blocked = True
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))
        self.db.db['MD1ABC'].blocked = False
        self.assertEqual(self.db.ftp_code_secret_of('MD1ABC'), raw)

    def test_block_list_is_none(self):
        raw = self.db.ftp_code_make('MD1ABC')
        with mock.patch('UserDB.rights_manager._cfg') as cfg:
            cfg.return_value.global_rights = {'block_list': ['MD1ABC']}
            self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'), 'block list, blocked=False (SECURITY>USERDB-44)')
            cfg.return_value.global_rights = {'block_list': []}
            self.assertEqual(self.db.ftp_code_secret_of('MD1ABC'), raw)
        with mock.patch('UserDB.rights_manager.blocked_reason', side_effect=RuntimeError('x')):
            self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'), 'a failing check: closed')

    def test_deleted_entry_takes_it(self):
        self.db.ftp_code_make('MD1ABC')
        self.db.del_entry('MD1ABC')
        self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))

    def test_saved_at_once_file_private(self):
        raw = self.db.ftp_code_make('MD1ABC')
        from UserDB import UserDBmain
        path = UserDBmain.CFG_user_db_json
        self.assertTrue(os.path.isfile(path))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        from UserDB.UserDBmain import UserDB
        self.assertEqual(UserDB().ftp_code_secret_of('MD1ABC'), raw)

    def test_broken_value_is_none_and_warned_without_value(self):
        bad = 'g' * 40
        self.db.get_entry('MD1ABC', add_new=False).ftp_code_secret = bad
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertIsNone(self.db.ftp_code_secret_of('MD1ABC'))
        self.assertNotIn(bad, ''.join(cm.output))
        self.assertFalse(self.db.ftp_code_state('MD1ABC')['set'])
        for value in ('a' * 39, 'a' * 41, ' ' + 'a' * 39, 12, None, '', 'A' * 32):
            self.assertIsNone(ftp_code.decode(value), value)
        self.assertEqual(ftp_code.decode('Ab' * 20), bytes.fromhex('ab' * 20))

    def test_audit_and_log_without_value(self):
        records = []
        handler = logging.Handler()
        handler.emit = lambda r: records.append(r.getMessage())
        logging.getLogger('PoPT').addHandler(handler)
        self.addCleanup(logging.getLogger('PoPT').removeHandler, handler)
        raw = self.db.ftp_code_make('MD1ABC', by='gui')
        self.db.ftp_code_make('MD1ABC', by='gui')
        self.db.ftp_code_delete('MD1ABC', by='gui')
        actions = [c.args[1] for c in self.audit.audit.call_args_list]
        self.assertEqual(actions, ['ftp_code_made', 'ftp_code_renewed', 'ftp_code_removed'])
        for text in (repr(self.audit.audit.call_args_list), '\n'.join(records)):
            self.assertNotIn(raw.hex(), text)
            self.assertNotIn(raw.hex()[:8], text)

    def test_sys_password_leaves_it(self):
        from types import SimpleNamespace
        from UserDB.rights_manager import PRPRightsManager
        raw = self.db.ftp_code_make('MD1ABC')
        rm = PRPRightsManager(SimpleNamespace(userDB=self.db))
        with mock.patch('UserDB.rights_manager._audit_password'):
            rm.set_sys_login_password('MD1ABC', 'Neues-SYS-Pw-145')
            rm.clear_sys_login_password('MD1ABC')
        self.assertEqual(self.db.ftp_code_secret_of('MD1ABC'), raw)


class NeverLeaves(Base):
    def test_local_only_not_public(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS, SYSOP_FIELDS
        for field in ('ftp_code_secret', 'ftp_code_set'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertIn(field, self.db.not_public_vars)
            self.assertNotIn(field, [att for _k, att, _m in SYSOP_FIELDS])

    def test_infos_and_copy(self):
        secret = self.db.ftp_code_make('MD1ABC').hex()
        self.assertNotIn(secret, json.dumps(self.db.public_info('MD1ABC')))
        self.assertNotIn(secret, json.dumps(self.db.sysop_info('MD1ABC')))
        self.db.get_entry('MD1NOD', add_new=True)
        self.db.update_var_fm_dbentry('MD1ABC', 'MD1NOD')          # copy from the sysop (copy_from_sysop)
        self.assertIsNone(self.db.db['MD1NOD'].ftp_code_secret)
        self.assertIsNone(self.db.db['MD1NOD'].ftp_code_set)

    def test_sync_import_never_sets_it(self):
        secret = self.db.ftp_code_make('MD1ABC').hex()
        try:
            self.db.update('MD1ABC', {'ftp_code_secret': 'b' * 40, 'ftp_code_set': 'x'}, 'U', ts=1797990000)
        except (KeyError, ValueError):
            pass
        self.assertEqual(self.db.db['MD1ABC'].ftp_code_secret, secret)

    def test_network_answer_never_carries_it(self):
        from core.ui_port import leaks
        self.assertTrue(leaks.NEVER_READ.search('ftp_code_secret'))
        self.assertEqual(leaks.redact_result({'ftp_code_secret': 'a' * 40})['ftp_code_secret'], leaks.REDACTED)
        self.assertEqual(leaks.redact({'ftp_code_secret': 'a' * 40})['ftp_code_secret'], leaks.REDACTED)
        self.assertIsNone(leaks.redact_result({'ftp_code_secret': None})['ftp_code_secret'])


class HelpSaysSo(unittest.TestCase):
    def test_udb_help_warns_in_every_language(self):
        """ KOORDINATION>USERDB-90 (SECURITY>USERDB-44 KANN 1): the sysop part of the UDB help says that
            data/UserDB.json holds the FTP code secrets, in every language """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            with open(os.path.join(root, 'data', 'help', lang, 'udb.txt'), encoding='utf-8') as f:
                text = f.read()
            sysop = text.split('@sysop', 1)[1]
            self.assertIn('data/UserDB.json', sysop, lang)
            self.assertIn('FTP', sysop, lang)
            self.assertTrue(all(len(line) <= 79 for line in text.splitlines()), lang)


if __name__ == '__main__':
    unittest.main()
