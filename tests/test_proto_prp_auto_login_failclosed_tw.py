"""
KOORDINATION-379 / 98411f67b, mutation probe of DEV-Testwache: the fail-closed paths in PRPremote._call_unproven
itself (B-0318: unknown = unproven) had no test - the call proof raising, answering no bool, or the module not
loadable must all mean: no auto login (and no login response to the claimed call's password). Counter case: a
proven call logs in. The PRPremote stand-in as in test_prp_auto_login_unproven; calls made up, no password used.
"""
import sys
import unittest
from unittest import mock

from prp.prp_remote import PRPremote
from tests.test_prp_auto_login_unproven import _remote
from types import SimpleNamespace


class FailClosed(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)

    def no_login(self, patcher, level='WARNING'):
        r, sent = _remote(SimpleNamespace(call_unproven=False))
        with patcher, self.assertLogs(level=level):
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [], 'no login response to the claimed call')

    def test_call_proof_raises(self):
        self.no_login(mock.patch('core.routing.local_link.call_unproven', side_effect=RuntimeError('lost')),
                      level='ERROR')

    def test_call_proof_no_bool(self):
        for answer in (None, 0, '', mock.Mock()):
            with self.subTest(answer=answer):
                self.no_login(mock.patch('core.routing.local_link.call_unproven', return_value=answer))

    def test_module_not_loadable(self):
        self.no_login(mock.patch.dict(sys.modules, {'core.routing.local_link': None}), level='ERROR')

    def test_counter_case_proven_logs_in(self):
        r, sent = _remote(SimpleNamespace(call_unproven=False))
        with mock.patch('core.routing.local_link.call_unproven', return_value=False):
            self.assertTrue(r.auto_login())
        self.assertEqual(sent, [1])


if __name__ == '__main__':
    unittest.main()
