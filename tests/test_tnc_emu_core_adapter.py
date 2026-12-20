"""DEV-TNC T4: PoPT core adapter of the TNC2 emulator (channels as AX25Conn, events, incoming connects)."""
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.tnc_emu import core_adapter as ca
from ax25.ax25_ports.tnc_emu.core_adapter import PoptCoreAdapter, claim_incoming, tf_link_state, tf_event
from ax25.ax25_ports.tnc_emu.hostmode import HostReader, build_block
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST
from ax25.ax25_ports.tnc_emu.tf_text import (
    EV_CONNECTED, EV_DISCONNECTED, EV_BUSY, EV_FAILURE, EV_RESET_FM, EV_RESET_TO, EV_FRMR_FM,
)
from tests.tnc_emu_fake import FIXED_TS

RADIO = 1


class FakeBuf:
    def __init__(self):
        self.data = b''

    @property
    def length(self):
        return len(self.data)


class FakeConn:
    def __init__(self, state=2):
        self.l3_state_id = state
        self.app_bind = None
        self.params = {}
        self.sent = []
        self.discos = 0
        self.n2 = 0
        self.parm_PacLen = 100
        self.tx_buf_rawData = FakeBuf()
        self.tx_buf_unACK = {}
        self.refuse_bind = False

    def set_app_bind(self, binder):
        if self.refuse_bind:
            return False
        self.app_bind = binder
        return True

    def app_params(self, **kwargs):
        self.params.update(kwargs)

    def send_data(self, data, gui_echo=True):
        self.sent.append(data)
        self.tx_buf_rawData.data += data
        return True

    def conn_disco(self):
        self.discos += 1
        if self.discos >= 2 or self.l3_state_id == 2:
            self.l3_state_id = 0

    # L2 thread side helpers
    def event(self, kind, info=None):
        self.app_bind.on_event(self, kind, info)

    def rx(self, data):
        self.app_bind.on_rx(self, data)


class FakePopt:
    def __init__(self):
        self.out_calls = []
        self.ui = []
        self.next_conn = None
        popt = self

        class CM:
            def new_outgoing_connection(self, **kwargs):
                popt.out_calls.append(kwargs)
                conn = popt.next_conn if popt.next_conn is not None else FakeConn()
                popt.next_conn = None
                if conn is False:
                    return False, 'Busy'
                return conn, 'ok'

        class Port:
            def send_UI_frame(self, own_call, add_str, text):
                popt.ui.append((own_call, add_str, text))
                return True

        self.connection_manager = CM()
        self.port_manager = SimpleNamespace(ax25_ports={RADIO: Port()})


class Rig:
    """ Session in hostmode + real PoptCoreAdapter + fake PoPT. """

    def __init__(self, channels=4, mycalls=('MD1ABC',)):
        self.popt = FakePopt()
        self.adapter = PoptCoreAdapter(self.popt, RADIO, mycalls)
        self.session = TncSession(self.adapter, {'channels': channels, 'start_mode': MODE_HOST,
                                                 'mycalls': list(mycalls)}, clock=lambda: FIXED_TS)
        self.session.client_connected(True)
        self.reader = HostReader()
        self.adapter.register()
        self.step()

    def step(self):
        self.adapter.process_events(self.session)

    def cmd(self, channel, text):
        self.session.feed(build_block(channel, True, text.encode()))
        out = self.reader.feed(self.session.take_output())
        assert len(out) == 1, out
        return out[0]

    def data(self, channel, payload):
        self.session.feed(build_block(channel, False, payload))
        return self.reader.feed(self.session.take_output())

    def close(self):
        self.adapter.unregister()


class TestMapping(unittest.TestCase):
    def test_link_state(self):
        self.assertEqual([tf_link_state(s) for s in range(17)],
                         [0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])

    def test_events(self):
        self.assertEqual(tf_event('connected', {}), EV_CONNECTED)
        self.assertEqual(tf_event('disconnected', {'dir': 'to'}), EV_DISCONNECTED)
        self.assertEqual(tf_event('disconnected', {'reason': 'busy'}), EV_BUSY)
        self.assertEqual(tf_event('disconnected', {'reason': 'failed'}), EV_FAILURE)
        self.assertEqual(tf_event('reset', 'to'), EV_RESET_TO)
        self.assertEqual(tf_event('reset', {'dir': 'fm'}), EV_RESET_FM)
        self.assertEqual(tf_event('frmr', None), EV_FRMR_FM)
        self.assertIsNone(tf_event('something', None))


