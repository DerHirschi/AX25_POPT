""" R47 (KOORDINATION>SECURITY-110, decision A): a broken entry of bans.json is logged with the masked address
only. LOG_LEITFADEN rule 7 keeps the address in ban/alarm lines (security events); a load error is none. """
import unittest

from cfg.log_helpers import mask_host
from core.security.bans import BanTable

IP_A = '203.0.113.7'
IP_B = '198.51.100.9'


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


class TestLoadErrorMasked(unittest.TestCase):
    def load(self, data):
        tab = BanTable(clock=Clock())
        with self.assertLogs('PoPT', level='ERROR') as logs:
            tab.load_dict(data)
        return tab, '\n'.join(logs.output)

    def test_broken_ban_entry(self):
        tab, out = self.load({'bans': [{'key': IP_A, 'until': 'never ' + IP_A},
                                       {'key': IP_B, 'until': 2_000_000.0}]})
        self.assertNotIn(IP_A, out)
        self.assertIn(mask_host(IP_A), out)
        self.assertIn('ValueError', out)
        self.assertTrue(tab.is_banned(IP_B))            # the good entry still loads

    def test_broken_history_entry(self):
        _tab, out = self.load({'history': {IP_A: {'count': 'x' + IP_A}}})
        self.assertNotIn(IP_A, out)
        self.assertIn(mask_host(IP_A), out)

    def test_entry_not_a_dict(self):
        _tab, out = self.load({'bans': [IP_A]})
        self.assertNotIn(IP_A, out)
        self.assertIn('str', out)


if __name__ == '__main__':
    unittest.main()
