"""
S9 MUSS-1 (DEV-Security, SECURITY>AX25-17): the pipe of a station is attached when the link is taken, not when a
frame of no link builds the connection object. Since the allowlist (fc5a0fc4/c4cfc43e) and B5 (XID before the
link answered) an XID, RR or I of a call that never connects, or that the allowlist refuses at its SABM, builds an
AX25Conn in S1. Before, its constructor attached the pipe at once and opened the backend (TCP to a local service,
a serial device). Now: a first SABM/SABME attaches it in the constructor as before; any other first frame leaves
it pending until S1 takes the SABM (after the late allowlist check of the port), before the UA.
Real AX25Conn objects; the rest of PoPT mocked. Calls are made up (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25_xid import encode_xid_info
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_ports import ax25Port
from ax25.ax25_ports.ax25Port import AX25Port
from cfg.default_config import getNew_pipe_cfg, getNew_port_cfg, getNew_station_cfg

STATION, CALLER = 'MD1PIP', 'MD2CAL'


def _frame(kind, payload=b'', caller=CALLER):
    f = AX25Frame(dict(from_call_str=caller, to_call_str=STATION, via_calls=[]))
    getattr(f.ctl_byte, f'{kind}cByte')()
    f.ctl_byte.cmd = True
    f.ctl_byte.pf = True
    if payload:
        f.payload = payload
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


class _PipeBase(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        stat = dict(getNew_station_cfg(), stat_parm_Call=STATION)
        pipe = dict(getNew_pipe_cfg(), pipe_parm_Proto=True)
        cfg = ax25Connection.POPT_CFG
        for name, fn in (('get_port_CFG_fm_id', lambda pid: getNew_port_cfg()),
                         ('get_stat_CFG_fm_call', lambda call: dict(stat) if call == STATION else {}),
                         ('get_pipe_CFG_fm_UID', lambda call, port_id: dict(pipe) if call == STATION else {}),
                         ('get_guiCFG_locator', lambda: '')):
            p = mock.patch.object(cfg, name, fn, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.handler = mock.MagicMock()
        self.handler.userDB.get_entry.return_value = mock.MagicMock(Language=0)
        self.handler.get_all_connections.return_value = {}
        self.attach = self.handler.pipe_manager.attach_to_conn
        self.attach.return_value = True
        self.port = SimpleNamespace(port_id=0, popt_handler=self.handler, connections={})


class TestPipeOnAccept(_PipeBase):
    def _conn(self, first):
        conn = ax25Connection.AX25Conn(first, port=self.port)
        return conn, [f.ctl_byte.flag for f in conn.tx_buf_ctl + conn.tx_buf_2send]

    def test_sabm_first_attaches_at_once(self):
        conn, sent = self._conn(_frame('SABM'))
        self.attach.assert_called_once()
        self.assertIs(self.attach.call_args[0][0], conn)
        self.assertIn('UA', sent)

    def test_xid_first_attaches_nothing(self):
        conn, sent = self._conn(_frame('XID', encode_xid_info()))
        self.attach.assert_not_called()
        self.assertEqual(sent, ['XID'])                     # B5: answered, still no pipe

    def test_rr_poll_first_attaches_nothing(self):
        self._conn(_frame('RR'))
        self.attach.assert_not_called()

    def test_attached_when_the_sabm_is_taken(self):
        conn, _sent = self._conn(_frame('XID', encode_xid_info()))
        conn.tx_buf_ctl, conn.tx_buf_2send = [], []
        conn.handle_rx(_frame('SABM'))
        self.attach.assert_called_once()
        self.assertIn('UA', [f.ctl_byte.flag for f in conn.tx_buf_ctl])
        self.assertEqual(conn.l3_state_id, 5)
        conn.handle_rx(_frame('SABM'))                     # a link reset later attaches nothing again
        self.attach.assert_called_once()

    def test_failed_attach_ends_the_link(self):
        self.attach.return_value = False
        conn, _sent = self._conn(_frame('XID', encode_xid_info()))
        conn.handle_rx(_frame('SABM'))
        self.assertTrue(conn._await_disco)


class TestPipeBehindTheAllowlist(_PipeBase):
    """ the MUSS test of S9 MUSS-1: the port's real RX order (_rx_conn_handler, _rx_new_conn_handler with the
        late allowlist check) with real AX25Conn objects """

    def setUp(self):
        super().setUp()
        self.verdicts = {}
        self.dm = []
        sec = SimpleNamespace(call_allowed=lambda port_id, call, kind='sabm', station='': self.verdicts.get(call, ''))
        for target, name, value in ((ax25Port, 'get_security', lambda: sec),):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (('get_stationCalls_fm_port', [STATION]), ('get_block_list_by_id', {})):
            p = mock.patch.object(ax25Port.POPT_CFG, name, return_value=value, create=True)
            p.start()
            self.addCleanup(p.stop)
        port = AX25Port.__new__(AX25Port)
        port.port_id = 0
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = self.handler                 # popt_handler is its property
        port.send_DM_frame = lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg)
        port._routing_alias_target = lambda frame: ''
        port._is_tnc_station = lambda call: False
        port._report_call_blocked = lambda frame, state: None
        self.port = port

    def _rx(self, frame):
        if not self.port._rx_conn_handler(frame):
            self.port._rx_new_conn_handler(frame)

    def _xid_then_sabm(self, caller):
        self._rx(_frame('XID', encode_xid_info(), caller=caller))
        self.attach.assert_not_called()                     # XID alone: no backend
        self._rx(_frame('SABM', caller=caller))
        return list(self.port.connections.values())[0]

    def test_call_not_on_the_list_gets_dm_and_no_backend(self):
        self.verdicts['MD9BAD'] = 'reject'
        conn = self._xid_then_sabm('MD9BAD')
        self.attach.assert_not_called()
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(conn.l3_state_id, 0)

    def test_ignored_call_no_backend_either(self):
        self.verdicts['MD9BAD'] = 'ignore'
        conn = self._xid_then_sabm('MD9BAD')
        self.attach.assert_not_called()
        self.assertEqual((self.dm, conn.l3_state_id), ([], 0))

    def test_call_on_the_list_builds_it(self):
        conn = self._xid_then_sabm('MD8OK')
        self.attach.assert_called_once()
        self.assertIs(self.attach.call_args[0][0], conn)
        self.assertEqual(conn.l3_state_id, 5)
        self.assertEqual(self.dm, [])


if __name__ == '__main__':
    unittest.main()
