"""
R41 S6 (SECURITY>AX25-26): wildcards in the call block list per port. The port's readers (new connection, routing
digi / L2 -> NET/ROM bridge, L2 digi) ask sec.call_match(port_id, call) -> (state, entry); exact entries are read
from the port list first as before (they count also without a running security). A pattern hit is reported with
detail pattern=entry. Own calls are never hit by a pattern (the security's matcher; here the real CallBlockList).
Calls made up (MD<n>xxx).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port
from ax25.ax25_ports.ax25Port import AX25Port
from core.security.calls import CallBlockList

PORT = 3
OWN = ('MD1NOD', 'MD2STA')


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Sec:
    """ the security parts the port uses, call_match from the real block list (own calls protected) """
    def __init__(self, table, fail=False):
        self.calls = CallBlockList(lambda: table, lambda _cfg: None, own_calls=lambda: OWN)
        self.fail = fail
        self.reports = []

    def call_match(self, port_id, call):
        if self.fail:
            raise RuntimeError('security broken (test)')
        return self.calls.match(port_id, call)

    def call_allowed(self, port_id, call, kind='sabm', station=''):
        return ''

    def report(self, service, ip, kind, **detail):
        self.reports.append((kind, detail))


class _OldSec(_Sec):
    """ a security without call_match (older core): exact entries only """
    call_match = None


def _frame(user, to='MD2STA', flag='SABM'):
    return SimpleNamespace(
        via_calls=[], addr_uid=f'{user}:{to}', ctl_byte=SimpleNamespace(flag=flag), axip_add=('', 0),
        to_call=SimpleNamespace(call_str=to), from_call=SimpleNamespace(call_str=user, call=user.split('-')[0]),
        get_frame_conf=lambda: dict(from_call_str=user), digi_check_and_encode=lambda call, h_bit_enc: True)


class _Base(unittest.TestCase):
    sec_cls = _Sec

    def use(self, block, **kw):
        """ block: the port's list {call or pattern: 1 ignore | 2 reject} """
        self.table = {PORT: dict(block)}
        self.sec = self.sec_cls(self.table, **kw)
        p = mock.patch.object(ax25Port, 'get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(ax25Port.POPT_CFG, 'get_block_list_by_id', lambda pid: self.table.get(pid, {}))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager.is_blocked', return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.dm, self.warned = [], []

    def hits(self):
        return [(d['call'], d['action'], d.get('pattern')) for k, d in self.sec.reports if k == 'call_blocked']


class TestNewConnection(_Base):
    def _rx(self, user):
        port = AX25Port.__new__(AX25Port)
        port.port_id = PORT
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = SimpleNamespace(ui_events=SimpleNamespace(
            publish=lambda kind, **_f: self.warned.append(1) if kind == 'port_block_hit' else None))
        port.send_DM_frame = lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg)
        port._routing_alias_target = lambda frame: ''
        port._is_tnc_station = lambda call: False
        made = mock.Mock(return_value=SimpleNamespace(digi_call=''))
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=list(OWN)), \
                mock.patch.object(ax25Port, 'AX25Conn', made):
            handled = port._rx_new_conn_handler(_frame(user))
        return handled, made

    def test_pattern_rejects_with_ssid(self):
        self.use({'MD2*': 2})
        handled, made = self._rx('MD2ABC-3')
        self.assertTrue(handled)
        made.assert_not_called()
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(self.hits(), [('MD2ABC', 'reject', 'MD2*')])

    def test_pattern_ignores(self):
        self.use({'*-15': 1})
        handled, made = self._rx('MD5XYZ-15')
        self.assertTrue(handled)
        made.assert_not_called()
        self.assertEqual(self.dm, [])
        self.assertEqual(self.hits(), [('MD5XYZ', 'ignore', '*-15')])

    def test_own_call_never_hit_by_a_pattern(self):
        self.use({'MD*': 2})
        handled, made = self._rx('MD1NOD-7')
        made.assert_called_once()
        self.assertEqual((self.dm, self.hits()), ([], []))

    def test_exact_entry_as_before(self):
        self.use({'MD9USR': 2})
        self._rx('MD9USR-1')
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(self.hits(), [('MD9USR', 'reject', None)])          # no pattern detail

    def test_no_entry_connects(self):
        self.use({'MD3*': 2})
        handled, made = self._rx('MD4ABC')
        made.assert_called_once()
        self.assertEqual((self.dm, self.hits()), ([], []))


class TestWithoutPatternApi(_Base):
    sec_cls = _OldSec

    def test_exact_still_counts_patterns_unused(self):
        self.use({'MD9USR': 2, 'MD2*': 2})
        port = SimpleNamespace(port_id=PORT, _logTag='test: ')
        self.assertEqual(AX25Port._block_match(port, _frame('MD9USR-2')), (2, 'MD9USR'))
        self.assertEqual(AX25Port._block_match(port, _frame('MD2ABC')), (0, ''))


class TestSecurityRaises(_Base):
    def test_exact_still_counts_patterns_not(self):
        self.use({'MD9USR': 1, 'MD2*': 2}, fail=True)
        port = SimpleNamespace(port_id=PORT, _logTag='test: ')
        self.assertEqual(AX25Port._block_match(port, _frame('MD9USR')), (1, 'MD9USR'))
        self.assertEqual(AX25Port._block_match(port, _frame('MD2ABC')), (0, ''))


class TestDigi(_Base):
    def _port(self):
        port = SimpleNamespace(port_id=PORT, _logTag='test: ', send_DM_frame=lambda **kw: self.dm.append(kw),
                               _popt_handler=SimpleNamespace(get_gui=lambda: None))
        port._report_call_blocked = lambda frame, state, pattern='': AX25Port._report_call_blocked(
            port, frame, state, pattern=pattern)
        return port

    def test_routing_digi_and_bridge(self):
        self.use({'MD2*': 2})
        port = self._port()
        self.assertTrue(AX25Port._routing_call_blocked(port, _frame('MD2ABC-3'), 'DIGI', reject=False))
        self.assertEqual(self.dm, [])
        self.assertTrue(AX25Port._routing_call_blocked(port, _frame('MD2ABC-3'), 'Connection', reject=True,
                                                       station='MD1NOD'))
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(self.hits(), [('MD2ABC', 'reject', 'MD2*')] * 2)
        self.assertFalse(AX25Port._routing_call_blocked(port, _frame('MD1NOD-2'), 'DIGI', reject=False))

    def test_l2_digi_every_frame(self):
        self.use({'MD2*': 1})
        port = self._port()
        for flag in ('SABM', 'I', 'RR', 'UI'):
            with self.subTest(flag=flag):
                self.assertTrue(AX25Port._digi_blocked(port, _frame('MD2ABC', flag=flag)))
        self.assertFalse(AX25Port._digi_blocked(port, _frame('MD1NOD', flag='I')))
        self.assertFalse(AX25Port._digi_blocked(port, _frame('MD4ABC', flag='SABM')))


if __name__ == '__main__':
    unittest.main()
