"""
R73 (user, push blocker): "the Connect button must switch as soon as a connection attempt starts, so the attempt
can be cancelled". As PoPT dev did: a connection is on its channel from the start of the attempt (the
ConnectionManager gives it the channel in new_outgoing_connection / l4_connect / connect_outgoing), so the
'channels' snapshot has its row and the button shows red "Disconnect" (no state of its own for the setup).
Checked here with PoPT's real code:
- AX.25 (tests/node_e2e_sim: real AX25Port, AX25Conn, ConnectionManager; the target never answers): while the
  SABM is repeated the channel has its row and the window's real conn_btn_update_task draws red; chan.disconnect's
  conn_disco() cancels it (a DISC goes out, the connection is gone, the button green again); an attempt that
  runs out of retries frees the channel too.
- NET/ROM L4 (tests/test_routing_sim: real engines, L4): the disconnect of a circuit in LINK_SETUP (what
  NetRomL4Session.conn_disco calls) ends it at once, the session hears 'aborted'; a CONREQ never answered ends
  with 'failure'.
- Local link (connect_outgoing): it is up at once, no setup phase; its disconnect: tests/test_local_connect_n191.
Calls MD<n>xxx (the simulations' own).
"""
import cli  # noqa: F401  (test convention: import cli first)
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom.l4 import DISCONNECTED, LINK_SETUP
from core.ui_port import queries
from gui.guiMain import guiMain
from tests.node_e2e_sim import CALL_C, STATION, NodeSim
from tests.test_routing_sim import WIRE, RoutingSimBase


class Btn:
    def __init__(self):
        self.cfg = {'bg': 'green', 'text': 'Connect'}

    def cget(self, key):
        return self.cfg.get(key)

    def configure(self, **kw):
        self.cfg.update({k: v for k, v in kw.items() if k in ('bg', 'text')})


class TestAx25Setup(unittest.TestCase):
    def setUp(self):
        self.sim = NodeSim(mode='node', c_present=False, n2=3)
        self.addCleanup(self.sim.close)
        self.sim.a.closed = True                                    # only D's own connect on the channel
        self.core = SimpleNamespace(get_all_connections=self.sim.manager.get_all_connections, net_live=None)
        self.sent = []
        port = self.sim.ports[0]
        tx_out = port.tx_out

        def record(frame, ch=0):
            self.sent.append(frame.ctl_byte.flag)
            return tx_out(frame, ch)
        port.tx_out = record
        self.btn = Btn()
        self.win = SimpleNamespace(channel_index=1, _conn_btn=self.btn, disco_conn=object(),
                                   chBtn_frame=SimpleNamespace(ch_btn_status_update=mock.Mock()),
                                   toplevel_manager=SimpleNamespace(open_new_conn_win=object()))
        self.win.conn_btn_update_task = types.MethodType(guiMain.PoPT_GUI_Main.conn_btn_update_task, self.win)
        snap = mock.patch.object(guiMain, 'channel_snap', lambda owner, ch: queries._channels(self.core).get(ch))
        snap.start()
        self.addCleanup(snap.stop)

    def connect(self):
        conn, msg = self.sim.manager.new_outgoing_connection(dest_call=CALL_C, own_call=STATION, port_id=0,
                                                             exclusive=True, channel=1)
        self.assertTrue(conn, msg)
        return conn

    def button(self):
        self.win.conn_btn_update_task()
        return self.btn.cfg['bg'], self.btn.cfg['text']

    def test_attempt_shows_disconnect_and_cancels(self):
        conn = self.connect()
        self.sim.run_for(2)
        self.assertEqual(conn.l3_state_id, 2)                       # still waiting for the UA
        self.assertIn('SABM', self.sent)
        self.assertIn(1, queries._channels(self.core))
        self.assertEqual(self.button(), ('red', 'Disconnect'))
        self.sent.clear()
        conn.conn_disco()                                           # chan.disconnect / the button
        self.sim.run_for(3)
        self.assertIn('DISC', self.sent)
        self.assertNotIn('SABM', self.sent)                         # the attempt is over
        self.assertEqual(self.sim.d_conns(), [])                    # no zombie on the channel
        self.assertEqual(queries._channels(self.core), {})
        self.assertEqual(self.button(), ('green', 'Connect'))

    def test_attempt_that_fails_frees_the_channel(self):
        self.connect()
        self.sim.run_for(1)
        self.assertEqual(self.button(), ('red', 'Disconnect'))
        self.assertTrue(self.sim.run_until(lambda: not self.sim.d_conns(), max_s=300))
        self.assertEqual(queries._channels(self.core), {})
        self.assertEqual(self.button(), ('green', 'Connect'))


class TestL4Setup(RoutingSimBase):
    def circuit(self):
        self.advance(15)
        session = mock.Mock()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        self.assertEqual(cir.state, LINK_SETUP)
        return session, cir

    def test_disconnect_in_setup_aborts(self):
        session, cir = self.circuit()
        WIRE.clear()                                                # the CONREQ is still under way
        self.a.l4_disconnect(cir)                                   # NetRomL4Session.conn_disco with a circuit
        self.advance(1)
        self.a.dispatch_sessions()
        self.assertEqual(cir.state, DISCONNECTED)
        session.on_netrom_disconnect.assert_called_once_with('aborted')
        session.on_netrom_connected.assert_not_called()

    def test_unanswered_attempt_fails(self):
        session, cir = self.circuit()
        self.c._handle = lambda ev: None                            # the target node never answers
        for _ in range(20):
            self.advance(60)
            if cir.state == DISCONNECTED:
                break
        self.a.dispatch_sessions()
        self.assertEqual(cir.state, DISCONNECTED)
        session.on_netrom_disconnect.assert_called_once_with('failure')


if __name__ == '__main__':
    unittest.main()
