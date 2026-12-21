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
