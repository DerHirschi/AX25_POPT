"""
S9 MUSS-1 (DEV-Security, SECURITY>AX25-17/-20), the AX.25 side of DEV-Core's fix (507560ae): the pipe of a station
is bound when a frame builds the connection object, but its backend (TCP to a local service, a serial device)
opens only once the link is accepted. Since the allowlist (fc5a0fc4/c4cfc43e) and B5 (936f62e4, XID before the link
answered) an XID, RR or I of a call that never connects, or that the allowlist refuses at its SABM, builds an
AX25Conn in S1. This test runs the port's real RX order (_rx_conn_handler, _rx_new_conn_handler, the late allowlist
check at the SABM) with real AX25Conn objects and the real PipeManager; loop and backend are fakes ('opened' = the
channel went to the loop, which is what opens a backend).
Skipped without DEV-Core's deferral (PipeManager._start_conn_pipes); it runs where both are merged.
Calls are made up (MD<n>xxx).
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
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from core import pipe_manager as pmod
from core.pipe.loop import Channel
from core.pipe_manager import PipeManager
from test_pipe_s1_manager import _Backend, _Cfg, _ui

STATION = 'MD1PIP'


def _frame(kind, caller, payload=b''):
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


class _Loop:
    """ PipeLoop without a thread: a channel handed to it is a backend opened """
    def __init__(self):
        self.channels = []

    def add(self, backend, limit=64 * 1024, name='', line_mode='raw'):
        try:
            ch = Channel(backend, limit, name=name, line_mode=line_mode)
        except TypeError:                               # Channel before S8 (R39): no limit/line mode
            ch = Channel(backend, name=name)
        return self.add_channel(ch)

    def add_channel(self, ch):
        self.channels.append(ch)
        return ch

    def remove(self, ch, wait_s=2.0):
        if ch in self.channels:
            self.channels.remove(ch)
        ch.backend.close()
        return True

    def put(self, ch, data, partial=True):
        return ch.to_backend.put(data, partial=partial)

    def stop(self, timeout=2.0):
        for ch in list(self.channels):
            self.remove(ch)


@unittest.skipUnless(hasattr(PipeManager, '_start_conn_pipes'), 'needs DEV-Core 507560ae (S9 MUSS-1 deferral)')
class TestPipeBackendBehindTheAllowlist(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        _Backend.fail_dest = set()
        _Backend.made = []
        stat = dict(getNew_station_cfg(), stat_parm_Call=STATION)
        pipe = _ui(call=STATION, pipe_parm_Proto=True, pipe_parm_port=-1, pipe_parm_address_str='')
        self.pcfg = _Cfg()
        self.pcfg.set_pipe_CFG(pipe)
        self.loop = _Loop()
        self.verdicts = {}
        self.dm = []
        sec = SimpleNamespace(call_allowed=lambda port_id, call, kind='sabm', station='': self.verdicts.get(call, ''))
        conn_cfg = ax25Connection.POPT_CFG
        patches = [
            mock.patch.object(conn_cfg, 'get_port_CFG_fm_id', lambda pid: getNew_port_cfg()),
            mock.patch.object(conn_cfg, 'get_stat_CFG_fm_call', lambda call: dict(stat) if call == STATION else {}),
            mock.patch.object(conn_cfg, 'get_pipe_CFG_fm_UID',
                              lambda call, port_id: dict(pipe) if call == STATION else {}, create=True),
            mock.patch.object(conn_cfg, 'get_guiCFG_locator', lambda: ''),
            mock.patch.object(ax25Port, 'get_security', lambda: sec),
            mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[STATION], create=True),
            mock.patch.object(ax25Port.POPT_CFG, 'get_block_list_by_id', return_value={}, create=True),
            mock.patch.object(pmod, 'make_backend', lambda cfg, port_id=-1, reconnect=True: _Backend(cfg)),
            mock.patch.object(pmod, 'PipeLoop', lambda: self.loop),
            mock.patch.object(pmod, 'POPT_CFG', self.pcfg),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        handler = mock.MagicMock()
        handler.userDB.get_entry.return_value = mock.MagicMock(Language=0)
        handler.get_all_connections.return_value = {}
        self.port = port = AX25Port.__new__(AX25Port)
        handler.get_all_ports = lambda: {0: port}
        handler.get_port_by_index = lambda i: port if i == 0 else None
        self.mgr = handler.pipe_manager = PipeManager(handler)
        port.port_id = 0
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = handler                    # popt_handler is its property
        port.send_DM_frame = lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg)
        port._routing_alias_target = lambda frame: ''
        port._is_tnc_station = lambda call: False
        port._report_call_blocked = lambda frame, state: None

    def _rx(self, frame):
        if not self.port._rx_conn_handler(frame):
            self.port._rx_new_conn_handler(frame)
        for _ in range(3):
            self.mgr.task()                             # the tasker's beat: the manager starts accepted pipes

    def opened(self):
        return len(self.loop.channels)

    def _conn(self):
        return list(self.port.connections.values())[0]

    def test_xid_alone_opens_nothing(self):
        self._rx(_frame('XID', 'MD8OK', encode_xid_info()))
        self.assertEqual(self.opened(), 0)
        self.assertEqual(self._conn().l3_state_id, 1)

    def test_rr_poll_first_opens_nothing(self):
        self._rx(_frame('RR', 'MD8OK'))
        self.assertEqual(self.opened(), 0)

    def test_call_not_on_the_list_gets_dm_and_nothing_opened(self):
        self.verdicts['MD9BAD'] = 'reject'
        self._rx(_frame('XID', 'MD9BAD', encode_xid_info()))
        self._rx(_frame('SABM', 'MD9BAD'))
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(self._conn().l3_state_id, 0)
        self.assertEqual(self.opened(), 0)

    def test_ignored_call_nothing_opened(self):
        self.verdicts['MD9BAD'] = 'ignore'
        self._rx(_frame('XID', 'MD9BAD', encode_xid_info()))
        self._rx(_frame('SABM', 'MD9BAD'))
        self.assertEqual((self.dm, self._conn().l3_state_id, self.opened()), ([], 0, 0))

    def test_call_on_the_list_opens_after_the_ua(self):
        self._rx(_frame('XID', 'MD8OK', encode_xid_info()))
        self.assertEqual(self.opened(), 0)
        self._rx(_frame('SABM', 'MD8OK'))
        conn = self._conn()
        self.assertEqual(conn.l3_state_id, 5)
        self.assertEqual(self.dm, [])
        self.assertEqual(self.opened(), 1)
        self._rx(_frame('SABM', 'MD8OK'))              # a link reset later opens nothing again
        self.assertEqual(self.opened(), 1)

    def test_sabm_first_opens_after_the_ua(self):
        self._rx(_frame('SABM', 'MD8OK'))
        self.assertEqual((self._conn().l3_state_id, self.opened()), (5, 1))


if __name__ == '__main__':
    unittest.main()
