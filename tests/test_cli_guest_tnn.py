import cli  # noqa: F401  (import order: avoids circular imports)
"""
Audit T1 (KOORDINATION>CLI-71, Luecken-Audit R42 Teil 5): unknown stations (level guest, N54) have the TNN
commands for everybody - TIME, STAT, TALK, CQ, BEACON - and 'S' never opens the SYS login.
"""
import unittest

from cli.cli_const import CLI_GUEST_CMDS
from cli_fake import make_cli, resolve


class TestGuestTnn(unittest.TestCase):
    def guest(self, extra=(), without=()):
        allowed = [c for c in list(CLI_GUEST_CMDS) + list(extra) if c not in without]
        c, _ = make_cli('NODE', allowed=allowed)
        return c

    def test_guest_has_the_tnn_commands(self):
        c = self.guest()
        for word, cmd in (('T', 'TALK'), ('TI', 'TIME'), ('TA', 'TALK'), ('TIME', 'TIME'), ('S', 'STAT'),
                          ('STAT', 'STAT'), ('CQ', 'CQ'), ('BE', 'BEACON'), ('BEACON', 'BEACON')):
            self.assertEqual(resolve(c, word), cmd, word)
        self.assertEqual(resolve(c, 'SYS'), 'SYS')            # the login stays reachable in full
        self.assertEqual(resolve(c, 'SY'), 'SYS')
        self.assertEqual(resolve(c, 'BEL'), 'BELL')

    def test_s_never_opens_the_login(self):
        """ counter-check: STAT removed by the sysop -> 'S' is unknown, not SYS """
        c = self.guest(without=('STAT',))
        self.assertNotEqual(resolve(c, 'S'), 'SYS')
        self.assertEqual(c.resolve('S', c.get_allowed_cmds()), [])
        self.assertEqual(resolve(c, 'SY'), 'SYS')

    def test_dropping_sys_makes_nothing_unique(self):
        """ 'S' with SYS and SEC allowed (no STAT): before ambiguous, now unknown - never SEC """
        c, _ = make_cli('NODE', allowed=['QUIT', 'SYS', 'SEC'])
        c.sec_allowed = lambda: True        # E12.08: SEC in the list only counts for SYS + admin/security_sysop
        self.assertEqual(c.resolve('S', c.get_allowed_cmds()), [])
        self.assertEqual(resolve(c, 'SE'), 'SEC')
        self.assertEqual(resolve(c, 'SY'), 'SYS')

    def test_s_is_stat_for_the_sysop_too(self):
        c, _ = make_cli('NODE', sysop=True)
        self.assertEqual(resolve(c, 'S'), 'STAT')


if __name__ == '__main__':
    unittest.main()
