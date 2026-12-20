"""
Review R17 follow-up P2-M1: FILE_DOWNLOAD/FILE_CHUNK_REQ (Sub-OP 12/13) read any file under data/
without login. With a no_login level a spoofed call fetched UserDB.json (auth_password in clear text),
popt_cfg.popt (bypasses the masking of GET_CONFIG) or host_mask.key, then logged in -> P-M1 void.
Now: every file op only after login; protected names are never readable and not listed.
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_admin.prp_admin_modules import prpAdminMod_files
from prp.prp_admin.prp_admin_modules.prpAdminMod_files import is_denied
from tests.test_prp_phase1 import _admin, _last_response

PROTECTED = ('UserDB.json', 'userdb.json.bak', 'popt_cfg.popt', 'port1.popt', 'host_mask.key', 'popt.lock',
             'security/events.db', 'backups/old.tar', 'userdata/MD1ABC/statMD1ABC.popt')


class TestFilesGuard(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in PROTECTED + ('logs/popt.log', 'logs/popt.log.1', 'bbs/mail.txt'):
            path = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as fh:
                fh.write('auth_password: geheim' if 'UserDB' in rel else 'x')
        p = mock.patch.object(prpAdminMod_files, 'CFG_data_path', self.root + '/')
        p.start()
        self.addCleanup(p.stop)

    def _req(self, sub_op, payload, logged_in=True):
        admin, root = _admin(logged_in=logged_in)
        admin.execute_sub_op('u', ADMIN_SUB_OP[sub_op], json.dumps(payload).encode(), request_seq=5)
        return _last_response(root)['json']

    def test_every_file_op_needs_login(self):
        for sub_op, payload in (('FILE_DOWNLOAD', {'op': 'info', 'path': 'UserDB.json'}),
                                ('FILE_DOWNLOAD', {'op': 'list', 'path': ''}),
                                ('FILE_DOWNLOAD', {'op': 'chunk', 'path': 'logs/popt.log', 'chunk': 0}),
                                ('FILE_CHUNK_REQ', {'op': 'chunk', 'path': 'UserDB.json', 'chunk': 0})):
            resp = self._req(sub_op, payload, logged_in=False)
            self.assertEqual(resp, {'status': 'error', 'reason': 'login required'}, payload)

    def test_protected_files_refused_after_login(self):
        for rel in PROTECTED + ('data/UserDB.json', 'USERDB.JSON', './security/../UserDB.json'):
            for sub_op, payload in (('FILE_DOWNLOAD', {'op': 'info', 'path': rel}),
                                    ('FILE_CHUNK_REQ', {'op': 'chunk', 'path': rel, 'chunk': 0})):
                resp = self._req(sub_op, payload)
                self.assertEqual(resp['status'], 'error', (rel, sub_op))
                self.assertNotIn('data', resp)

    def test_symlink_to_protected_file_refused(self):
        os.symlink(os.path.join(self.root, 'UserDB.json'), os.path.join(self.root, 'logs', 'harmless.log'))
        resp = self._req('FILE_CHUNK_REQ', {'op': 'chunk', 'path': 'logs/harmless.log', 'chunk': 0})
        self.assertEqual(resp['status'], 'error')

    def test_protected_names_not_listed(self):
        names = [e[0] for e in self._req('FILE_DOWNLOAD', {'op': 'list', 'path': ''})['entries']]
        self.assertEqual(sorted(names), ['bbs', 'logs', 'userdata'])
        self.assertEqual(self._req('FILE_DOWNLOAD', {'op': 'list', 'path': 'security'})['status'], 'error')
        sub = self._req('FILE_DOWNLOAD', {'op': 'list', 'path': 'userdata/MD1ABC'})
        self.assertEqual(sub['entries'], [])

    def test_logs_and_other_files_still_readable(self):
        resp = self._req('FILE_DOWNLOAD', {'op': 'info', 'path': 'logs/popt.log.1'})
        self.assertEqual((resp['status'], resp['size']), ('ok', 1))
        resp = self._req('FILE_CHUNK_REQ', {'op': 'chunk', 'path': 'bbs/mail.txt', 'chunk': 0})
        self.assertEqual(resp['status'], 'ok')

    def test_rules(self):
        for rel in ('UserDB.json', 'x/popt_cfg.json', 'a.KEY', 'security', 'logs/backup_1.log', 'p.tmp'):
            self.assertTrue(is_denied(rel), rel)
        for rel in ('logs/popt.log', 'bbs/x.txt', '.', 'user.txt', 'keys.txt'):
            self.assertFalse(is_denied(rel), rel)


if __name__ == '__main__':
    unittest.main()
