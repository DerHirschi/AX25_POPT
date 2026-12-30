"""
A13 (LUECKEN_AUDIT_GESAMT, P172 rest): an unset password came to the remote GUI as '***' (leaks.redact_result /
redact_secrets), so the APRS-IS and MQTT pages read "password is set" while the local ones said "not set"
(gui_compare ALLOWED). An empty string now stays empty - like a bool or None it says whether, never what. A set
value stays '***'; redact() for logs and audits is unchanged. Values invented.
"""
import unittest

from core.ui_port import leaks


class EmptySecret(unittest.TestCase):
    def test_answers(self):
        for fnc in (leaks.redact_result, leaks.redact_secrets):
            with self.subTest(fnc.__name__):
                got = fnc({'ais_pass': '', 'password': 'MDpw-x', 'token': None, 'pw_set': False,
                           'inner': {'secret': '', 'api_key': 'k1'}})
                self.assertEqual(got, {'ais_pass': '', 'password': '***', 'token': None, 'pw_set': False,
                                       'inner': {'secret': '', 'api_key': '***'}})

    def test_address_empty_stays_set_masked(self):
        got = leaks.redact_result({'host': '', 'ais_host': ['192.0.2.7', 14580]})
        self.assertEqual(got['host'], '')
        self.assertEqual(got['ais_host'], '***')

    def test_whitespace_or_bytes_still_masked(self):
        got = leaks.redact_result({'password': ' ', 'secret': b''})
        self.assertEqual(got, {'password': '***', 'secret': '***'})

    def test_log_redact_unchanged(self):
        self.assertEqual(leaks.redact({'password': ''}), {'password': '***'})


if __name__ == '__main__':
    unittest.main()
