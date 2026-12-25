"""R63 (partner OpenBCM, live log 25.12., anonymised): a forward partner calls our node over NET/ROM
L4, 'C <BBS>' over the local link, opens with FF; the box has nothing: FQ and the box ends its side. The partner got
'*** Reconnected to <alias>:<node>' and our node prompt first and the FQ after them ('<node> (hh:mm:ss)>FQ').
Cause: the uplink handed the box's last data (FQ) into the L4 user's tx_buf_rawData (sent in its next cron), while
'Reconnected' and the prompt went out at once (CLI send_output -> send_data -> l4_send). Now the L4 session sends
what waits in its buffer before CLI text of a state change: the order of the wire is kept. Real NetRomL4Session as
the partner's way in, real LocalLinkSession pair, the engine's l4_send recorded. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l4_session import NetRomL4Session
from tests import test_routing_local_link as rl

PARTNER = 'MD6BOX-8'


def circuit(state=2):
    """ what the session and l4_backlog read of a NET/ROM circuit """
    return SimpleNamespace(state=state, tx_in=[], txq=[], unacked=0, numtx=0)


class TestFqBeforeReconnected(unittest.TestCase):
    setUp_base = rl.TestLocalLink.setUp

    def setUp(self):
        self.setUp_base()
        self.sent = []
        self.eng.l4_send = lambda circuit, data: self.sent.append(bytes(data)) or True
        user = NetRomL4Session(self.popt, dest_call=PARTNER, own_call='MD1NOD', incoming=True)
        user.circuit = circuit()
        self.cm.l4_sessions[user.uid] = user
        self.user = user

    def run_core(self, rounds=8):
        for _ in range(rounds):
            for s in list(self.cm.l4_sessions.values()):
                if not s.is_disco():
                    s.cron()

    def wire_out(self) -> bytes:
        return b''.join(self.sent)

    def test_fq_reaches_the_partner_before_reconnected(self):
        uplink, err = rl.local_link.connect(self.eng, self.user, 'BBS')
        self.assertEqual(err, '')
        self.user.LINK_Connection, self.user.is_link = uplink, True
        self.user.cli.change_cli_state(4)
        self.run_core()
        target = uplink._wire
        self.sent.clear()
        target.send_data(b'FQ\r')                   # BBSConnection._close(send_fq=True) ...
        target.conn_disco()                         # ... and the box ends its side at once
        self.run_core()
        out = self.wire_out()
        self.assertIn(b'FQ\r', out)
        self.assertIn(b'*** Reconnected to POPTNO:MD1NOD', out)
        self.assertLess(out.index(b'FQ\r'), out.index(b'Reconnected'), out)
        self.assertTrue(out.endswith(b'MD1NOD>'), out)
        self.assertEqual(out.count(b'FQ'), 1)

    def test_cli_text_keeps_the_buffer_order(self):
        self.user.tx_buf_rawData.buffer_write(b'first\r')
        self.user._set_cli_state(1, '\r*** Reconnected to X\r', True, False)
        self.run_core(1)
        self.assertEqual(self.wire_out(), b'first\r\r*** Reconnected to X\rMD1NOD>')

    def _l4_link(self):
        """ the partner (L4) linked on with another L4 session (node 'C <call>' over NET/ROM) """
        other = NetRomL4Session(self.popt, dest_call='MD7BOX', own_call='MD1NOD')
        other.circuit = circuit()
        self.user.LINK_Connection, self.user.is_link = other, True
        other.LINK_Connection, other.is_link = self.user, True
        return other

    def test_l4_link_text_before_cli_text(self):
        # K1 (NETROM>BBS-15): the linked L4 session's last text, not yet pulled by cron(), goes first
        other = self._l4_link()
        other.LINK_rx_buff.buffer_write(b'last\r')
        self.user._set_cli_state(1, '\r*** Reconnected to X\r', True, False)
        self.run_core(1)
        self.assertEqual(self.wire_out(), b'last\r\r*** Reconnected to X\rMD1NOD>')

    def test_l4_link_text_before_cli_text_with_unlink(self):
        other = self._l4_link()
        other.LINK_rx_buff.buffer_write(b'last\r')
        self.user._set_cli_state(1, '\r*** Reconnected to X\r', True, True)
        self.run_core(1)
        self.assertTrue(self.wire_out().startswith(b'last\r\r*** Reconnected'), self.wire_out())
        self.assertFalse(self.user.is_link)

    def test_circuit_down_buffer_stays(self):
        self.user.circuit = circuit(state=1)
        self.user.tx_buf_rawData.buffer_write(b'first\r')
        self.user._set_cli_state(1, '', False, False)
        self.assertEqual(self.user.tx_buf_rawData.length, 6)


if __name__ == '__main__':
    unittest.main()
