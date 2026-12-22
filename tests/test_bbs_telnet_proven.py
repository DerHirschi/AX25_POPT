"""Review R19d NIT 1: the first BBS password needs a call proven by the Telnet login. The login mode of
THAT login counts: a later switch of the UserDB entry to 'password' proves nothing for a session that
came in by call only. Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

import test_bbs_user_login as tul
from test_bbs_user_login import proven


class TelnetProven(unittest.TestCase):
    box = tul.TestAlter.box
    alter = tul.TestAlter.alter

    def test_switch_to_password_during_the_session_proves_nothing(self):
        c, _ = self.box(entries={'MD3USR': proven(telnet_access='call')})
        c._tn_proven = None
        self.assertFalse(c._telnet_call_proven())                   # asked once: frozen
        self.db.entries['MD3USR'].telnet_access = 'password'        # sysop switches meanwhile
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, '')

    def test_s0_again_after_the_bbs_login_keeps_it(self):
        """ Review P19R S3: _s0 runs again after a successful BBS login. """
        c, _ = self.box(entries={'MD3USR': proven(telnet_access='call')})
        c._tn_proven = None
        self.assertFalse(c._telnet_call_proven())                   # first _s0 of the session
        self.db.entries['MD3USR'].telnet_access = 'password'
        try:
            c._s0()                                                 # second _s0 (after the login)
        except Exception:
            pass                                                    # the fake BBS may stop it later
        self.assertFalse(c._tn_proven)
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))

    def test_login_mode_of_the_telnet_connection_counts(self):
        c, _ = self.box()                                           # entry says 'password' today
        c._connection.telnet_login_mode = 'call'                    # noted by the Telnet port at login
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))
        c, _ = self.box()
        c._connection.telnet_login_mode = 'password'
        self.assertNotIn('First password only', self.alter(c, 'PW k3x9qZt7'))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'k3x9qZt7')



class RealTelnetLogin(unittest.TestCase):
    """ Review P19R S2 (with DEV-Telnet 2e4ac5c6): the real TelnetPort notes the mode of THIS login on the
        connection; the BOX CLI on that connection proves the call only for a password login. """
    import test_telnet_port as _ttp
    setUp = _ttp.TestTelnetPort.setUp
    run_port = _ttp.TestTelnetPort.run_port
    login = _ttp.TestTelnetPort.login
    PORT_ID = _ttp.TestTelnetPort.PORT_ID

    def password_entry(self):
        """ Before the login, as in real life (a password login needs the entry): while the call is reserved on
            the Telnet port the UserDB creates no entry for it, get_entry(add_new=True) gives a volatile object
            that is never stored (SECURITY>TELNET-10 SOLL-1, UserDB f2d0e5fc). """
        from ax25.ax25_ports.telnet import telnet_auth
        entry = self.port.popt_handler.userDB.get_entry(self._ttp.USER, add_new=True)
        telnet_auth.set_access(entry, telnet_auth.TN_ACCESS_PASSWORD)      # the entry says 'password' today
        entry.telnet_pw_hash = 'pbkdf2$x'
        entry.blocked = False
        return entry

    def box_on(self, conn):
        from cli_fake import make_cli
        db = self.port.popt_handler.userDB
        c, _ = make_cli('BOX', call=self._ttp.USER)
        c._connection = conn
        c._to_call = self._ttp.USER
        c._user_db = db
        return c

    def conn(self):
        return self.port.connections[f'{self._ttp.USER}:{self._ttp.NODE}']

    def test_call_login_proves_nothing(self):
        self.password_entry()
        self.login(mode='call')
        c = self.box_on(self.conn())
        self.assertEqual(c._origin_kind(), 'TELNET')
        self.assertFalse(c._telnet_call_proven_now())

    def test_password_login_proves_the_call(self):
        self.password_entry()
        self.login(mode='password')
        c = self.box_on(self.conn())
        self.assertTrue(c._telnet_call_proven_now())

    def test_volatile_entry_proves_nothing(self):
        """ SOLL-1 hardening (DEV-BBS review): the call is reserved on the Telnet port and has no stored entry, so the
            UserDB hands out a volatile object only. Even with 'password' written on that object and a password
            login mode on the connection, nothing is proven: the volatile object is never stored, so the check finds
            no entry. """
        self.login(mode='password')
        entry = self.password_entry()                      # after the login: lands on the volatile object
        self.assertTrue(getattr(entry, 'volatile', False))
        self.assertIsNone(self.port.popt_handler.userDB.get_entry(self._ttp.USER, add_new=False))   # nothing stored
        c = self.box_on(self.conn())
        self.assertFalse(c._telnet_call_proven_now())


if __name__ == '__main__':
    unittest.main()
