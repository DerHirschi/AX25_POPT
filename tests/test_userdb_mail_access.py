import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-68: User-DB fields mail_access / mail_pw for the POP3 server (doc/protokolle/bbs_pop3.md
6.8, 6.9, 6.16). Only a PBKDF2 hash, never plain; local only (no export, sync, WP, copy); revocation saved at once
with listeners; audit without value; old DB: no mail access. Calls invented (MD<n>xxx), temp data dir. """
import json
import threading
import time
import unittest
from unittest import mock

import UserDB.UserDBmain  # noqa: F401
import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* area
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import LocalClient
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryRefused, QUERIES
from test_ui_port_s2_facade import fake_core

PW = 'Mail-Probe-77'
PW2 = 'Mail-Probe-88'


def _db():
    from UserDB.UserDBmain import UserDB
    db = UserDB()
    db.get_entry('MD1ABC', add_new=True).Name = 'Ann'
    return db


class _Listener:
    """ a mail server: on_revoked(fn) for the test, removed again """
    def __init__(self, test):
        from UserDB.mail_access import on_revoked, remove_revoked
        self.calls = []
        on_revoked(self)
        test.addCleanup(remove_revoked, self)

    def __call__(self, call):
        self.calls.append(call)


class TestFields(TmpDataDirMixin, unittest.TestCase):
    def test_defaults_and_old_db(self):
        """ 7: an old DB without the fields means "no mail access" for everybody """
        from UserDB.UserDBmain import Client
        from UserDB.mail_access import mail_state, check_mail_login
        self.assertEqual((Client.mail_access, Client.mail_pw, Client.mail_pw_set), (False, '', ''))
        with open('data/UserDB.json', 'w') as file:
            json.dump({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'Name': 'Ann'}}, file)
        from UserDB.UserDBmain import UserDB
        db = UserDB()
        self.assertEqual(mail_state(db, 'MD1ABC'), {'access': False, 'pw_set': False, 'pw_date': ''})
        self.assertFalse(check_mail_login(db, 'MD1ABC', PW))

    def test_saved_and_loaded_hash_only(self):
        from UserDB.mail_access import set_mail_pw, set_mail_access, check_mail_login
        from ax25.ax25_ports.telnet.telnet_auth import parse_hash, DEFAULT_ITERATIONS, SALT_LEN
        db = _db()
        self.assertEqual(set_mail_pw(db, 'md1abc-7', PW, date_str='25.12.26'), '')
        self.assertEqual(set_mail_access(db, 'MD1ABC', True), '')
        ent = db.get_entry('MD1ABC', add_new=False)
        iterations, salt, _digest = parse_hash(ent.mail_pw)
        self.assertEqual((iterations, len(salt)), (DEFAULT_ITERATIONS, SALT_LEN))      # as the telnet password
        self.assertNotIn(PW, ent.mail_pw)
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            text = file.read()
        self.assertNotIn(PW, text)
        from UserDB.UserDBmain import UserDB
        db2 = UserDB()
        self.assertTrue(check_mail_login(db2, 'MD1ABC', PW))
        self.assertTrue(check_mail_login(db2, 'MD1ABC-3', PW))              # the base call's password

    def test_local_only_never_leaves(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        from UserDB import userdb_meta
        from UserDB.mail_access import set_mail_pw, set_mail_access
        for field in ('mail_access', 'mail_pw', 'mail_pw_set'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertNotIn(field, [v[0] for v in userdb_meta.FIELDS.values()])
        db = _db()
        set_mail_pw(db, 'MD1ABC', PW)
        set_mail_access(db, 'MD1ABC', True)
        ent = db.get_entry('MD1ABC', add_new=False)
        for out in (db.public_info('MD1ABC'), db.sysop_info('MD1ABC'), db.export_changes(0, 100)):
            self.assertNotIn('mail', repr(out))
            self.assertNotIn(ent.mail_pw.split('$')[-1], repr(out))
        other = db.get_entry('MD2XYZ', add_new=True)
        db.update_var_fm_dbentry(fm_key='MD1ABC', to_key='MD2XYZ')
        self.assertEqual((other.mail_access, other.mail_pw), (False, ''))
        self.assertIn('mail_pw', db.not_public_vars)


class TestRules(TmpDataDirMixin, unittest.TestCase):
    def test_password_rules(self):
        from UserDB.mail_access import set_mail_pw
        db = _db()
        for bad, key in (('', 'mail_pw_empty'), ('1234567', 'mail_pw_short'), ('x' * 65, 'mail_pw_long'),
                         ('abc\r\ndefgh', 'mail_pw_ctrl'), (' abcdefgh', 'mail_pw_space'), (None, 'mail_pw_empty')):
            self.assertEqual(set_mail_pw(db, 'MD1ABC', bad), key, repr(bad))
        self.assertEqual(db.get_entry('MD1ABC', add_new=False).mail_pw, '')
        self.assertEqual(set_mail_pw(db, 'MD1ABC', '12345678'), '')
        self.assertEqual(set_mail_pw(db, 'MD1ABC', 'x' * 64), '')

    def test_login_check(self):
        from UserDB.mail_access import set_mail_pw, set_mail_access, check_mail_login
        db = _db()
        set_mail_pw(db, 'MD1ABC', PW)
        self.assertFalse(check_mail_login(db, 'MD1ABC', PW))                # password, but access off
        set_mail_access(db, 'MD1ABC', True)
        self.assertTrue(check_mail_login(db, 'MD1ABC', PW))
        self.assertFalse(check_mail_login(db, 'MD1ABC', PW2))
        self.assertFalse(check_mail_login(db, 'MD1ABC', None))
        self.assertFalse(check_mail_login(db, 'MD9ZZZ', PW))
        self.assertNotIn('MD9ZZZ', db.db)                                    # a check never makes an entry
        with mock.patch('UserDB.rights_manager.is_blocked', return_value=True):
            self.assertFalse(check_mail_login(db, 'MD1ABC', PW))
        with mock.patch('UserDB.rights_manager.is_blocked', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(check_mail_login(db, 'MD1ABC', PW))

    def test_access_off_without_entry_makes_none(self):
        from UserDB.mail_access import set_mail_access, clear_mail_pw
        db = _db()
        self.assertEqual(set_mail_access(db, 'MD9ZZZ', False), '')
        self.assertFalse(clear_mail_pw(db, 'MD9ZZZ'))
        self.assertNotIn('MD9ZZZ', db.db)


class TestRevocation(TmpDataDirMixin, unittest.TestCase):
    """ 6.16: access off, password replaced or removed - saved at once and an event; a grant goes save_soon """

    def setUp(self):
        super().setUp()
        self.db = _db()
        self.ev = _Listener(self)
        self.save = mock.patch.object(self.db, 'save_data').start()
        self.soon = mock.patch('UserDB.rights_manager.save_soon').start()
        self.addCleanup(mock.patch.stopall)

    def revoked(self):
        return self.ev.calls

    def test_grants_are_not_revocations(self):
        from UserDB.mail_access import set_mail_pw, set_mail_access
        set_mail_pw(self.db, 'MD1ABC', PW)
        set_mail_access(self.db, 'MD1ABC', True)
        set_mail_access(self.db, 'MD1ABC', True)            # no change
        self.assertEqual((self.save.call_count, self.soon.call_count, self.revoked()), (0, 2, []))

    def test_each_revocation(self):
        from UserDB.mail_access import set_mail_pw, set_mail_access, clear_mail_pw
        set_mail_pw(self.db, 'MD1ABC', PW)
        set_mail_access(self.db, 'MD1ABC-5', True)
        set_mail_access(self.db, 'MD1ABC-5', False)
        self.assertEqual((self.save.call_count, self.revoked()), (1, ['MD1ABC']))
        set_mail_pw(self.db, 'MD1ABC', PW2)                 # replaced
        self.assertEqual((self.save.call_count, self.revoked()), (2, ['MD1ABC'] * 2))
        self.assertTrue(clear_mail_pw(self.db, 'MD1ABC'))
        self.assertEqual((self.save.call_count, self.revoked()), (3, ['MD1ABC'] * 3))
        ent = self.db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.mail_pw, ent.mail_pw_set), ('', ''))

    def test_broken_listener_keeps_the_save_and_the_others(self):
        from UserDB.mail_access import set_mail_access, on_revoked, remove_revoked
        set_mail_access(self.db, 'MD1ABC', True)
        broken = mock.Mock(side_effect=RuntimeError('server gone'))
        on_revoked(broken)
        self.addCleanup(remove_revoked, broken)
        with self.assertLogs('PoPT', 'WARNING'):
            set_mail_access(self.db, 'MD1ABC', False)
        self.assertEqual((self.save.call_count, self.revoked()), (1, ['MD1ABC']))
        remove_revoked(broken)
        remove_revoked(self.ev)
        set_mail_access(self.db, 'MD1ABC', True)
        set_mail_access(self.db, 'MD1ABC', False)
        self.assertEqual(self.revoked(), ['MD1ABC'])                       # removed: not called again

    def test_notify_blocked(self):
        """ SECURITY>KOORDINATION-278 K2: a block reaches the listeners with the base call; saves nothing """
        from UserDB.mail_access import notify_blocked, on_revoked, remove_revoked
        broken = mock.Mock(side_effect=RuntimeError('server gone'))
        on_revoked(broken)
        self.addCleanup(remove_revoked, broken)
        with mock.patch('UserDB.mail_access.log_throttled') as warn:       # throttled: patched, not assertLogs
            notify_blocked('md1abc-7')
            notify_blocked('')
        self.assertEqual((self.save.call_count, self.revoked(), broken.call_count, warn.call_count),
                         (0, ['MD1ABC'], 1, 1))

    def test_audit_without_value(self):
        from UserDB.mail_access import set_mail_pw, set_mail_access, clear_mail_pw
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            set_mail_pw(self.db, 'MD1ABC', PW, by='gui')
            set_mail_access(self.db, 'MD1ABC', True, by='gui')
            set_mail_access(self.db, 'MD1ABC', False, by='console')
            clear_mail_pw(self.db, 'MD1ABC', by='gui')
            set_mail_pw(self.db, 'MD1ABC', 'kurz', by='gui')                # refused: no audit
        actions = [c.args[:2] for c in sec.audit.call_args_list]
        self.assertEqual(actions, [('pop3', 'mail_pw_set'), ('pop3', 'mail_access_set'),
                                   ('pop3', 'mail_access_clear'), ('pop3', 'mail_pw_clear')])
        for c in sec.audit.call_args_list:
            self.assertEqual(c.kwargs['user'], 'MD1ABC')
            self.assertNotIn(PW, repr(c))
            self.assertNotIn('pbkdf2', repr(c).lower())


class TestFacade(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.core = fake_core()
        self.db = _db()
        self.core.get_userDB = lambda: self.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.op = LocalClient(self.core, role='operator')
        self.got = []
        self.admin.subscribe(lambda kind, fields: self.got.append((kind, fields)), kinds={'job_done'})
        self.server = _Listener(self)                  # a mail server in the core

    def run_job(self, ask, name, /, **args):
        job = getattr(self.admin, ask)(name, **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail(f'{name}: no job_done')

    def test_registered(self):
        from core.ui_port.commands import COMMANDS
        for name in ('userdb.mail_access_set', 'userdb.mail_pw_set', 'userdb.mail_pw_clear'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)
        self.assertEqual((QUERIES['userdb.mail_state'].role, QUERIES['userdb.mail_state'].local_only),
                         ('admin', True))
        self.assertTrue(COMMANDS['userdb.mail_pw_set'].slow)
        # SECURITY>KOORDINATION-278 K3: no password oracle in the facade (the mail servers check in the core)
        self.assertNotIn('userdb.mail_check', QUERIES)
        self.assertNotIn('userdb.mail_check', COMMANDS)
        with self.assertRaises(QueryRefused):
            self.op.query('userdb.mail_state', call='MD1ABC')
        with self.assertRaises(CommandRefused):
            self.op.call('userdb.mail_access_set', call='MD1ABC', on=True)

    def test_set_check_revoke_through_the_facade(self):
        done = self.run_job('call', 'userdb.mail_pw_set', call='MD1ABC', password=PW)
        self.assertTrue(done['ok'], done)
        self.assertTrue(self.run_job('call', 'userdb.mail_access_set', call='MD1ABC', on=True)['ok'])
        state = self.admin.query('userdb.mail_state', call='md1abc')
        self.assertEqual((state['access'], state['pw_set']), (True, True))
        self.assertNotIn('pbkdf2', repr(state).lower())
        from UserDB.mail_access import check_mail_login
        self.assertTrue(check_mail_login(self.db, 'MD1ABC', PW))
        self.assertFalse(check_mail_login(self.db, 'MD1ABC', PW2))
        short = self.run_job('call', 'userdb.mail_pw_set', call='MD1ABC', password='kurz')
        self.assertEqual((short['ok'], short['error']), (False, 'mail_pw_short'))
        with mock.patch.object(self.db, 'save_data') as save:
            self.assertTrue(self.run_job('call', 'userdb.mail_access_set', call='MD1ABC', on=False)['ok'])
            self.assertTrue(self.run_job('call', 'userdb.mail_pw_clear', call='MD1ABC')['ok'])
        self.assertEqual(save.call_count, 2)
        self.assertEqual(self.server.calls, ['MD1ABC', 'MD1ABC'])
        self.assertEqual(self.admin.query('userdb.mail_state', call='MD1ABC'),
                         {'access': False, 'pw_set': False, 'pw_date': ''})
        for _kind, fields in self.got:
            self.assertNotIn(PW, repr(fields))

    def test_block_in_the_rights_tab_ends_the_sessions(self):
        """ K2: userdb.entry_set with blocked (the rights tab) saves, then calls the listeners once """
        order = []
        self.server.calls = order
        with mock.patch.object(self.db, 'save_data', side_effect=lambda *a, **k: order.append('save')):
            self.assertTrue(self.run_job('call', 'userdb.entry_set', call='MD1ABC', fields={'blocked': True})['ok'])
            self.assertEqual(order, ['save', 'MD1ABC'])
            self.assertTrue(self.run_job('call', 'userdb.entry_set', call='MD1ABC', fields={'blocked': True})['ok'])
            self.assertTrue(self.run_job('call', 'userdb.entry_set', call='MD1ABC', fields={'blocked': False})['ok'])
            self.assertTrue(self.run_job('call', 'userdb.entry_set', call='MD1ABC', fields={'Name': 'Bo'})['ok'])
        self.assertEqual(order, ['save', 'MD1ABC'])          # already blocked, unblocked, other field: none


if __name__ == '__main__':
    unittest.main()
