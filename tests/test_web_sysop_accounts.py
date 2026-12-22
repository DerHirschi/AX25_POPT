""" Gap audit R42 A3/A4 (KOORDINATION>WEB-15): the local sysop sets up, approves, limits, switches off and resets
BBS web accounts without SYS/WEBUSER - also when 'registration by radio' is off. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest import mock

from web import register, sysop_accounts
from web.auth import STATE_FULL, STATE_LIMITED, STATE_OFF, verify_web_password
from web.register import Registrations
from tests.test_web_register import PW, PW2, Clock, MemAccounts, Sec, fast_hash


class ListingAccounts(MemAccounts):
    def list_accounts(self):
        return [{'call': c, 'state': e.get('web_state'), 'pw_set': e.get('web_pw_set', ''),
                 'blocked': e.get('blocked', False)} for c, e in sorted(self.entries.items()) if e.get('web_state')]


class TestSysopCreate(unittest.TestCase):
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.sec = Sec()
        self.acc = ListingAccounts(MD2XYZ={'web_state': STATE_LIMITED, 'web_pw_hash': 'x'},
                                   MD3BAD={'web_state': '', 'blocked': True})
        self.notes, self.changed = [], []
        self.reg = Registrations(self.acc, self.sec, notify=lambda c, e, i: self.notes.append((c, e, i)),
                                 on_change=self.changed.append, clock=Clock(), enabled=False)

    def test_new_account_without_radio(self):
        """ A3: registration by radio off (enabled=False) - the sysop still sets one up """
        self.assertEqual(self.reg.sysop_create('md5new-7', PW, STATE_FULL, by='local'), '')
        entry = self.acc.entries['MD5NEW']
        self.assertEqual(entry['web_state'], STATE_FULL)
        self.assertTrue(verify_web_password(PW, entry['web_pw_hash']))
        self.assertEqual(self.sec.audits[-1][:2], ('web_sysop_create', 'MD5NEW'))
        self.assertEqual(self.sec.audits[-1][2]['new'], True)
        self.assertNotIn(PW, repr(self.sec.audits))                     # never the password
        self.assertEqual(self.notes[-1][:2], ('MD5NEW', 'web_activated'))
        self.assertEqual(self.changed, ['MD5NEW'])

    def test_new_password_keeps_nothing_old(self):
        self.assertEqual(self.reg.sysop_create('MD2XYZ', PW2, STATE_LIMITED), '')
        self.assertTrue(verify_web_password(PW2, self.acc.entries['MD2XYZ']['web_pw_hash']))
        self.assertEqual(self.notes[-1][:2], ('MD2XYZ', 'web_pw_reset'))
        self.assertEqual(self.changed, ['MD2XYZ'])                       # its web sessions end

    def test_refused(self):
        self.assertEqual(self.reg.sysop_create('kein call', PW), 'bad_call')
        self.assertEqual(self.reg.sysop_create('MD5NEW', 'kurz'), 'web_pw_short')
        self.assertEqual(self.reg.sysop_create('MD5NEW', 'xx-md5new-xx'), 'web_pw_call')
        self.assertEqual(self.reg.sysop_create('MD5NEW', PW, STATE_OFF), 'bad_state')
        self.assertEqual(self.reg.sysop_create('MD3BAD', PW), 'locked')              # block list
        self.assertNotIn('MD5NEW', self.acc.entries)

    def test_counter_check_set_state_never_creates(self):
        """ Gegenprobe: the only sysop way before (WEBUSER = sysop_set_state) cannot set up an account """
        self.assertFalse(self.reg.sysop_set_state('MD5NEW', STATE_FULL))
        self.assertNotIn('MD5NEW', self.acc.entries)


class TestModule(unittest.TestCase):
    """ web.sysop_accounts: the running BBS web's registrations, else a local one """
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.acc = ListingAccounts(MD2XYZ={'web_state': STATE_LIMITED, 'web_pw_hash': 'x'})
        self.reg = Registrations(self.acc, Sec(), clock=Clock())
        register.set_active(self.reg)
        self.addCleanup(register.set_active, None)

    def test_running(self):
        code = self.reg.start('MD1ABC', PW, True, '192.0.2.10')[2]
        self.assertTrue(code)
        view = sysop_accounts.overview()
        self.assertTrue(view['running'])
        self.assertEqual([a['call'] for a in view['accounts']], ['MD2XYZ'])
        self.assertEqual([o['call'] for o in view['open']], ['MD1ABC'])
        self.assertNotIn(code, repr(view))                               # never the code
        self.assertTrue(sysop_accounts.set_state('MD2XYZ', STATE_FULL))
        self.assertEqual(self.acc.entries['MD2XYZ']['web_state'], STATE_FULL)
        self.assertEqual(self.reg.security.audits[-1][2]['by'], 'local')
        self.assertFalse(sysop_accounts.set_state('MD2XYZ', 'admin'))
        self.assertTrue(sysop_accounts.cancel_open('MD1ABC'))
        self.assertEqual(sysop_accounts.create('MD1ABC', PW), '')
        self.assertEqual(self.acc.entries['MD1ABC']['web_state'], STATE_FULL)
        self.assertTrue(sysop_accounts.reset('MD2XYZ'))
        self.assertEqual(self.acc.entries['MD2XYZ']['web_state'], '')

    def test_without_running_bbs_web(self):
        register.set_active(None)
        local = Registrations(self.acc, Sec(), clock=Clock())
        with mock.patch.object(sysop_accounts, '_local', local):
            view = sysop_accounts.overview()
            self.assertFalse(view['running'])
            self.assertEqual(sysop_accounts.create('MD5NEW', PW, STATE_LIMITED), '')
        self.assertEqual(self.acc.entries['MD5NEW']['web_state'], STATE_LIMITED)

    def test_local_only(self):
        """ no CLI, remote or web module imports it (WEBUSER keeps register.get_active) """
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        users = []
        for top in ('cli', 'web', 'core', 'bbs', 'prp', 'ax25'):
            for folder, _dirs, files in os.walk(os.path.join(root, top)):
                for name in files:
                    if name.endswith('.py') and name != 'sysop_accounts.py':
                        with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as f:
                            if 'sysop_accounts' in f.read():
                                users.append(name)
        self.assertEqual(users, [])


if __name__ == '__main__':
    unittest.main()
