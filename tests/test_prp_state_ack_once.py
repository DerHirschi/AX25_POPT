"""
R66 (KOORDINATION>PRP-66, live 2.127.83): an acknowledged pending state is taken over once and logs nothing.
Before, ack_pending_remote_states called _ack_pending twice; the second call warned "ACK for unknown OPT-ID"
after every acknowledged state (live: a logout, ID 25). A logout the server started itself (nothing pending)
logs at debug only; another unknown ACK still warns.
"""
import unittest

from prp.prp_const import PRP_OPT_LOGOUT
from prp.prp_state_manager import PRPStateManager
from tests.log_assert import assert_no_logs


def _sm():
    sm = PRPStateManager.__new__(PRPStateManager)
    sm._prp_root = type('R', (), {'uid': 'MD1AAA:MD2BBB'})()
    sm._pending_remote_states = {}
    sm.taken = {}
    sm.update_remote = lambda cfg: sm.taken.update(cfg)
    return sm


class AckOnceTest(unittest.TestCase):
    def test_logout_ack_takes_over_once_without_warning(self):
        sm = _sm()
        sm.add_pending(PRP_OPT_LOGOUT, {'login_ok': False})
        with assert_no_logs(self, level='INFO'):
            sm.ack_pending_remote_states(PRP_OPT_LOGOUT)
        self.assertEqual(sm.taken, {'login_ok': False})
        self.assertNotIn(PRP_OPT_LOGOUT, sm._pending_remote_states)

    def test_server_logout_without_pending_is_quiet(self):
        sm = _sm()
        with assert_no_logs(self, level='INFO'):
            sm.ack_pending_remote_states(PRP_OPT_LOGOUT)
        self.assertEqual(sm.taken, {})

    def test_counter_check_other_unknown_ack_still_warns(self):
        sm = _sm()
        with self.assertLogs(level='WARNING') as cm:
            sm.ack_pending_remote_states(24)
        self.assertTrue(any('unknown OPT-ID 24' in line for line in cm.output))


if __name__ == '__main__':
    unittest.main()
