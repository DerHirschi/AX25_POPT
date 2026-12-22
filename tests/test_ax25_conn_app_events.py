"""
Link events for an app binding (TNC2 emulator, DEV-TNC): AX25Conn._emit_event calls
app_bind.on_event(conn, kind, info) for connected / disconnected / reset / frmr. Driven by the real state
machine in the two-station simulation (real frames, virtual clock). Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from test_ax25_l2_two_station_sim import Sim, SimConn


class Recorder:
    def __init__(self, fail=False):
        self.events = []
        self.fail = fail

    def on_event(self, conn, kind, info):
        self.events.append((conn.my_call_str, kind, info))
        if self.fail:
            raise RuntimeError('app broken')

    def of(self, call):
        return [(k, i) for c, k, i in self.events if c == call]


class TestAppEvents(unittest.TestCase):
    def setUp(self):
        self.rec = Recorder()
        patcher = mock.patch.object(SimConn, 'app_bind', self.rec, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _connect(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))

    def test_connect_and_disconnect(self):
        with Sim() as sim:
            self._connect(sim)
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=3000))
        self.assertEqual(self.rec.of('MD1AAA'), [('connected', {'dir': 'to'}),
                                                 ('disconnected', {'dir': 'to', 'reason': ''})])
        self.assertEqual(self.rec.of('MD2BBB'), [('connected', {'dir': 'fm'}),
                                                 ('disconnected', {'dir': 'fm', 'reason': ''})])

    def test_no_answer_is_failed(self):
        with Sim(with_b=False, n2=3) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed))
        self.assertEqual(self.rec.of('MD1AAA'), [('disconnected', {'dir': 'fm', 'reason': 'failed'})])

    def test_remote_reset(self):
        with Sim() as sim:
            self._connect(sim)
            sim.a.send_SABM()                   # A stays in state 5, B gets a SABM while connected
            self.assertTrue(sim.run_until(lambda: any(k == 'reset' for _c, k, _i in self.rec.events), max_ticks=200))
        self.assertIn(('reset', {'dir': 'fm'}), self.rec.of('MD2BBB'))
        self.assertEqual([k for k, _i in self.rec.of('MD2BBB')].count('connected'), 1)

    def test_own_reset_then_up_again_is_no_new_connected(self):
        with Sim() as sim:
            self._connect(sim)
            sim.a.change_l3_state(2)            # what S7/S9 do after N2: SABM, state 2
            sim.a.send_SABM()
            sim.a.set_T1()
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5, max_ticks=500))
        self.assertEqual([k for k, _i in self.rec.of('MD1AAA')], ['connected', 'reset'])
        self.assertIn(('reset', {'dir': 'to'}), self.rec.of('MD1AAA'))

    def test_frmr(self):
        with Sim() as sim:
            self._connect(sim)
            frame = SimpleNamespace(ctl_byte=SimpleNamespace(flag='FRMR', pf=False, cmd=False),
                                    data_bytes=bytearray(b'\x00' * 15 + b'\x11\x22\x33'))
            sim.b._l3_state_exec.state_rx_handle(frame)
        self.assertIn(('frmr', {'dir': 'fm', 'frmr': b'\x11\x22\x33'}), self.rec.of('MD2BBB'))

    def test_frmr_eax_whole_field(self):
        """ TNC>AX25-22: EAX.25 FRMR has 5 octets; before the event carried only the last 3 """
        from ax25.ax25_l2.ax25dec_enc import encode_frmr_info, frmr_info_of
        field = encode_frmr_info(b'\xaf\x00', 1, 2, False, w=True, x=True, modulo=128)
        self.assertEqual(len(field), 5)
        with Sim() as sim:
            self._connect(sim)
            frame = SimpleNamespace(ctl_byte=SimpleNamespace(flag='FRMR', pf=False, cmd=False),
                                    data_bytes=bytearray(b'\x00' * 15 + field), frmr_raw=field,
                                    frmr_info=frmr_info_of(field))
            sim.b._l3_state_exec.state_rx_handle(frame)
        events = [i for k, i in self.rec.of('MD2BBB') if k == 'frmr']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['frmr'], field)
        self.assertIn('V(S) 1, V(R) 2', events[0]['frmr_text'])

    def test_broken_app_does_not_stop_the_link(self):
        self.rec.fail = True
        with Sim() as sim:
            self._connect(sim)
            sim.a.tx_raw += b'hello'
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data) == b'hello', max_ticks=500))

    def test_bound_after_the_link_is_up_no_connected(self):
        """ review R20a: the emulator binds a link that is already up - later state changes (RNR, waiting
        for final, our own link reset) must not report 'connected' again """
        SimConn.app_bind = None
        with Sim() as sim:
            self._connect(sim)
            sim.a.app_bind = self.rec
            sim.a.change_l3_state(7)                # S7 waiting for final ...
            sim.a.change_l3_state(5)                # ... and back
            sim.a.change_l3_state(2)                # our link reset
            sim.a.send_SABM()
            sim.a.set_T1()
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5, max_ticks=500))
        self.assertEqual([k for k, _i in self.rec.of('MD1AAA')], ['reset'])

    def test_incoming_bound_after_the_constructor_no_connected(self):
        """ review R20a, the reported case: the constructor handles the SABM (state 5) before ChannelBinder
        binds; data to B with a lost RR (5 -> 7 -> 5) must not report 'connected' a second time """
        SimConn.app_bind = None
        with Sim() as sim:
            self._connect(sim)
            sim.b.app_bind = self.rec
            sim.b.change_l3_state(7)
            sim.b.change_l3_state(5)
            sim.a.tx_raw += b'hello' * 20
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= 100, max_ticks=3000))
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.b.closed, max_ticks=3000))
        self.assertEqual([k for k, _i in self.rec.of('MD2BBB')], ['disconnected'])

    def test_without_binding_nothing(self):
        SimConn.app_bind = None
        with Sim() as sim:
            self._connect(sim)
        self.assertEqual(self.rec.events, [])

    def test_emit_without_binding_attribute(self):
        conn = AX25Conn.__new__(AX25Conn)
        conn._emit_event('connected', {})          # older objects without app_bind: no error


if __name__ == '__main__':
    unittest.main()
