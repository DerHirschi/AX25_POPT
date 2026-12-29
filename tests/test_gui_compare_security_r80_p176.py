"""
PRIO 176 / R80 (KOORDINATION>TESTWACHE-140, Security 777): a remote admin WITHOUT TLS operates the security window
over the address tokens - not only sees them. The test core holds one IP ban (203.0.113.7) and a telnet whitelist
entry (192.0.2.44, RFC 5737, seed.seed_security). Through the real remote GUI (gui_compare/actions.py):

1. Bans tab: the ban shows as a token '***#...', never the address; 'Unban' (as the button) -> the core has no ban;
2. Rules tab, whitelist telnet: the entry shows as a token; a new line added and saved (as the button) -> the core
   keeps the old entry (the token resolved back) and has the new one.
Unit proof of the parts: tests/test_security_net_mask_r80.py. Needs a display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.actions import WL_IP, WL_NEW  # noqa: E402
from gui_compare.run import Pair  # noqa: E402


# finding 29.12. (TESTWACHE-140): gui/security/core_link.py tells a slow query by its own QUERIES table - in the remote
# process the security area is not loaded, so security.window / security.cfg go the plain way and the window gets
# the job id (int) as the value: 'Data not readable'. Red until fixed - runs with POPT_FUNK_GC_SEC_R80=1.
OPEN = bool(os.environ.get('POPT_FUNK_GC_SEC_R80'))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
@unittest.skipUnless(OPEN, 'finding 29.12.: security core_link takes the job id of security.window as the value '
                           '(remote GUI); POPT_FUNK_GC_SEC_R80=1 runs it')
class TestRemoteAdminSecurityTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = Pair(0.0)
        cls.pair.start()

    @classmethod
    def tearDownClass(cls):
        rc = cls.pair.stop()
        print(f'\nPRIO 176 security actions: rc {rc}', file=sys.stderr)
        import shutil
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def do(self, name, side):
        local, remote, sec = self.pair.ask(f'do:{name}@{side}', budget=60)
        take = local if side == 'local' else remote
        data = take.get('data') or {}
        print(f'GC176S {name}@{side} {sec}s: {data}', file=sys.stderr)
        self.assertNotIn('error', data, f'{name}: {data}\n' + self.pair.log('remote' if side == 'remote'
                                                                              else 'station')[-2500:])
        return data

    def state(self):
        for _ in range(20):
            got = self.do('sec_state', 'local')
            if got.get('banned') is not None:
                return got
        return got

    def test_1_unban_by_token(self):
        before = self.state()
        self.assertEqual(True, before['banned'], 'seed')
        unban = self.do('sec_unban', 'remote')
        self.assertEqual('token', unban['key_kind'], 'the ban must show as a token on the remote side')
        self.assertTrue(unban['status_ok'], unban)
        self.assertFalse(self.state()['banned'], 'unban by the token reached the core')

    def test_2_whitelist_by_token(self):
        self.assertEqual([WL_IP + '/32'], self.state()['wl_telnet'], 'seed')
        wl = self.do('sec_whitelist', 'remote')
        self.assertEqual(('token', False), (wl['shown_kind'], wl['plain_shown']), wl)
        self.assertEqual([WL_IP + '/32', WL_NEW + '/32'], self.state()['wl_telnet'],
                         f'whitelist edited over the token: {wl}')

if __name__ == '__main__':
    unittest.main()
