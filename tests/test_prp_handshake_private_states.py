"""
Station log 2.127.57 (Koordination 22.12.): after 'PRP: handshake forced' came twice the WARNING
"PRPStateManager: Versuch privaten State 'stat_identy'/'login_ok' zu senden - blockiert". The handshake handed all
own states (private ones included) to encode_updates and relied on its filter. Expected, not an attack: the handshake
now announces only the public states; the guard in encode_updates stays and still warns for a real attempt.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from prp import prp_state_manager as sm_mod
from tests.log_assert import assert_no_logs
from tests.test_prp_netrom_l4 import _pair


class HandshakePrivateStates(unittest.TestCase):

    def test_handshake_sends_no_private_state_and_does_not_warn(self):
        _eng, a, b = _pair()
        with assert_no_logs(self, sm_mod.logger, level='WARNING'):
            a.prp.manual_handshake()
            for _ in range(10):
                a.cron()
                b.cron()
        self.assertTrue(a.prp.is_handshake and b.prp.is_handshake)

    def test_wire_bytes_unchanged(self):
        """ own_public gives the same payload the filter gave before: nothing changes on the wire """
        _eng, a, _b = _pair()
        sm = a.prp.prp_state_manager
        with self.assertLogs(sm_mod.logger, level='WARNING'):
            old = sm.encode_updates(sm.own)              # the old call: filtered, with warnings
        self.assertEqual(sm.encode_updates(sm.own_public), old)
        self.assertNotIn('login_ok', sm.own_public)
        self.assertNotIn('stat_identy', sm.own_public)

    def test_guard_still_warns_for_a_real_attempt(self):
        _eng, a, _b = _pair()
        sm = a.prp.prp_state_manager
        with self.assertLogs(sm_mod.logger, level='WARNING') as cm:
            self.assertEqual(sm.encode_updates({'login_ok': True}), b'')
        self.assertTrue(any("'login_ok'" in line for line in cm.output))


if __name__ == '__main__':
    unittest.main()
