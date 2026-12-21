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


if __name__ == '__main__':
    unittest.main()
