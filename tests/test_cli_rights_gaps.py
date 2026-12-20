"""Rights gaps of the CLI found by DEV-Rechte (BESTAND_RECHTE.md §3, KOORDINATION>CLI-51)."""
import unittest

from cli_fake import make_cli

AUTO_TYPES = ('SYSOP', 'CONV')       # CLI types that use the DefaultCLI auto login (no override)


class TestL2AutoLoginOnlyOutgoing(unittest.TestCase):
    """ L2: the BayCom auto login answers a challenge of the other station with characters of our
        sys_pw. Only on our own outgoing connection; an incoming one (faked call) never gets it. """

    def _cli(self, typ, incoming):
        c, sent = make_cli(typ)
        c._sys_login = None
        c._connection.is_incoming_conn = incoming
        c._user_db_ent.sys_pw_autologin = True
        c._user_db_ent.sys_pw = 'abcdefghijklmnop'
        c._user_db_ent.sys_pw_parm = [5, 80, 'SYS']
        return c

    def test_incoming_never(self):
        for typ in AUTO_TYPES:
            for incoming in (True, None, 1):
                c = self._cli(typ, incoming)
                self.assertFalse(c._baycom_auto_login(), (typ, incoming))
                self.assertIsNone(c._sys_login)

    def test_unknown_direction_never(self):
        c = self._cli('SYSOP', False)
        c._connection = object()                 # no attribute at all: treated as incoming
        self.assertFalse(c._baycom_auto_login())

    def test_outgoing_still_works(self):
        for typ in AUTO_TYPES:
            c = self._cli(typ, False)
            self.assertTrue(c._baycom_auto_login(), typ)
            self.assertIsNotNone(c._sys_login)

    def test_overrides_stay_off(self):
        for typ in ('NODE', 'BOX', 'MCAST'):
            c = self._cli(typ, False)
            self.assertFalse(c._baycom_auto_login(), typ)


if __name__ == '__main__':
    unittest.main()
