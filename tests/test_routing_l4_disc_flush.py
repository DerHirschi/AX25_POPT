"""
conn_disco() on a NET/ROM L4 session with text still in the session buffers.

Live finding (R40): an incoming BBS forward over a circuit wrote 'FQ' and disconnected in the same
millisecond; only the DISREQ went out. The session buffers the text (PRP: _prp_raw_out, linked
connection: tx_buf_rawData) and hands it to the circuit in cron(); the L4 refuses data once the
disconnect is requested. Now conn_disco() waits until cron() has handed the buffers over, then asks
for the disconnect (the L4 itself sends DISREQ only after its TX queue is empty). Time limit:
L4_DISC_FLUSH_MAX.
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom import l4_session as l4s
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from cli.cliStationIdent import get_station_id_obj
from prp.prp_const import PRP_VER_ADM_SIG


class _Engine:
    """Like engine.l4_send/l4_disconnect over the L4: no data once the disconnect is requested."""
    def __init__(self):
        self.events = []
        self.disc_wanted = False

    def l4_send(self, cir, data):
        if self.disc_wanted or cir.state != 2:
            self.events.append(('refused', bytes(data)))
            return False
        self.events.append(('data', bytes(data)))
        return True

    def l4_disconnect(self, cir):
        self.disc_wanted = True
        self.events.append(('disc', None))

    def data(self) -> bytes:
        return b''.join(d for kind, d in self.events if kind == 'data')


def _session(real_prp: bool):
    eng = _Engine()
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                              end_connection=lambda conn: None)
    popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
    popt.get_routing_engine = lambda: eng
    popt.get_gui = lambda: None
    popt.get_bbs = lambda: None

    def _cli(s):
        c = mock.Mock()
        c.get_own_stat_identy = lambda: get_station_id_obj('{PoPT-' + PRP_VER_ADM_SIG + '-4}')
        s.cli = c
    patches = [mock.patch.object(NetRomL4Session, '_init_cli', _cli)]
    if not real_prp:
        patches.append(mock.patch.object(NetRomL4Session, '_init_prp', lambda s: _DummyPRP()))
    with patches[0]:
        if real_prp:
            s = NetRomL4Session(popt, 'MD2BBS', 'MD1NOD', port_id=0)
        else:
            with patches[1]:
                s = NetRomL4Session(popt, 'MD2BBS', 'MD1NOD', port_id=0)
    s.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    s._incoming_conn = True
    return eng, s


class TestDisconnectAfterBufferedText(unittest.TestCase):
    def test_bbs_fq_then_disconnect_with_prp(self):
        """The live case: BBS writes FQ and disconnects at once; FQ goes out first."""
        eng, s = _session(real_prp=True)
        self.assertFalse(isinstance(s.prp, _DummyPRP))
        s.send_data(b'FQ\r', gui_echo=False)
        s.conn_disco()
        self.assertEqual(eng.events, [])                 # nothing refused, disconnect not yet asked
        s.cron()
        self.assertEqual(eng.data(), b'FQ\r')
        self.assertEqual(eng.events[-1], ('disc', None))
        self.assertNotIn('refused', [k for k, _d in eng.events])

    def test_linked_connection_text_then_disconnect(self):
        """Text a linked AX.25 connection wrote into tx_buf_rawData (e.g. its quit text)."""
        eng, s = _session(real_prp=False)
        s.tx_buf_rawData.buffer_write(b'73 de MD2BBS\r')
        s.conn_disco()
        s.cron()
        self.assertEqual(eng.events, [('data', b'73 de MD2BBS\r'), ('disc', None)])

    def test_nothing_buffered_disconnects_at_once(self):
        eng, s = _session(real_prp=True)
        s.conn_disco()
        self.assertEqual(eng.events, [('disc', None)])

    def test_circuit_not_connected_disconnects_at_once(self):
        eng, s = _session(real_prp=False)
        s.circuit.state = 1
        s.tx_buf_rawData.buffer_write(b'never sent\r')
        s.conn_disco()
        self.assertEqual(eng.events, [('disc', None)])

    def test_full_window_waits_then_time_limit(self):
        """The circuit takes nothing (window full): wait, then disconnect anyway after the limit."""
        eng, s = _session(real_prp=True)
        s.circuit.numtx = 99                            # _prp_cron sends nothing
        now = [1000.0]
        with mock.patch.object(l4s.time, 'monotonic', lambda: now[0]):
            s.send_data(b'FQ\r', gui_echo=False)
            s.conn_disco()
            s.cron()
            self.assertEqual(eng.events, [])
            now[0] += l4s.L4_DISC_FLUSH_MAX / 2
            s.conn_disco()                              # a second request does not extend the limit
            s.cron()
            self.assertEqual(eng.events, [])
            now[0] += l4s.L4_DISC_FLUSH_MAX / 2
            with self.assertLogs(l4s.logger, 'WARNING') as cm:
                s.cron()
        self.assertEqual(eng.events, [('disc', None)])
        self.assertIn('NET/ROM L4 MD1NOD>MD2BBS: disconnect:', cm.output[0])
        self.assertIn('3 bytes dropped', cm.output[0])

    def test_window_opens_before_the_limit(self):
        eng, s = _session(real_prp=True)
        s.circuit.numtx = 99
        s.send_data(b'FQ\r', gui_echo=False)
        s.conn_disco()
        s.cron()
        self.assertEqual(eng.events, [])
        s.circuit.numtx = 0                             # ACK came in
        s.cron()
        self.assertEqual(eng.events, [('data', b'FQ\r'), ('disc', None)])

    def test_refused_by_the_circuit_is_never_silent(self):
        """The circuit ends from elsewhere while text is parked: dropped with a WARNING."""
        eng, s = _session(real_prp=True)
        s.send_data(b'FQ\r', gui_echo=False)
        eng.disc_wanted = True                          # e.g. DISREQ of the other side
        with self.assertLogs(l4s.logger, 'WARNING') as cm:
            s.cron()
        self.assertIn('NET/ROM L4 MD1NOD>MD2BBS: circuit refused data, 3 bytes dropped', cm.output[0])

    def test_late_input_while_waiting_does_not_reach_the_cli(self):
        """After FQ the BBS has let go (bbs_connection None): late input gets no CLI answer."""
        eng, s = _session(real_prp=False)
        s.circuit.numtx = 99
        s.tx_buf_rawData.buffer_write(b'FQ\r')
        s.circuit.state = 2
        s.conn_disco()
        s.cli.cli_exec.reset_mock()
        s.receive_netrom_data(b'*** done\r')
        s.cli.cli_exec.assert_not_called()

    def test_prp_user_text_holds_the_end_and_streams_end(self):
        """Review DEV-PRP: CLI-ESC text sits in the PRP prio queue (has_user_tx), streams end at once."""
        eng, s = _session(real_prp=True)
        prp = s._prp_remote
        pending = [True]
        calls = []
        with mock.patch.object(prp, 'has_user_tx', lambda: pending[0], create=True), \
                mock.patch.object(prp, 'end_streams', lambda: calls.append('end_streams'), create=True):
            s.conn_disco()
            self.assertEqual(calls, ['end_streams'])
            self.assertEqual(eng.events, [])            # waits for the prio text
            pending[0] = False
            s.cron()
        self.assertEqual(eng.events, [('disc', None)])

    def test_prp_without_new_api(self):
        """Older PRP without has_user_tx/end_streams: as before."""
        eng, s = _session(real_prp=True)
        for name in ('has_user_tx', 'end_streams'):
            if hasattr(type(s._prp_remote), name):
                self.skipTest('PRP already has the new API')
        s.conn_disco()
        self.assertEqual(eng.events, [('disc', None)])


if __name__ == '__main__':
    unittest.main()
