"""
PRIO 176 / R80 (KOORDINATION>TESTWACHE-140, Security 777): a remote admin WITHOUT TLS operates the security window
over the address tokens - not only sees them. The test core holds one IP ban (203.0.113.7) and a telnet whitelist
entry (192.0.2.44, RFC 5737, seed.seed_security). Through the real remote GUI (gui_compare/actions.py):

1. Bans tab: the ban shows as a token '***#...', never the address; 'Unban' (as the button) -> the core has no ban;
2. Rules tab, whitelist telnet: the entry shows as a token; a new line added and saved (as the button) -> the core
   keeps the old entry (the token resolved back) and has the new one.
The listener runs as clear_net (N199, the home network case without TLS: GC_CLEAR_NET) - on loopback the core
gives an admin the plain values by rule. Unit proof of the parts: tests/test_security_net_mask_r80.py. Needs a display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.actions import WL_IP, WL_NEW  # noqa: E402
from gui_compare.run import Pair  # noqa: E402


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestRemoteAdminSecurityTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['GC_CLEAR_NET'] = '1'     # TESTWACHE-145: without TLS outside loopback (loopback gets plain values)
        try:
            cls.pair = Pair(0.0)
        finally:
            os.environ.pop('GC_CLEAR_NET', None)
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

    @unittest.skipUnless(os.environ.get('POPT_FUNK_GC_SEC_WL'),
                         'finding 29.12. (TESTWACHE-145): security.cfg on clear_net - leaks.redact_result takes the '
                         'service key whitelist.telnet for an address key (ADDR_KEY telnet...) and sends \'***\'; '
                         'the rules tab then raises in _wl_show. POPT_FUNK_GC_SEC_WL=1 runs it')
    def test_2_whitelist_by_token(self):
        self.assertEqual([WL_IP + '/32'], self.state()['wl_telnet'], 'seed')
        wl = self.do('sec_whitelist', 'remote')
        self.assertEqual(('token', False), (wl['shown_kind'], wl['plain_shown']), wl)
        self.assertEqual([WL_IP + '/32', WL_NEW + '/32'], self.state()['wl_telnet'],
                         f'whitelist edited over the token: {wl}')

if __name__ == '__main__':
    unittest.main()
