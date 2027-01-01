"""SECURITY>KOORDINATION-255 (review of the User-DB facade, attack tests of DEV-Security R54, taken over):
userdb.entry_set keeps the window's rules - M1 bbs_pw without line breaks, bounded, known type; M2 rights only known
levels or well-formed custom rights, audited; S1 ranges and lists; S2 no control characters in one line fields;
S3 a change that takes access away is saved at once; S4 entry_delete checks every call. No password in a log line
or job_done. Calls invented (MD<n>xxx), addresses RFC 5737."""
import logging
import unittest
from unittest import mock

import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* commands (module run of suite.sh too)
from test_userdb_ui_port import TestUserDbWindow


class Hunt(TestUserDbWindow):
    def ok(self, **fields):
        return self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC', fields=fields)['ok']

    def ent(self):
        return self.db.get_entry('MD1ABC', add_new=False)

    # ------------------------------------------------------------ M1
    def test_bbs_pw_no_line_break(self):
        """ the forward login sends bbs_pw to the partner: CR/LF would add a line there; the window strips them """
        self.assertTrue(self.ok(bbs_pw='abc\rSP MD9XXX\r', bbs_pw_type='MD5'))
        self.assertEqual(self.ent().bbs_pw, 'abcSP MD9XXX')

    def test_bbs_pw_length_bounded(self):
        from cli.cli_main.login_pw import USER_PW_MAX
        self.assertTrue(self.ok(bbs_pw='x' * 100000, bbs_pw_type='MD5'))
        self.assertEqual(len(self.ent().bbs_pw), USER_PW_MAX)             # cut as the window does

    def test_bbs_pw_type_known(self):
        self.assertFalse(self.ok(bbs_pw='secret12', bbs_pw_type='ROOT'))
        self.assertNotEqual(self.ent().bbs_pw_type, 'ROOT')
        self.assertTrue(self.ok(bbs_pw='secret12', bbs_pw_type='md5'))
        self.assertEqual(self.ent().bbs_pw_type, 'MD5')
        self.assertTrue(self.ok(bbs_pw=''))                                 # removed: type OFF (A PW OFF)
        self.assertEqual((self.ent().bbs_pw, self.ent().bbs_pw_type), ('', 'OFF'))

    def test_sys_pw_type_known(self):
        self.assertFalse(self.ok(sys_pw_type='ROOT'))
        self.assertTrue(self.ok(sys_pw_type='MD5'))

    # ------------------------------------------------------------ M2
    def test_rights_level_unknown_refused(self):
        self.assertFalse(self.ok(rights='superuser'))
        self.assertIsNone(getattr(self.ent(), 'rights', None))

    def test_rights_custom_garbage_refused(self):
        for rights in ({'no_login': ['*'], 'with_login': 'all', 'evil': 1}, {'no_login': ['QUIT\r']},
                       {'with_login': ['x' * 41]}, {'no_login': 'QUIT'}, {'cli_rights': True}):
            with self.subTest(rights):
                self.assertFalse(self.ok(rights=rights))

    def test_rights_known_stored_and_audited(self):
        from UserDB.rights_manager import known_rights_levels
        level = known_rights_levels()[0]
        custom = {'no_login': ['QUIT', 'bbs_hold_release'], 'with_login': ['all'], 'cli_rights': 2}
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.assertTrue(self.ok(rights=level))
            self.assertTrue(self.ok(rights=custom))
            self.assertTrue(self.ok(rights=None))
        self.assertIsNone(self.ent().rights)
        self.assertEqual([c.args for c in sec.audit.call_args_list], [('rights', 'level_set')] * 3)
        self.assertEqual([(c.kwargs['old'], c.kwargs['level']) for c in sec.audit.call_args_list],
                         [('-', level), (level, 'custom'), ('custom', '-')])

    # ------------------------------------------------------------ S1, S2
    def test_numbers_in_range(self):
        for fields in ({'pac_len': -5}, {'pac_len': 10 ** 9}, {'max_pac': 99}, {'max_pac': 8}, {'Language': -1}):
            with self.subTest(fields):
                self.assertFalse(self.ok(**fields))
        # 0 = the port's value (the window offers it; ax25Connection takes only values != 0)
        self.assertTrue(self.ok(pac_len=0, max_pac=0))
        self.assertTrue(self.ok(pac_len=256, max_pac=7, Language=1))

    def test_lists_of_the_window(self):
        for fields in ({'TYP': 'ROOT'}, {'Encoding': 'EBCDIC'}, {'Sysop_Call': 'MD1 ABC'},
                       {'AXIP': ['192.0.2.7;rm', 10093]}):
            with self.subTest(fields):
                self.assertFalse(self.ok(**fields))
        self.assertTrue(self.ok(TYP='NODE', Sysop_Call='md3ops', AXIP=[' 192.0.2.7 ', 10093]))
        self.assertEqual((self.ent().TYP, self.ent().Sysop_Call, self.ent().AXIP),
                         ('NODE', 'MD3OPS', ('192.0.2.7', 10093)))

    def test_one_line_fields_without_control_chars(self):
        self.assertTrue(self.ok(Name='Ann\r\x1b[2JMD9XXX', QTH='Bonn\n\x00', Info='Zeile 1\r\nZeile 2'))
        self.assertEqual((self.ent().Name, self.ent().QTH), ('Ann[2JMD9XXX', 'Bonn'))
        self.assertEqual(self.ent().Info, 'Zeile 1\r\nZeile 2')               # several lines stay

    # ------------------------------------------------------------ S3, S4
    def test_revoke_saved_at_once(self):
        ent = self.ent()
        ent.sys_pw = 'Alt-Passwort-1'
        for fields in ({'blocked': True}, {'sys_pw': ''}, {'rights': 'basic'}):
            with self.subTest(fields), mock.patch.object(self.db, 'save_data') as save:
                self.assertTrue(self.ok(**fields))
                save.assert_called_once_with()
        with mock.patch.object(self.db, 'save_data') as save:
            self.assertTrue(self.ok(Name='Bob', blocked=False))               # unblock: the window's save
            save.assert_not_called()

    def test_blocked_audited(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.assertTrue(self.ok(blocked=True))
            self.assertTrue(self.ok(blocked=True))                             # unchanged: nothing
            self.assertTrue(self.ok(blocked=False))
        self.assertEqual([(c.args, c.kwargs) for c in sec.audit.call_args_list],
                         [(('rights', 'blocked_set'), {'call': 'MD1ABC', 'by': 'gui'}),
                          (('rights', 'blocked_clear'), {'call': 'MD1ABC', 'by': 'gui'})])

    def test_own_call_never_blocked(self):
        """ E12.58, handbook: an own call is never blocked - also SSID entries of it; refused before any change or
            audit (like --block and rights.block_list_set); unblocking and other calls stay possible """
        from cfg.popt_config import POPT_CFG
        for call in ('MD1ABC-2', 'MD7OWN'):
            self.db.get_entry(call, add_new=True)
        sec = mock.Mock()
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD1ABC-3', 'MD7OWN']), \
                mock.patch('core.security.get_security', return_value=sec):
            for call in ('MD1ABC', 'MD1ABC-2', 'MD7OWN'):
                with self.subTest(call):
                    res = self.run_job(self.admin, 'userdb.entry_set', call=call, fields={'blocked': True, 'Name': 'X'})
                    self.assertFalse(res['ok'])
                    self.assertIn('userdb_own_call_block', str(res.get('error')))      # a code (E12.58 GUI)
                    ent = self.db.get_entry(call, add_new=False)
                    self.assertFalse(getattr(ent, 'blocked', False))
                    self.assertNotEqual(ent.Name, 'X')                      # nothing of the change stored
            self.ent().blocked = True                                       # an old block: may be cleared
            self.assertTrue(self.ok(blocked=False))
            self.assertFalse(self.ent().blocked)
            self.assertTrue(self.ok(Name='Bob'))                            # other fields of an own call: fine
        self.assertEqual([c.args for c in sec.audit.call_args_list], [('rights', 'blocked_clear')])
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD7OWN']):
            self.assertTrue(self.ok(blocked=True))                          # not an own call
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.run_job(self.admin, 'userdb.entry_set', call='MD7OWN',
                                          fields={'blocked': True})['ok'])  # fail closed

    def test_access_says_own_call(self):
        """ E12.58 follow-up: userdb.access own_call - the rights tab greys 'blocked' out; fail closed """
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD1ABC-3']):
            self.assertIs(self.admin.query('userdb.access', call='MD1ABC')['own_call'], True)
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD7OWN']):
            self.assertIs(self.admin.query('userdb.access', call='MD1ABC')['own_call'], False)
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertIs(self.admin.query('userdb.access', call='MD1ABC')['own_call'], True)

    def test_delete_admin_only(self):
        """ KOORDINATION (128): deleting is not undone - admin only """
        from core.ui_port import CommandRefused
        with self.assertRaises(CommandRefused):
            self.op.call('userdb.entry_delete', calls=['MD2XYZ'])
        self.assertIn('MD2XYZ', self.db.db)

    def test_delete_checks_every_call(self):
        done = self.run_job(self.admin, 'userdb.entry_delete', calls=['MD2XYZ', 'MD1 ABC'])
        self.assertFalse(done['ok'])
        self.assertIn('MD2XYZ', self.db.db)                                    # nothing deleted
        self.assertTrue(self.run_job(self.admin, 'userdb.entry_delete', calls=['md2xyz'])['ok'])
        self.assertNotIn('MD2XYZ', self.db.db)

    # ------------------------------------------------------------ leaks
    def test_no_password_in_log_or_job_done(self):
        """ KOORDINATION (128): a password never shows in a log line, an event (any kind, also the audit and
            job names), a job_done / JobFailed text or an answer; the leak scan finds nothing in the events """
        from core.ui_port.leaks import find_secrets
        events = []
        self.core.ui_events.subscribe(lambda kind, fields: events.append((kind, dict(fields))), name='leak_watch')
        audit = mock.Mock()
        with self.assertLogs(level=logging.DEBUG) as cm, mock.patch('core.security.get_security', return_value=audit):
            logging.getLogger().debug('x')
            done = self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                                fields={'sys_pw': 'GEHEIMxyz1', 'bbs_pw': 'GEHEIMxyz2', 'pac_len': 'x'})
            done2 = self.run_job(self.admin, 'userdb.prp_password_set', call='MD1ABC', password='GEHEIMxyz3')
            done3 = self.run_job(self.admin, 'userdb.prp_password_set', call='MD1ABC', password='GEHEIM')
            done4 = self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                                 fields={'bbs_pw': 'GEHEIMxyz4', 'bbs_pw_type': 'ROOT'})
            done5 = self.run_job(self.admin, 'userdb.telnet_access_set', call='MD1ABC', mode='password',
                                 password='GEHEIMxyz5')
            done6 = self.run_job(self.admin, 'userdb.sysweb_access_set', call='MD1ABC', role='admin',
                                 password='GEHEIM')
            answer = self.admin.query('userdb.entry', call='MD1ABC')
            access = self.admin.query('userdb.access', call='MD1ABC')
            self.core.ui_events.drain_owned()
        seen = (repr([done, done2, done3, done4, done5, done6, answer, access['telnet'], access['sysweb']])
                + '\n'.join(cm.output) + repr(events) + repr(audit.mock_calls))
        self.assertNotIn('GEHEIM', seen)
        self.assertEqual([d['ok'] for d in (done2, done3, done5, done6)], [True, False, True, False])   # short: refused
        self.assertEqual(find_secrets([f for _k, f in events]), [])
        self.assertTrue(events)


del TestUserDbWindow        # run its tests once, in their own module

if __name__ == '__main__':
    unittest.main()
