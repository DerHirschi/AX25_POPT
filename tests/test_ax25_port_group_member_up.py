"""
Port group: every member reports its device state (TNC link up/down) to the group on each change and
when it joins (PortGroup.set_member_up, B-0181). Ports are built without __init__ (no core).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25_ports.ax25Port import AX25Port


def make_port(port_id):
    port = AX25Port.__new__(AX25Port)
    port.port_id = port_id
    port.port_group = None
    return port


class TestMemberUp(unittest.TestCase):
    def test_change_is_reported(self):
        port = make_port(1)
        port.port_group = mock.Mock()
        port.device_is_running = True
        port.device_is_running = True                    # no change: no second call
        port.device_is_running = False
        self.assertEqual(port.port_group.set_member_up.call_args_list, [mock.call(1, True), mock.call(1, False)])

    def test_without_group_or_hook_nothing_breaks(self):
        port = make_port(1)
        port.device_is_running = True
        self.assertTrue(port.device_is_running)
        port.port_group = object()                       # group without set_member_up (older PortGroup)
        port.device_is_running = False
        self.assertFalse(port.device_is_running)

    def test_hook_error_does_not_reach_the_driver(self):
        port = make_port(1)
        port.port_group = mock.Mock()
        port.port_group.set_member_up.side_effect = RuntimeError('boom')
        port.device_is_running = True                    # must not raise
        self.assertTrue(port.device_is_running)

    def test_object_without_init_reads_false(self):
        self.assertFalse(AX25Port.__new__(AX25Port).device_is_running)

    def test_join_reports_current_state(self):
        a, b = make_port(1), make_port(2)
        a.device_is_running, b.device_is_running = True, False
        group = mock.Mock(members=[1, 2], primary=1, cfg={})
        self.assertTrue(a.set_portGroup(group, {1: a, 2: b}))
        group.set_member_up.assert_has_calls([mock.call(1, True), mock.call(2, False)], any_order=True)


if __name__ == '__main__':
    unittest.main()
