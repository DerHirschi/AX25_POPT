"""
R42 hunt (KOORDINATION 22.12., two PoPT over AXIP): RESTART_POPT and the admin left at once - the link ended before
the answer got through. The planned restart stayed in the list without a word (B: 'RESTART_POPT geplant', then
nothing). Now the link end (PRPremote.close) drops every planned action and logs each one; a handler tasked on
later never fires it at the deadline.
"""
import unittest
from datetime import datetime
from unittest import mock

from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_remote import PRPremote
from prp.prp_remote import logger as remote_logger
from tests.test_prp_phase1 import _admin, _last_response
from tests.log_assert import assert_no_logs

LOGGER = prpAdmin_handler.logger


def _planned_restart():
    admin, root = _admin()
    root.tx_busy = True                     # the answer is not through yet
    admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=3)
    assert _last_response(root)['json'] == {'status': 'ok', 'action': 'restart'}
    assert len(admin._deferred_actions) == 1
    return admin, root


class TestDeferredOnClose(unittest.TestCase):

    def test_drop_logs_and_empties(self):
        admin, root = _planned_restart()
        with self.assertLogs(LOGGER, level='WARNING') as log:
            n = admin.drop_deferred('link closed')
        self.assertEqual(n, 1)
        self.assertEqual(admin._deferred_actions, [])
        self.assertIn('RESTART_POPT not done: link closed', log.output[0])

    def test_never_fires_after_drop_even_past_deadline(self):
        admin, root = _planned_restart()
        with self.assertLogs(LOGGER, level='WARNING'):
            admin.drop_deferred('link closed')
        root.tx_busy = False
        later = datetime.now().timestamp() + 10_000
        with mock.patch.object(prpAdmin_handler, 'datetime') as dt:
            dt.now.return_value = datetime.fromtimestamp(later)
            admin.task()
        self.assertEqual(root.port_handler.restarts, [])

    def test_counter_check_without_drop_it_fires(self):
        """ Gegenprobe: without the drop the planned restart would run as soon as the TX is through """
        admin, root = _planned_restart()
        root.tx_busy = False
        admin.task()
        self.assertEqual(root.port_handler.restarts, [('prp', 'MD2SAW')])

    def test_nothing_planned_nothing_logged(self):
        admin, _root = _admin()
        with assert_no_logs(self, LOGGER, level='WARNING'):
            self.assertEqual(admin.drop_deferred('link closed'), 0)

    def test_remote_close_drops(self):
        """ PRPremote.close() (conn_cleanup) is where the link end drops them; it never raises """
        admin, _root = _planned_restart()
        rem = PRPremote.__new__(PRPremote)
        rem._uid = 'TEST'
        rem._prp_admin = admin
        for name in ('_log_stream', '_remote_monitor'):
            setattr(rem, name, mock.Mock())
        rem._prp_admin_client = None
        with self.assertLogs(LOGGER, level='WARNING'):
            rem.close()
        self.assertEqual(admin._deferred_actions, [])

    def test_remote_close_survives_a_broken_admin(self):
        rem = PRPremote.__new__(PRPremote)
        rem._uid = 'TEST'
        rem._prp_admin = mock.Mock(**{'drop_deferred.side_effect': RuntimeError('x')})
        for name in ('_log_stream', '_remote_monitor'):
            setattr(rem, name, mock.Mock())
        rem._prp_admin_client = None
        with self.assertLogs(remote_logger, level='WARNING') as log:
            rem.close()
        self.assertIn('planned admin actions failed', '\n'.join(log.output))


if __name__ == '__main__':
    unittest.main()
