"""
PRIO 38 D3 (DEV-AX25/berichte/BERICHT_DIGI_L2.md): exact short_via_calls, the max_vias limit and its throttled
log. The digi behaviour on the channel is in tests/test_ax25_digi_sim.py. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port


def frame(vias, repeated=0):
    f = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD3CCC', via_calls=list(vias)))
    for ca in f.via_calls[:repeated]:
        ca.c_bit = True
    return f


def path(f):
    return [ca.call_str for ca in f.via_calls]


class TestShortVia(unittest.TestCase):
    def test_exact_call_not_a_substring(self):
        f = frame(['MD4XXX', 'MD1DI', 'MD1DIG'], repeated=1)
        f.short_via_calls('MD1DI')
        self.assertEqual(path(f), ['MD1DI', 'MD1DIG'])      # before: ['MD1DIG'] (substring, last hit)

    def test_own_entry_after_repeated_digis(self):
        f = frame(['MD4XXX', 'MD5YYY', 'MD2DIG-1', 'MD6ZZZ'], repeated=2)
        f.short_via_calls('MD2DIG-1')
        self.assertEqual(path(f), ['MD2DIG-1', 'MD6ZZZ'])

    def test_own_entry_first_or_missing(self):
        f = frame(['MD2DIG-1', 'MD6ZZZ'])
        f.short_via_calls('MD2DIG-1')
        self.assertEqual(path(f), ['MD2DIG-1', 'MD6ZZZ'])
        f = frame(['MD4XXX', 'MD6ZZZ'], repeated=1)
        f.short_via_calls('MD2DIG-1')
        self.assertEqual(path(f), ['MD4XXX', 'MD6ZZZ'])

    def test_not_behind_an_unrepeated_digi(self):
        f = frame(['MD4XXX', 'MD2DIG-1'])               # MD4XXX has not repeated: not our turn
        f.short_via_calls('MD2DIG-1')
        self.assertEqual(path(f), ['MD4XXX', 'MD2DIG-1'])


class TestMaxVias(unittest.TestCase):
    def setUp(self):
        self.port = AX25Port.__new__(AX25Port)
        self.port.port_id = 1
        self.port._logTag = 'Port 1: '

    def test_limit_and_parameter(self):
        nine = frame([f'MD4XX{i}' for i in range(9)])
        eight = frame([f'MD4XX{i}' for i in range(8)])
        with mock.patch.object(port_mod, 'log_throttled') as log:
            self.assertFalse(self.port._digi_too_many_vias(eight, {}))
            self.assertTrue(self.port._digi_too_many_vias(nine, {}))
            self.assertFalse(self.port._digi_too_many_vias(nine, {'max_vias': 9}))
            self.assertTrue(self.port._digi_too_many_vias(eight, {'max_vias': 2}))
            self.assertTrue(self.port._digi_too_many_vias(nine, {'max_vias': 'x'}))     # broken value: 8
        keys = [c.args[2] for c in log.call_args_list]
        self.assertEqual(keys[0], ('digi_max_vias', 1, 'MD1AAA'))   # throttled per port and station

    def test_default_in_new_config(self):
        from cfg.default_config import getNew_digi_cfg
        self.assertEqual(getNew_digi_cfg()['max_vias'], port_mod.DIGI_MAX_VIAS)


class TestRoutingBlockUnchanged(unittest.TestCase):
    """ _routing_call_blocked now uses _call_block_state: same results as before """

    def _port(self, block, user_blocked):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port._logTag = ''
        port._popt_handler = SimpleNamespace(get_gui=lambda: None)
        port.send_DM_frame = mock.Mock()
        port._report_call_blocked = mock.Mock()
        patches = [mock.patch.object(port_mod.POPT_CFG, 'get_block_list_by_id', return_value=block),
                   mock.patch('UserDB.rights_manager.is_blocked', return_value=user_blocked)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return port

    def test_states(self):
        f = frame(['MD2DIG-1'])
        f.ctl_byte.SABMcByte()
        f.encode_ax25frame()                            # base call (from_call.call) is set by encoding
        for block, user, reject, result, dm, report in (
                ({}, False, True, False, 0, 0),
                ({'MD1AAA': 1}, False, True, True, 0, 1),
                ({'MD1AAA': 2}, False, True, True, 1, 1),
                ({'MD1AAA': 2}, False, False, True, 0, 1),
                ({}, True, True, True, 1, 0)):
            port = self._port(block, user)
            self.assertEqual(port._routing_call_blocked(f, 'DIGI', reject=reject), result)
            self.assertEqual(port.send_DM_frame.call_count, dm)
            self.assertEqual(port._report_call_blocked.call_count, report)
            self.assertEqual(port._digi_blocked(f), result)
            mock.patch.stopall()


if __name__ == '__main__':
    unittest.main()
