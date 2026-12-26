"""
Testwache Jagd (CORE-114): a frame a port group member heard goes to the primary's _group_rx_drain, which calls
rx_handler WITHOUT _rx_guarded. An AX25EncodingERROR from the digi (empty sender) escapes into _task_Port, counts
as a port loop error (LOOP_ERROR_MAX) and the rest of the queue waits. Calls made up.
"""
import unittest
from collections import deque
from unittest import mock

import cli  # noqa: F401
from ax25.ax25Error import AX25EncodingERROR
from ax25.ax25_ports.ax25Port import AX25Port
from cfg import log_helpers


class TestGroupDrainGuarded(unittest.TestCase):
    def test_enc_error_in_group_drain_is_dropped(self):
        p_ = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        p_.start()
        self.addCleanup(p_.stop)
        p = AX25Port.__new__(AX25Port)
        p.port_id, p.portname = 3, 'P3'
        bad, good = object(), object()
        seen = []

        def rx(f):
            if f is bad:
                raise AX25EncodingERROR(reason='no call set')
            seen.append(f)
        p.rx_handler = rx
        p._group_rx_queue = deque([bad, good])
        p._group_rx_drain()      # red: AX25EncodingERROR escapes
        self.assertEqual(seen, [good])
        self.assertEqual(p.rx_enc_drops, 1)


if __name__ == '__main__':
    unittest.main()