class TestOutgoing(unittest.TestCase):
    def setUp(self):
        self.r = Rig()
        self.r.cmd(0, 'I MD1ABC')

    def tearDown(self):
        self.r.close()

    def connect(self, channel=1):
        conn = FakeConn()
        self.r.popt.next_conn = conn
        self.assertEqual(self.r.cmd(channel, 'C MD2XYZ MD3DIG'), (channel, 0, b''))
        return conn

    def test_connect_builds_service_connection(self):
        self.r.cmd(1, 'N 7')
        conn = self.connect()
        call = self.r.popt.out_calls[-1]
        self.assertEqual((call['dest_call'], call['own_call'], call['via_calls'], call['port_id']),
                         ('MD2XYZ', 'MD1ABC', ['MD3DIG'], RADIO))
        self.assertTrue(call['exclusive'] and call['is_service'])
        self.assertIsNotNone(conn.app_bind)
        self.assertEqual(conn.params, {'n2': 7, 'maxframe': 2, 'irtt_ms': 5000, 't2_s': 1.5, 't3_s': 180.0})

    def test_status_and_data_flow(self):
        conn = self.connect()
        conn.l3_state_id = 5
        conn.event('connected', {})
        conn.rx(b'hello\r')
        self.assertEqual(self.r.cmd(1, 'G'), (1, 0, b''))      # nothing before the port thread ran
        self.r.step()
        self.assertEqual(self.r.cmd(1, 'G'), (1, 3, b'(1) CONNECTED to MD2XYZ via MD3DIG'))
        self.assertEqual(self.r.cmd(1, 'G'), (1, 7, b'hello\r'))
        self.assertEqual(self.r.data(1, b'answer\r'), [(1, 0, b'')])
        self.assertEqual(conn.sent, [b'answer\r'])
        self.assertEqual(self.r.cmd(1, 'L'), (1, 1, b'0 0 1 0 0 4'))

    def test_tx_limit(self):
        conn = self.connect()
        conn.l3_state_id = 5
        self.r.adapter.tx_limit = 10
        self.assertEqual(self.r.data(1, b'12345678'), [(1, 0, b'')])
        self.assertEqual(self.r.data(1, b'xyz'), [(1, 2, b'TNC BUSY - LINE IGNORED')])

    def test_busy(self):
        conn = self.connect()
        conn.event('disconnected', {'reason': 'busy', 'dir': 'fm'})
        self.r.step()
        self.assertEqual(self.r.cmd(1, 'G'), (1, 3, b'(1) BUSY fm MD2XYZ via MD3DIG'))
        self.assertEqual(self.r.cmd(1, 'C'), (1, 1, b'CHANNEL NOT CONNECTED'))
        self.assertNotIn(1, self.r.adapter.binders)

    def test_disconnect_twice_is_hard(self):
        conn = self.connect()
        conn.l3_state_id = 5
        self.r.cmd(1, 'D')
        self.assertEqual(conn.discos, 1)
        self.r.cmd(1, 'D')
        self.assertEqual(conn.discos, 2)

    def test_core_refuses(self):
        self.r.popt.next_conn = False
        self.assertEqual(self.r.cmd(1, 'C MD2XYZ'), (1, 2, b'TNC BUSY - LINE IGNORED'))
        conn = FakeConn()
        conn.refuse_bind = True
        self.r.popt.next_conn = conn
        self.assertEqual(self.r.cmd(1, 'C MD2XYZ'), (1, 2, b'TNC BUSY - LINE IGNORED'))
        self.assertEqual(conn.l3_state_id, 0)

    def test_set_params_on_running_link(self):
        conn = self.connect()
        self.r.cmd(1, 'O 5')
        self.assertEqual(conn.params['maxframe'], 5)
        self.r.cmd(1, '@T3 500')        # global value, applies to new links
        self.assertEqual(conn.params['t3_s'], 180.0)

    def test_qres_drops_links(self):
        conn = self.connect()
        conn.l3_state_id = 5
        self.r.session.feed(build_block(0, True, b'QRES'))
        self.assertEqual(conn.l3_state_id, 0)
        self.assertEqual(self.r.adapter.binders, {})
        conn.rx(b'late')                # late event of the old link is ignored
        self.r.step()

    def test_ui_on_channel_0(self):
        self.r.cmd(0, 'C MD2BCN MD3DIG')
        self.assertEqual(self.r.data(0, b'beacon'), [(0, 0, b'')])
        self.assertEqual(self.r.popt.ui, [('MD1ABC', 'MD2BCN MD3DIG', b'beacon')])


