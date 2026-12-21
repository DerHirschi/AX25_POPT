"""DEV-Rechte R2a (user decision N54): one-time rights pass over the user DB (UserDB/rights_freeze.py).

All calls are invented (MD<n>xxx); plain objects, no files.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB.rights_freeze import apply_n54_task

TASK = dict(freeze_level='basic', guest_to_minimal=True, prp_users_keep_admin=True, old_default_level='basic')


def entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None)
    base.update(kw)
    return SimpleNamespace(**base)


class FreezeTest(unittest.TestCase):

    def test_known_stations_keep_basic(self):
        db = {'ALL': entry(), 'MD1ABC': entry(), 'MD2ABC': entry(rights=''), 'MD3ABC': entry(rights={}),
              'MD4ABC': entry(rights='extended')}
        report = apply_n54_task(db, TASK)
        self.assertEqual([db[c].rights for c in ('MD1ABC', 'MD2ABC', 'MD3ABC')], ['basic'] * 3)
        self.assertEqual(db['MD4ABC'].rights, 'extended')
        self.assertIsNone(db['ALL'].rights)
        self.assertEqual(report['frozen'], ['MD1ABC', 'MD2ABC', 'MD3ABC'])

    def test_ssid_entry_inherits_from_its_base_entry(self):
        db = {'MD1ABC': entry(), 'MD1ABC-7': entry(), 'MD2ABC-3': entry()}
        apply_n54_task(db, TASK)
        self.assertEqual(db['MD1ABC'].rights, 'basic')
        self.assertIsNone(db['MD1ABC-7'].rights)            # inherits 'basic' from MD1ABC
        self.assertEqual(db['MD2ABC-3'].rights, 'basic')    # no base entry: frozen itself

    def test_restricted_guest_becomes_minimal(self):
        db = {'MD1BOT': entry(rights='guest')}
        report = apply_n54_task(db, TASK)
        self.assertEqual(db['MD1BOT'].rights, 'minimal')
        self.assertEqual(report['to_minimal'], ['MD1BOT'])
        db = {'MD1BOT': entry(rights='guest')}
        apply_n54_task(db, dict(TASK, guest_to_minimal=False))
        self.assertEqual(db['MD1BOT'].rights, 'guest')

    def test_default_chosen_by_sysop_freezes_nothing(self):
        db = {'MD1ABC': entry()}
        apply_n54_task(db, dict(TASK, freeze_level='', prp_users_keep_admin=False))
        self.assertIsNone(db['MD1ABC'].rights)

    def test_prp_password_keeps_prp_admin(self):
        """ R2a-1 with R-M1: only an effective level basic/extended (own, inherited or default) becomes admin """
        custom = {'no_login': ['MH'], 'with_login': []}
        db = {'MD1PRP': entry(auth_password='x'), 'MD2PRP': entry(rights='extended', auth_password='x'),
              'MD3PRP': entry(rights=custom, auth_password='x'), 'MD4PRP': entry(rights='admin', auth_password='x'),
              'MD5PRP': entry(rights='guest', auth_password='x', blocked=True),
              'MD6PRP': entry(rights='basic'), 'MD6PRP-2': entry(auth_password='x')}
        report = apply_n54_task(db, TASK)
        self.assertEqual(db['MD1PRP'].rights, 'admin')
        self.assertEqual(db['MD2PRP'].rights, 'admin')
        self.assertEqual(custom, {'no_login': ['MH'], 'with_login': []})   # custom rights: unchanged
        self.assertEqual(db['MD4PRP'].rights, 'admin')
        self.assertEqual(db['MD5PRP'].rights, 'minimal')     # blocked: no PRP admin
        self.assertEqual(db['MD6PRP-2'].rights, 'admin')     # inherited 'basic' from its base entry
        self.assertEqual(report['prp_to_admin'], ['MD1PRP', 'MD2PRP', 'MD6PRP-2'])
        self.assertEqual(report['prp_dropped'], ['MD3PRP'])

    def test_lower_levels_with_password_stay(self):
        """ R-M1: levels the sysop set lower (and own levels) are not raised; the report lists them """
        db = {'MD1G': entry(rights='guest', auth_password='x'), 'MD1M': entry(rights='minimal', auth_password='x'),
              'MD1F': entry(rights='friends', auth_password='x'), 'MD1G-5': entry(auth_password='x')}
        report = apply_n54_task(db, TASK)
        self.assertEqual([db[c].rights for c in ('MD1G', 'MD1M', 'MD1F')], ['minimal', 'minimal', 'friends'])
        self.assertIsNone(db['MD1G-5'].rights)               # inherits 'guest' (now 'minimal') from MD1G
        self.assertEqual(report['prp_to_admin'], [])
        self.assertEqual(report['prp_dropped'], ['MD1F', 'MD1G', 'MD1G-5', 'MD1M'])

    def test_custom_rights_naming_prp_admin_are_not_reported(self):
        db = {'MD1PRP': entry(rights={'no_login': ['MH'], 'with_login': ['prp_admin']}, auth_password='x')}
        report = apply_n54_task(db, TASK)
        self.assertEqual(report['prp_dropped'], [])

    def test_old_default_level_counts_for_stations_without_rights(self):
        task = dict(freeze_level='', guest_to_minimal=False, prp_users_keep_admin=True)
        for default, expected in (('extended', 'admin'), ('guest', None), ('friends', None)):
            db = {'MD1PRP': entry(auth_password='x')}
            apply_n54_task(db, dict(task, old_default_level=default))
            self.assertEqual(db['MD1PRP'].rights, expected, default)

    def test_switch_off(self):
        db = {'MD1PRP': entry(rights='extended', auth_password='x')}
        apply_n54_task(db, dict(TASK, prp_users_keep_admin=False))
        self.assertEqual(db['MD1PRP'].rights, 'extended')

    def test_idempotent(self):
        db = {'MD1ABC': entry(), 'MD1BOT': entry(rights='guest'), 'MD1PRP': entry(auth_password='x')}
        apply_n54_task(db, TASK)
        second = apply_n54_task(db, TASK)
        self.assertEqual(second, dict(frozen=[], to_minimal=[], prp_to_admin=[], prp_dropped=[]))


class UserDBHookTest(unittest.TestCase):
    """ UserDB._apply_rights_task: runs the task once, saves, removes the task from the config. """

    def _db(self, task, save_blocked=False, user_db_json=None):
        import threading
        from UserDB import UserDBmain
        udb = UserDBmain.UserDB.__new__(UserDBmain.UserDB)
        udb._lock = threading.RLock()
        udb._save_blocked = save_blocked
        udb.db = {'MD1ABC': entry()}
        udb.save_data = mock.Mock()
        udb._write_rights_report = mock.Mock()
        glb = {'default_level': 'guest', 'n54_userdb': task}
        cfg = mock.Mock(global_rights=glb)
        patches = [mock.patch.object(UserDBmain, 'POPT_CFG', cfg)]
        if user_db_json is None:
            patches.append(mock.patch.object(UserDBmain.os.path, 'isfile', return_value=False))
        else:
            patches.append(mock.patch.object(UserDBmain, 'CFG_user_db_json', user_db_json))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return udb, cfg

    def test_pre_n54_copy_is_written_once(self):
        """ R19B SOLL: a second run keeps the copy of the original user DB """
        import os
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, tmp)
        path = os.path.join(tmp, 'UserDB.json')
        with open(path, 'w') as f:
            f.write('original')
        for run in (1, 2):
            udb, cfg = self._db(dict(TASK), user_db_json=path)
            udb._apply_rights_task()
            udb.save_data.assert_called_once()
            with open(path, 'w') as f:
                f.write('after run {}'.format(run))
        with open(path + '.pre_n54') as f:
            self.assertEqual(f.read(), 'original')

    def test_task_runs_once(self):
        udb, cfg = self._db(TASK)
        udb._apply_rights_task()
        self.assertEqual(udb.db['MD1ABC'].rights, 'basic')
        udb.save_data.assert_called_once()
        cfg.set_global_rights.assert_called_once_with({'default_level': 'guest'})
        cfg.request_save.assert_called_once()         # background writer (R28 S1)
        task, report = udb._write_rights_report.call_args[0]
        self.assertEqual(report['frozen'], ['MD1ABC'])

    def test_report_file(self):
        import os
        import tempfile
        from UserDB import UserDBmain
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(UserDBmain, 'CFG_data_path', tmp):
            UserDBmain.UserDB._write_rights_report(TASK, dict(frozen=[], to_minimal=[], prp_to_admin=['MD1PRP'],
                                                              prp_dropped=[]))
            with open(os.path.join(tmp, 'rights_n54_report.txt'), encoding='utf-8') as f:
                text = f.read()
        self.assertIn("level 'admin'", text)
        self.assertIn('  MD1PRP', text)

    def test_unreadable_user_db_is_not_touched(self):
        udb, cfg = self._db(TASK, save_blocked=True)
        udb._apply_rights_task()
        self.assertIsNone(udb.db['MD1ABC'].rights)
        cfg.set_global_rights.assert_not_called()


if __name__ == '__main__':
    unittest.main()
