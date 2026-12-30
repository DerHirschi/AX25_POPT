"""
R68 (SECURITY>KOORDINATION-405 S6 and N169 KANN, DEV-Rechte): after the N169 migration PRP and SYS password are the
same password in two fields; removing one leaves the other.

  * console and rights tab say "the other password is still set"; when both are the same one (migrated) they name
    or offer the removal of both
  * secret_bytes takes H of the empty password as no PRP password
  * a PRP password removed since N169 never comes back by a downgrade and upgrade (an older PoPT drops
    prp_pw_sha256 on its save, the entry looks legacy again): UserDB.json.prp_keep keeps the base calls
  * an own PRP password set since N169 comes back after a downgrade and upgrade while the SYS password is unchanged
    (DEV-PRP F1); a SYS password changed by the older version wins, with a WARNING

Example values only: calls MD<n>xxx, invented passwords.
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

import hashlib
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB import prp_secret
from UserDB.rights_manager import PRPRightsManager

PW = 'Altes-Passwort-1'
OTHER = 'Anderes-Passwort-2'


def _hex(pw) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


def _manager(db):
    return PRPRightsManager(SimpleNamespace(userDB=db))


class TestPure(unittest.TestCase):
    def test_empty_hash_is_no_secret(self):
        self.assertEqual(prp_secret.EMPTY_H, _hex(''))
        self.assertIsNone(prp_secret.secret_bytes(prp_secret.EMPTY_H))
        self.assertIsNone(prp_secret.secret_bytes(prp_secret.EMPTY_H.upper()))
        self.assertEqual(prp_secret.secret_bytes(_hex(PW)), hashlib.sha256(PW.encode()).digest())

    def test_same_as_sys(self):
        same = SimpleNamespace(prp_pw_sha256=_hex(PW), auth_password=PW)
        apart = SimpleNamespace(prp_pw_sha256=_hex(OTHER), auth_password=PW)
        self.assertTrue(prp_secret.same_as_sys(same))
        self.assertFalse(prp_secret.same_as_sys(apart))
        self.assertFalse(prp_secret.same_as_sys(SimpleNamespace(prp_pw_sha256=None, auth_password=PW)))
        self.assertFalse(prp_secret.same_as_sys(SimpleNamespace(prp_pw_sha256=_hex(PW), auth_password=None)))
        self.assertFalse(prp_secret.same_as_sys(SimpleNamespace(prp_pw_sha256=_hex(''), auth_password='')))
        self.assertFalse(prp_secret.same_as_sys(None))

    def test_migrate_skips_revoked_base(self):
        db = {'MD1ABC': SimpleNamespace(auth_password=PW, prp_pw_sha256=None),
              'MD1ABC-7': SimpleNamespace(auth_password=PW, prp_pw_sha256=None),
              'MD2XYZ': SimpleNamespace(auth_password=PW, prp_pw_sha256=None)}
        done = prp_secret.migrate(db, only=set(db), revoked={'MD1ABC'})
        self.assertEqual(done, ['MD2XYZ'])
        self.assertIsNone(db['MD1ABC'].prp_pw_sha256)
        self.assertIsNone(db['MD1ABC-7'].prp_pw_sha256)


class _RealDb(unittest.TestCase):
    """ a real UserDB in a temporary data directory """

    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin
        self._mix = TmpDataDirMixin()
        self._mix.setUp()
        self.addCleanup(self._mix.tearDown)
        self.sec = mock.Mock()
        for target in ('core.security.get_security', 'core.console_rights._audit_fnc'):
            try:
                p = mock.patch(target, return_value=self.sec)
                p.start()
            except AttributeError:
                continue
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

    def _downgrade(self):
        """ what an older PoPT does on its save: prp_pw_sha256 is unknown to it and dropped """
        data = self._disk()
        for value in data.values():
            if isinstance(value, dict):
                value.pop('prp_pw_sha256', None)
        self._write(data)

    def _migrations(self):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('rights', 'prp_pw_migrated')]

    def _notices(self):
        return [c for c in self.sec.notice.call_args_list if c.args[:2] == ('userdb', 'prp_from_sys')]


class TestDowngradeUpgrade(_RealDb):
    def test_removed_prp_stays_removed_over_downgrade(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(PW))                 # N169 migration
        _manager(udb).clear_prp_password('MD2XYZ')
        udb.save_data()
        from UserDB.UserDBmain import CFG_prp_keep_json, load_prp_keep
        self.assertEqual(load_prp_keep()[0], {'MD2XYZ'})
        self.assertEqual(os.stat(CFG_prp_keep_json).st_mode & 0o777, 0o600)
        with open(CFG_prp_keep_json) as f:
            self.assertNotIn(PW, f.read())
        self._downgrade()
        self.sec.audit.reset_mock()
        with self.assertLogs('PoPT', level='WARNING') as cm:
            udb = self._load()
        self.assertIsNone(getattr(udb.db['MD2XYZ'], 'prp_pw_sha256', None))
        self.assertIsNone(_manager(udb).get_prp_secret('MD2XYZ'))
        self.assertEqual(udb.db['MD2XYZ'].auth_password, PW)                       # SYS stays
        self.assertEqual(self._migrations(), [])
        self.assertTrue(any('removed before' in line and 'MD2XYZ' in line for line in cm.output), cm.output)

    def test_set_again_leaves_the_list(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        rights = _manager(udb)
        rights.clear_prp_password('MD2XYZ')
        self.assertEqual(rights.set_prp_password('MD2XYZ', OTHER), '')
        from UserDB.UserDBmain import CFG_prp_keep_json, load_prp_keep
        self.assertEqual(load_prp_keep()[0], set())
        udb.save_data()
        self._downgrade()
        udb = self._load()
        # DEV-PRP F1: the own PRP password comes back (SYS unchanged), not H(SYS)
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(OTHER))

    def test_other_calls_still_migrated(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW},
                     'MD3ABC': {'call_str': 'MD3ABC', 'Call': 'MD3ABC', 'auth_password': OTHER}})
        udb = self._load()
        _manager(udb).clear_prp_password('MD2XYZ')
        udb.save_data()
        self._downgrade()
        udb = self._load()
        self.assertIsNone(getattr(udb.db['MD2XYZ'], 'prp_pw_sha256', None))
        self.assertEqual(udb.db['MD3ABC'].prp_pw_sha256, _hex(OTHER))

    def test_broken_list_warns(self):
        from UserDB.UserDBmain import CFG_prp_keep_json, load_prp_keep
        with open(CFG_prp_keep_json, 'w') as f:
            f.write('{broken')
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertEqual(load_prp_keep(), (set(), {}))
        self.assertTrue(any('not readable' in line for line in cm.output))

    def test_access_says_same(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        rights = _manager(udb)
        self.assertTrue(rights.prp_same_as_sys('MD2XYZ'))
        self.assertTrue(rights.prp_same_as_sys('MD2XYZ-7'))                        # the base call's
        self.assertEqual(rights.set_prp_password('MD2XYZ', OTHER), '')
        self.assertFalse(rights.prp_same_as_sys('MD2XYZ'))


class TestOwnPrpOverDowngradeF1(_RealDb):
    """ DEV-PRP F1 (PRP_MISCHBETRIEB_R67 §3): an own PRP password set in R67 survives an older PoPT in between """

    def _own(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        self.assertEqual(_manager(udb).set_prp_password('MD2XYZ', OTHER), '')
        udb.save_data()
        return udb

    def test_restored_with_sys_unchanged(self):
        self._own()
        from UserDB.UserDBmain import CFG_prp_keep_json, load_prp_keep
        self.assertEqual(load_prp_keep()[1], {'MD2XYZ': {'h': _hex(OTHER), 's': _hex(PW)}})
        self.assertEqual(os.stat(CFG_prp_keep_json).st_mode & 0o777, 0o600)
        with open(CFG_prp_keep_json) as f:
            text = f.read()
        self.assertNotIn(PW, text)
        self.assertNotIn(OTHER, text)
        self._downgrade()
        self.sec.audit.reset_mock()
        with self.assertLogs('PoPT', level='WARNING') as cm:
            udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(OTHER))
        self.assertEqual(udb.db['MD2XYZ'].auth_password, PW)
        self.assertEqual(self._disk()['MD2XYZ']['prp_pw_sha256'], _hex(OTHER))      # saved at once
        self.assertEqual(self._migrations(), [])
        self.assertTrue(any('own PRP password' in line and 'restored' in line for line in cm.output), cm.output)

    def test_sys_changed_in_old_version_wins(self):
        self._own()
        self._downgrade()
        data = self._disk()
        data['MD2XYZ']['auth_password'] = 'Neu-im-Alten-3'          # the older PoPT changed the one password
        self._write(data)
        with self.assertLogs('PoPT', level='WARNING') as cm:
            udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex('Neu-im-Alten-3'))
        self.assertTrue(any('was changed by an older PoPT' in line for line in cm.output), cm.output)
        from UserDB.UserDBmain import load_prp_keep
        self.assertEqual(load_prp_keep()[1], {})                     # now the same password: nothing kept
        notes = self._notices()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].kwargs['args'], {'call': 'MD2XYZ'})
        self.assertEqual(notes[0].kwargs['severity'], 'warn')
        self.assertNotIn('Neu-im-Alten-3', repr(notes[0]))

    def test_restored_no_notice(self):
        self._own()
        self._downgrade()
        self._load()
        self.assertEqual(self._notices(), [])

    def test_broken_file_notice_per_migrated_call(self):
        """ KOORDINATION: without a readable prp_keep an own PRP password may be lost - say it (info) """
        self._own()
        self._downgrade()
        from UserDB.UserDBmain import CFG_prp_keep_json
        with open(CFG_prp_keep_json, 'w') as f:
            f.write('{kaputt')
        with self.assertLogs('PoPT', level='WARNING'):
            udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(PW))
        notes = self._notices()
        self.assertEqual([n.kwargs['severity'] for n in notes], ['info'])

    def test_first_migration_no_notice(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        self._load()
        self.assertEqual(self._notices(), [])

    def test_notice_text_exists(self):
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        texts = STR_TABLE_RIGHTS['sec_ntc_udb_prp_from_sys']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertIn('{call}', text)

    def test_sys_change_in_r67_follows(self):
        udb = self._own()
        self.assertEqual(_manager(udb).set_sys_login_password('MD2XYZ', 'Neues-SYS-4'), '')
        udb.save_data()
        from UserDB.UserDBmain import load_prp_keep
        self.assertEqual(load_prp_keep()[1]['MD2XYZ']['s'], _hex('Neues-SYS-4'))
        self._downgrade()
        udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(OTHER))

    def test_sys_removed_in_r67_still_restored(self):
        udb = self._own()
        _manager(udb).clear_sys_login_password('MD2XYZ')
        udb.save_data()
        self._downgrade()
        udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(OTHER))
        self.assertFalse(udb.db['MD2XYZ'].auth_password)

    def test_own_set_before_this_file_is_picked_up_at_load(self):
        """ an entry with an own PRP password saved by a build without prp_keep: the next start keeps it """
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW,
                                'prp_pw_sha256': _hex(OTHER)}})
        self._load()
        from UserDB.UserDBmain import load_prp_keep
        self.assertIn('MD2XYZ', load_prp_keep()[1])
        self._downgrade()
        udb = self._load()
        self.assertEqual(udb.db['MD2XYZ'].prp_pw_sha256, _hex(OTHER))

    def test_same_password_not_kept(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        self._load()
        from UserDB.UserDBmain import CFG_prp_keep_json
        self.assertFalse(os.path.exists(CFG_prp_keep_json))

    def test_removed_after_own_stays_removed(self):
        udb = self._own()
        _manager(udb).clear_prp_password('MD2XYZ')
        udb.save_data()
        from UserDB.UserDBmain import load_prp_keep
        self.assertEqual(load_prp_keep(), ({'MD2XYZ'}, {}))
        self._downgrade()
        udb = self._load()
        self.assertIsNone(getattr(udb.db['MD2XYZ'], 'prp_pw_sha256', None))


class TestConsoleNote(_RealDb):
    def _clear(self, udb, target):
        from core import console_rights
        notes = []
        error = console_rights.clear_password('MD2XYZ', target, user_db=udb, notes=notes)
        self.assertEqual(error, '')
        return notes

    def test_clear_prp_migrated_names_both(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        notes = self._clear(udb, 'prp')
        self.assertEqual(len(notes), 1, notes)
        self.assertIn('SYS password of MD2XYZ is still set', notes[0])
        self.assertIn('--set-password MD2XYZ --for sys --clear', notes[0])
        self.assertNotIn(PW, notes[0])

    def test_clear_sys_migrated_names_both(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        notes = self._clear(udb, 'sys')
        self.assertIn('PRP password of MD2XYZ is still set', notes[-1])
        self.assertIn('--for prp --clear', notes[-1])

    def test_clear_prp_apart_says_still_set_only(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        self.assertEqual(_manager(udb).set_prp_password('MD2XYZ', OTHER), '')
        notes = self._clear(udb, 'prp')
        self.assertIn('SYS password of MD2XYZ is still set', notes[-1])
        self.assertNotIn('same password', notes[-1])

    def test_no_other_no_note(self):
        self._write({'MD2XYZ': {'call_str': 'MD2XYZ', 'Call': 'MD2XYZ', 'auth_password': PW}})
        udb = self._load()
        _manager(udb).clear_sys_login_password('MD2XYZ')
        udb.save_data()
        notes = self._clear(udb, 'prp')
        self.assertFalse([n for n in notes if 'still set' in n], notes)


class TestRightsTabOther(unittest.TestCase):
    """ the Tk-free rule and the dialog of the rights tab (stand-in without Tk) """

    def test_rule(self):
        from gui.UserDB.guiUserDB_rights import other_password_left as rule
        self.assertEqual(rule(sys_clear=True, prp_clear=False, sys_left=False, prp_left=True, same=True), ('ask', 'PRP'))
        self.assertEqual(rule(sys_clear=True, prp_clear=False, sys_left=False, prp_left=True, same=False),
                         ('info', 'PRP'))
        self.assertEqual(rule(sys_clear=False, prp_clear=True, sys_left=True, prp_left=False, same=True), ('ask', 'SYS'))
        self.assertEqual(rule(sys_clear=False, prp_clear=True, sys_left=True, prp_left=False, same=False),
                         ('info', 'SYS'))
        self.assertIsNone(rule(sys_clear=True, prp_clear=True, sys_left=False, prp_left=False, same=True))
        self.assertIsNone(rule(sys_clear=True, prp_clear=False, sys_left=False, prp_left=False, same=False))
        self.assertIsNone(rule(sys_clear=False, prp_clear=False, sys_left=True, prp_left=True, same=True))

    def _tab(self, loaded_pw, prp_set, same, prp_remove=False):
        from gui.UserDB import guiUserDB_rights as mod
        calls = []
        facade = SimpleNamespace(call=lambda name, done, **kw: calls.append((name, kw)))
        tab = SimpleNamespace(_current_entry=SimpleNamespace(call_str='MD2XYZ'), _pw_var=mock.Mock(),
                              _prp_new_var=mock.Mock(get=lambda: ''), _prp_remove=prp_remove,
                              _loaded_pw=loaded_pw, _prp_loaded_set=prp_set, _prp_same_sys=same,
                              _getTabStr=lambda key: key + ' {}', winfo_exists=lambda: True,
                              _user_db_gui=SimpleNamespace(user_db=facade),
                              _check_other_password=None)
        tab._check_other_password = lambda pw, new: mod.GUI_PRP_Rights._check_other_password(tab, pw, new)
        return mod, tab, calls

    def test_empty_sys_migrated_yes_removes_both(self):
        mod, tab, calls = self._tab(PW, prp_set=True, same=True)
        tab._pw_var.get.return_value = ''
        with mock.patch.object(mod.messagebox, 'askyesno', return_value=True) as ask, \
                mock.patch.object(mod.messagebox, 'showinfo') as info:
            mod.GUI_PRP_Rights._save_password(tab)
        ask.assert_called_once()
        info.assert_not_called()
        self.assertEqual(sorted(name for name, _kw in calls), ['prp_password_set', 'sys_password_set'])
        self.assertTrue(all(kw['password'] == '' for _n, kw in calls))

    def test_empty_sys_migrated_no_keeps_prp(self):
        mod, tab, calls = self._tab(PW, prp_set=True, same=True)
        tab._pw_var.get.return_value = ''
        with mock.patch.object(mod.messagebox, 'askyesno', return_value=False), \
                mock.patch.object(mod.messagebox, 'showinfo'):
            mod.GUI_PRP_Rights._save_password(tab)
        self.assertEqual([name for name, _kw in calls], ['sys_password_set'])

    def test_remove_prp_apart_says_sys_left(self):
        mod, tab, calls = self._tab(PW, prp_set=True, same=False, prp_remove=True)
        tab._pw_var.get.return_value = PW
        with mock.patch.object(mod.messagebox, 'askyesno') as ask, \
                mock.patch.object(mod.messagebox, 'showinfo') as info:
            mod.GUI_PRP_Rights._save_password(tab)
        ask.assert_not_called()
        info.assert_called_once()
        self.assertIn('rights_pw_other_set', info.call_args[0][1])
        self.assertEqual([name for name, _kw in calls], ['prp_password_set'])

    def test_remove_prp_migrated_yes_removes_sys_too(self):
        mod, tab, calls = self._tab(PW, prp_set=True, same=True, prp_remove=True)
        tab._pw_var.get.return_value = PW
        with mock.patch.object(mod.messagebox, 'askyesno', return_value=True):
            mod.GUI_PRP_Rights._save_password(tab)
        self.assertEqual(sorted(name for name, _kw in calls), ['prp_password_set', 'sys_password_set'])
        tab._pw_var.set.assert_called_with('')

    def test_texts_in_every_language(self):
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        for key in ('rights_pw_other_set', 'rights_pw_both_ask'):
            texts = STR_TABLE_RIGHTS[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all('{}' in t for t in texts), key)


if __name__ == '__main__':
    unittest.main()