class TestIncoming(unittest.TestCase):
    def setUp(self):
        self.r = Rig(channels=2)

    def tearDown(self):
        self.r.close()

    def incoming(self, call='MD2XYZ', digis=('MD3DIG',), own='MD1ABC'):
        binder = claim_incoming(RADIO, own, call, list(digis))
        if binder is None:
            return None, None
        conn = FakeConn(state=5)
        self.assertTrue(binder.attach(conn))
        return binder, conn

    def test_accept_and_connected_event_from_attach(self):
        binder, conn = self.incoming()
        self.assertIsNotNone(binder)
        conn.rx(b'hi')
        self.r.step()
        self.assertEqual(self.r.cmd(1, 'G'), (1, 3, b'(1) CONNECTED to MD2XYZ via MD3DIG'))
        self.assertEqual(self.r.cmd(1, 'G'), (1, 7, b'hi'))
        self.assertEqual(self.r.cmd(1, 'I'), (1, 1, b'MD1ABC'))

    def test_unknown_call_or_port(self):
        self.assertIsNone(claim_incoming(RADIO, 'MD9ZZZ', 'MD2XYZ'))
        self.assertIsNone(claim_incoming(RADIO + 1, 'MD1ABC', 'MD2XYZ'))

    def test_slots_limit_and_connect_request(self):
        self.assertIsNotNone(self.incoming('MD2AAA')[0])
        self.assertIsNotNone(self.incoming('MD2BBB')[0])
        self.assertIsNone(self.incoming('MD2CCC')[0])          # both channels taken (before the step)
        self.r.step()
        self.assertEqual(self.r.cmd(0, 'G'), (0, 3, b'CONNECT REQUEST fm MD2CCC via MD3DIG'))
        self.assertEqual(self.r.cmd(0, 'Y'), (0, 1, b'2 (2)'))

    def test_y_limits_slots(self):
        self.r.cmd(0, 'Y 0')
        self.r.step()
        self.assertIsNone(self.incoming()[0])

    def test_no_client_no_slots(self):
        self.r.session.client_connected(False)
        self.r.step()
        self.assertIsNone(self.incoming()[0])
        self.r.step()
        self.assertFalse(self.r.session.table.ch0_status)        # no message without client

    def test_session_rejects_late(self):
        binder = claim_incoming(RADIO, 'MD1ABC', 'MD2XYZ')
        self.r.session.client_connected(False)                  # client gone before the step
        self.r.step()
        conn = FakeConn(state=5)
        binder.attach(conn)
        self.assertEqual(conn.l3_state_id, 0)

    def test_attach_failed_before_step(self):
        """ review R19f TNC-S2: the port could not bind; no channel for a link that does not exist """
        binder = claim_incoming(RADIO, 'MD1ABC', 'MD2XYZ')
        binder.attach_failed()
        self.r.step()
        self.assertEqual(self.r.cmd(1, 'G'), (1, 0, b''))
        self.assertEqual(self.r.session.free_links(), 2)

    def test_attach_failed_after_step(self):
        binder = claim_incoming(RADIO, 'MD1ABC', 'MD2XYZ')
        self.r.step()                                           # channel 1 given to the link
        binder.attach_failed()
        self.r.step()
        self.assertEqual(self.r.cmd(1, 'G'), (1, 3, b'(1) LINK FAILURE with MD2XYZ'))
        self.assertEqual(self.r.session.free_links(), 2)

    def test_rx_queue_full_cuts_link(self):
        """ review R19f TNC-S3: RX data that cannot be queued is not dropped silently """
        from ax25.ax25_ports.tnc_emu import core_adapter as mod
        binder, conn = self.incoming()
        for _ in range(mod.RX_QUEUE_MAX):
            self.r.adapter._events.put_nowait(('noop',))
        conn.rx(b'lost')
        self.assertTrue(binder.overflow)
        self.assertEqual(conn.l3_state_id, 0)                   # cut
        conn.rx(b'more')                                        # no second disconnect, no queue entry
        self.assertTrue(self.r.adapter.put(('event', binder, 'disconnected', {})))   # room for events

    def test_event_errors_do_not_escape(self):
        binder, conn = self.incoming()
        self.r.adapter.put(('event', binder, 'connected', {}))
        orig = self.r.session.on_link_event
        self.r.session.on_link_event = None                     # broken handler
        self.r.step()
        self.r.session.on_link_event = orig


class TestRegistry(unittest.TestCase):
    def test_register_unregister(self):
        a = PoptCoreAdapter(FakePopt(), 7, ['MD1ABC'])
        a.register()
        self.assertIn(a, ca._registry[7])
        a.unregister()
        self.assertNotIn(7, ca._registry)


if __name__ == '__main__':
    unittest.main()
