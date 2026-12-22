"""
Last line before the disconnect over a NET/ROM L4 circuit (live trace 22.12., B1, DEV-Koordination).

A partner BBS connected over a circuit sends FF with nothing to send; PoPT answers FQ and disconnects
(R31 V6). In the live log both happened in the same millisecond, but no FQ frame ever left: the trace shows
the disconnect at once. On an L4 session with PRP the session parks outgoing text in _prp_raw_out, and
_prp_cron() writes it into the circuit later in the same cron(). conn_disco() before that has set
cir.disc_wanted, and the L4 (l4.queue_user_data) takes no data any more after that: the FQ was dropped.
The same goes for any text sent right before conn_disco() on such a session (bye texts, CLI quit).

The fake engine below keeps the rule of the real L4: after l4_disconnect() no data is queued.
Test by DEV-BBS; the fix (conn_disco() waits for the session buffers, see test_routing_l4_disc_flush)
follows the circuit window, so long text takes several worker rounds.
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from prp.prp_tx_buffer import PrpTxBuffer


class _L4Engine:
    """ like core/routing/engine + ax25_netrom/l4: queue_user_data refuses once disc_wanted is set """
    def __init__(self, cir):
        self.cir = cir
        self.events = []

    def l4_send(self, cir, data):
        if cir is None or cir.state != 2 or cir.disc_wanted:
            self.events.append(('refused', bytes(data)))
            return False
        cir.tx_in.append(bytes(data))
        self.events.append(('data', bytes(data)))
        return True

    def l4_disconnect(self, cir):
        cir.disc_wanted = True
        self.events.append(('disc', b''))

    def data_before_disc(self) -> bytes:
        out = b''
        for kind, data in self.events:
            if kind == 'disc':
                break
            if kind == 'data':
                out += data
        return out


class _Prp:
    """ the PRP parts _prp_cron() uses, with the real PRP TX buffer (raw CLI text passes it) """
    def __init__(self):
        self.prp_tx_buffer = PrpTxBuffer()

    def tasker(self):
        pass

    def prp_tx_esc_cli(self, data):
        return False


class _FwdEndsOnFF:
    """ BBSConnection on FF with nothing to send (R31 V6): FQ, then end_conn() -> conn_disco() """
    def __init__(self, session):
        self.session = session
        self.got = b''

    def connection_rx(self, data):
        self.got += bytes(data)
        return True

    def connection_cron(self):
        if b'FF' in self.got:
            self.got = b''
            self.session.send_data(b'FQ\r', gui_echo=False)
            self.session.bbs_connection = None
            self.session.conn_disco()


def _session(with_prp: bool):
    cir = SimpleNamespace(state=2, tx_in=deque(), numtx=0, disc_wanted=False, txq=deque(), unacked=0)
    eng = _L4Engine(cir)
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                              end_connection=lambda conn: None)
    popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
    popt.get_routing_engine = lambda: eng
    popt.get_gui = lambda: None
    popt.get_bbs = lambda: None
    prp = _Prp() if with_prp else _DummyPRP()
    with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: prp), \
            mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())):
        s = NetRomL4Session(popt, 'MD2BBS', 'MD1NOD', port_id=0)
    s.circuit = cir
    s._incoming_conn = True
    return eng, s


class TestFqBeforeDisconnectOverL4(unittest.TestCase):
    def _ff_round(self, with_prp):
        eng, s = _session(with_prp)
        self.assertIs(s._has_prp, with_prp)
        s.bbs_connection = _FwdEndsOnFF(s)
        s.receive_netrom_data(b'FF\r')
        s.cron()
        s.cron()                                # a later round must not be needed, but must not hurt
        return eng

    def test_fq_goes_out_before_the_disconnect_with_prp(self):
        """ the live case: the L4 session had PRP (log: 'PRP Transport ... ax25_l3') """
        eng = self._ff_round(with_prp=True)
        self.assertEqual(eng.data_before_disc(), b'FQ\r')
        self.assertNotIn('refused', [k for k, _d in eng.events])
        self.assertEqual([k for k, _d in eng.events].count('disc'), 1)

    def test_fq_goes_out_before_the_disconnect_without_prp(self):
        eng = self._ff_round(with_prp=False)
        self.assertEqual(eng.data_before_disc(), b'FQ\r')
        self.assertEqual([k for k, _d in eng.events].count('disc'), 1)


class TestLastTextBeforeDisconnectOverL4(unittest.TestCase):
    """ the same pattern outside the BBS: a bye text right before conn_disco() (CLI quit) """

    def test_bye_text_goes_out_with_prp(self):
        eng, s = _session(with_prp=True)
        s.send_data(b'73, bye\r', gui_echo=False)
        s.conn_disco()
        s.cron()
        self.assertEqual(eng.data_before_disc(), b'73, bye\r')

    def test_long_bye_text_over_several_packets(self):
        eng, s = _session(with_prp=True)
        text = b'x' * (3 * int(s.parm_PacLen) + 7) + b'\r'
        s.send_data(text, gui_echo=False)
        s.conn_disco()
        for _ in range(10):
            s.cron()
            s.circuit.tx_in.clear()             # the L4 worker takes the data (window open again)
        self.assertEqual(eng.data_before_disc(), text)
        self.assertEqual([k for k, _d in eng.events].count('disc'), 1)
        self.assertNotIn('refused', [k for k, _d in eng.events])


if __name__ == '__main__':
    unittest.main()
