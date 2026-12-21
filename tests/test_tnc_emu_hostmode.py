"""DEV-TNC T1: WA8DED hostmode core of the TNC2 emulator (framing, poll, XHOST, mode changes)."""
import unittest

from ax25.ax25_ports.tnc_emu.hostmode import (
    HostParser, HostReader, build_block, resp_data, resp_text, resp_xhost,
)
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST, MODE_TERMINAL
from ax25.ax25_ports.tnc_emu.tf_text import (
    EV_CONNECTED, EV_DISCONNECTED, EV_FRMR_FM, stamp_text,
)
from tests.tnc_emu_fake import FakeAdapter, HostClient, FIXED_TS


class TestHostParser(unittest.TestCase):
    def test_single_block(self):
        blocks = HostParser().feed(b'\x00\x01\x00G')
        self.assertEqual(len(blocks), 1)
        self.assertEqual((blocks[0].channel, blocks[0].is_cmd, blocks[0].data), (0, True, b'G'))

    def test_length_byte_255_is_256_bytes(self):
        payload = bytes(range(256))
        blocks = HostParser().feed(b'\x03\x00\xff' + payload)
        self.assertEqual(blocks[0].data, payload)
        self.assertFalse(blocks[0].is_cmd)

    def test_split_feed(self):
        parser = HostParser()
        raw = build_block(2, False, b'hello')
        out = []
        for i in range(len(raw)):
            out += parser.feed(raw[i:i + 1])
            if i < len(raw) - 1:
                self.assertTrue(parser.in_block)
        self.assertEqual([b.data for b in out], [b'hello'])
        self.assertFalse(parser.in_block)

    def test_several_blocks_in_one_feed(self):
        raw = build_block(0, True, b'G') + build_block(1, True, b'L') + build_block(1, False, b'x')
        self.assertEqual([b.data for b in HostParser().feed(raw)], [b'G', b'L', b'x'])

    def test_kind_other_than_one_is_data(self):
        self.assertFalse(HostParser().feed(b'\x01\x05\x00a')[0].is_cmd)

    def test_timeout_drops_stale_block(self):
        now = [100.0]
        parser = HostParser(timeout=2, clock=lambda: now[0])
        self.assertEqual(parser.feed(b'\x00\x01'), [])
        now[0] = 103.0
        blocks = parser.feed(b'\x00\x01\x00G')
        self.assertEqual([b.data for b in blocks], [b'G'])

    def test_timeout_off_completes_block(self):
        now = [100.0]
        parser = HostParser(clock=lambda: now[0])
        parser.feed(b'\x00\x01')
        now[0] = 1000.0
        blocks = parser.feed(b'\x00\x01\x00G')
        self.assertEqual(blocks[0].data, b'\x01')      # TF just completes the block
        self.assertTrue(parser.in_block)


class TestResponses(unittest.TestCase):
    def test_text_zero_byte_replaced(self):
        self.assertEqual(resp_text(1, 1, 'a\x00b'), b'\x01\x01a.b\x00')

    def test_data_limits(self):
        self.assertEqual(resp_data(1, 7, b'x'), b'\x01\x07\x00x')
        with self.assertRaises(ValueError):
            resp_data(1, 7, b'')
        with self.assertRaises(ValueError):
            resp_data(1, 7, bytes(257))

    def test_xhost(self):
        self.assertEqual(resp_xhost([]), b'\xff\x01\x00')
        self.assertEqual(resp_xhost([1, 3]), b'\xff\x01\x01\x03\x00')

    def test_reader_round_trip(self):
        raw = b'\x00\x00' + resp_text(0, 2, 'X') + resp_data(3, 7, b'ab')
        self.assertEqual(HostReader().feed(raw), [(0, 0, b''), (0, 2, b'X'), (3, 7, b'ab')])


class TestHostCommands(unittest.TestCase):
    def setUp(self):
        self.c = HostClient({'channels': 4})

    def test_spec_examples(self):
        self.assertEqual(self.c.one(0, 'U0'), (0, 0, b''))
        self.assertEqual(self.c.raw(b'\x00\x01\x00M'), [(0, 1, b'N')])
        self.assertEqual(self.c.raw(b'\x00\x01\x00%'), [(0, 2, b'INVALID COMMAND: %')])

    def test_empty_command_is_ok(self):
        self.assertEqual(self.c.one(0, ' '), (0, 0, b''))

    def test_control_char_command(self):
        self.assertEqual(self.c.one(1, b'\x01\x01\x01'), (1, 2, b'INVALID COMMAND: ^A'))

    def test_resync_with_ctrl_a(self):
        # the client lost sync after "00 00 FF" and sends single ^A bytes until an answer comes
        out = self.c.raw(b'\x00\x00\xff' + b'x' * 10)
        self.assertEqual(out, [])
        answers = []
        for _ in range(300):
            answers += self.c.raw(b'\x01')
            if answers:
                break
        self.assertEqual(len(answers), 1)
        # afterwards the stream is in sync again
        self.assertEqual(self.c.one(0, 'G'), (0, 0, b''))

    def test_ctrl_a_block_is_command_on_channel_1(self):
        self.assertEqual(self.c.raw(b'\x01\x01\x01\x01\x01'), [(1, 2, b'INVALID COMMAND: ^A')])

    def test_invalid_channel(self):
        self.assertEqual(self.c.one(5, 'G'), (5, 2, b'INVALID CHANNEL NUMBER'))
        self.assertEqual(self.c.data(9, b'x'), [(9, 2, b'INVALID CHANNEL NUMBER')])

    def test_s_invalid_in_hostmode(self):
        self.assertEqual(self.c.one(1, 'S 1'), (1, 2, b'INVALID COMMAND: S'))

    def test_kiss_refused_in_hostmode(self):
        self.assertEqual(self.c.one(0, '@K'), (0, 2, b'INVALID EXTENDED COMMAND: K'))

    def test_g_invalid_value(self):
        self.assertEqual(self.c.one(0, 'G2'), (0, 2, b'INVALID VALUE: 2'))

    def test_l_channel_0_and_n(self):
        self.assertEqual(self.c.one(0, 'L'), (0, 1, b'0 0'))
        self.assertEqual(self.c.one(2, 'L'), (2, 1, b'0 0 0 0 0 0'))

    def test_l_counts(self):
        s = self.c.session
        s.on_link_event(1, EV_CONNECTED, 'MD2XYZ')
        s.on_rx_data(1, b'abc')
        s.on_rx_data(1, b'def')
        self.assertEqual(self.c.one(1, 'L'), (1, 1, b'1 2 0 0 0 0'))

    def test_jhost_query(self):
        self.assertEqual(self.c.one(0, 'JHOST'), (0, 1, b'1'))

    def test_jhost0_acknowledged_then_terminal(self):
        self.assertEqual(self.c.one(0, 'JHOST0'), (0, 0, b''))
        self.assertEqual(self.c.session.mode, MODE_TERMINAL)

    def test_jhost_invalid_value(self):
        self.assertEqual(self.c.one(0, 'JHOST 3'), (0, 2, b'INVALID VALUE: 3'))

    def test_qres_no_answer_and_cold_start(self):
        self.c.one(0, 'I MD1ABC')
        self.c.one(0, 'K1')
        self.assertEqual(self.c.cmd(0, 'QRES'), [])
        self.assertEqual(self.c.adapter.resets, 1)
        self.assertEqual(self.c.session.mode, MODE_HOST)
        self.assertEqual(self.c.one(0, 'I'), (0, 1, b''))
        self.assertEqual(self.c.one(0, 'K'), (0, 1, ('0 ' + stamp_text(FIXED_TS)).encode()))

    def test_qres_to_terminal_start_mode(self):
        c = HostClient({'start_mode': MODE_TERMINAL})
        c.session.feed(b'\x1bJHOST1\r')
        c.session.take_output()
        self.assertEqual(c.session.mode, MODE_HOST)
        c.session.feed(build_block(0, True, b'QRES'))
        self.assertEqual(c.session.mode, MODE_TERMINAL)
        self.assertTrue(c.session.take_output().startswith(b'PoPT TNC2-Emulator'))

    def test_bytes_after_jhost0_go_to_terminal(self):
        self.c.session.feed(build_block(0, True, b'JHOST0') + b'\x1bJHOST1\r')
        self.assertEqual(self.c.session.mode, MODE_HOST)

    def test_y_display(self):
        self.c.session.on_link_event(2, EV_CONNECTED, 'MD2XYZ')
        self.assertEqual(self.c.one(0, 'Y'), (0, 1, b'4 (1)'))


class TestPoll(unittest.TestCase):
    def setUp(self):
        self.c = HostClient({'channels': 4})
        self.s = self.c.session

    def test_empty_poll(self):
        self.assertEqual(self.c.one(0, 'G'), (0, 0, b''))
        self.assertEqual(self.c.one(3, 'G'), (3, 0, b''))

    def test_channel_order_status_and_data(self):
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ', ['MD3DIG'])
        self.s.on_rx_data(1, b'hello')
        self.assertEqual(self.c.one(1, 'G'), (1, 3, b'(1) CONNECTED to MD2XYZ via MD3DIG'))
        self.assertEqual(self.c.one(1, 'G'), (1, 7, b'hello'))
        self.assertEqual(self.c.one(1, 'G'), (1, 0, b''))

    def test_connected_reported_twice_counts_once(self):
        """ review R20a MUSS-1 (bind after setup + later state change): one message, one Ctext on air """
        self.c.one(0, 'U 1 hello')
        ch = self.s.incoming_connect('MD1ABC', 'MD2XYZ')
        sent = []
        self.s.adapter.send = lambda channel, data: sent.append((channel, data))
        self.s.on_link_event(ch, EV_CONNECTED, 'MD2XYZ')
        self.s.on_link_event(ch, EV_CONNECTED, 'MD2XYZ')
        self.assertEqual(self.c.one(ch, 'G'), (ch, 3, f'({ch}) CONNECTED to MD2XYZ'.encode()))
        self.assertEqual(self.c.one(ch, 'G'), (ch, 0, b''))
        self.assertEqual(len(sent), 1)

    def test_g0_and_g1_select_kind(self):
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ')
        self.s.on_rx_data(1, b'data')
        self.assertEqual(self.c.one(1, 'G0'), (1, 7, b'data'))
        self.assertEqual(self.c.one(1, 'G0'), (1, 0, b''))
        self.assertEqual(self.c.one(1, 'G1'), (1, 3, b'(1) CONNECTED to MD2XYZ'))

    def test_long_data_split_256(self):
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ')
        self.s.on_rx_data(1, bytes(300))
        self.c.one(1, 'G')
        self.assertEqual(len(self.c.one(1, 'G')[2]), 256)
        self.assertEqual(len(self.c.one(1, 'G')[2]), 44)

    def test_status_stamp_with_k1(self):
        self.c.one(0, 'K 1')
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ-3')
        text = '(1) DISCONNECTED fm MD2XYZ-3 - ' + stamp_text(FIXED_TS)
        self.assertEqual(self.c.one(1, 'G'), (1, 3, text.encode()))

    def test_frmr_text(self):
        self.s.on_link_event(2, EV_FRMR_FM, 'MD2XYZ', frmr=b'\x01\x02\x0a')
        self.assertEqual(self.c.one(2, 'G')[2], b'(2) FRAME REJECT fm MD2XYZ (01020A)')

    def test_frmr_text_modulo_128(self):
        """ EAX.25: the FRMR field has 5 bytes, all of them are shown (AX25>TNC-13) """
        self.s.on_link_event(2, EV_FRMR_FM, 'MD2XYZ', frmr=b'\x01\x02\x0a\x14\x03')
        self.assertEqual(self.c.one(2, 'G')[2], b'(2) FRAME REJECT fm MD2XYZ (01020A1403)')

    def test_monitor_code_5_then_6(self):
        self.c.one(0, 'M IUS')
        self.s.on_monitor('U', ['MD1ABC', 'MD2XYZ'], 'fm MD1ABC to MD2XYZ ctl UI^ pid F0', b'text')
        self.s.on_monitor('S', ['MD1ABC', 'MD2XYZ'], 'fm MD1ABC to MD2XYZ ctl RR1v')
        self.assertEqual(self.c.one(0, 'G'), (0, 5, b'fm MD1ABC to MD2XYZ ctl UI^ pid F0'))
        self.assertEqual(self.c.one(0, 'G'), (0, 6, b'text'))
        self.assertEqual(self.c.one(0, 'G'), (0, 4, b'fm MD1ABC to MD2XYZ ctl RR1v'))
        self.assertEqual(self.c.one(0, 'G'), (0, 0, b''))

    def test_monitor_rest_too_long(self):
        self.c.one(0, 'M U')
        self.s.on_monitor('U', ['MD1ABC'], 'fm MD1ABC to CQ ctl UI^ pid F0', bytes(300))
        self.c.one(0, 'G')
        self.assertEqual(self.c.one(0, 'G'), (0, 6, b'[frame too long]'))

    def test_ch0_status_before_monitor_g1(self):
        self.c.one(0, 'M U')
        self.c.one(0, 'Y 0')
        self.s.on_monitor('U', ['MD1ABC'], 'fm MD1ABC to CQ ctl UI^ pid F0', b'x')
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2XYZ', ['MD3DIG']), 0)
        self.assertEqual(self.c.one(0, 'G1'), (0, 3, b'CONNECT REQUEST fm MD2XYZ via MD3DIG'))
        self.assertEqual(self.c.one(0, 'G1'), (0, 0, b''))
        self.assertEqual(self.c.one(0, 'G')[1], 5)

    def test_monitor_flags_and_filter(self):
        self.s.on_monitor('U', ['MD1ABC'], 'x', b'1')       # M = N: nothing stored
        self.assertEqual(self.c.one(0, 'L'), (0, 1, b'0 0'))
        self.c.one(0, 'M U + MD2XYZ')
        self.assertEqual(self.c.one(0, 'M'), (0, 1, b'U + MD2XYZ'))
        self.s.on_monitor('U', ['MD1ABC', 'CQ'], 'a', b'1')
        self.s.on_monitor('U', ['MD1ABC', 'MD2XYZ-7'], 'b', b'1')
        self.s.on_monitor('I', ['MD1ABC', 'MD2XYZ'], 'c', b'1')
        self.assertEqual(self.c.one(0, 'L'), (0, 1, b'0 1'))
        self.c.one(0, 'M - MD2XYZ')
        self.s.on_monitor('U', ['MD1ABC', 'CQ'], 'd', b'1')
        self.s.on_monitor('U', ['MD2XYZ', 'CQ'], 'e', b'1')
        self.assertEqual(self.c.one(0, 'L'), (0, 1, b'0 2'))

    def test_monitor_stamp_k2(self):
        self.c.one(0, 'M S')
        self.c.one(0, 'K2')
        self.s.on_monitor('S', ['MD1ABC'], 'hdr')
        self.assertEqual(self.c.one(0, 'G')[2], ('hdr - ' + stamp_text(FIXED_TS)).encode())

    def test_xhost(self):
        self.assertEqual(self.c.raw(b'\xff\x01\x00G'), [(255, 1, b'')])
        self.s.on_link_event(3, EV_CONNECTED, 'MD2XYZ')
        self.c.one(0, 'M U')
        self.s.on_monitor('U', ['MD1ABC'], 'h', b'i')
        self.assertEqual(self.c.raw(b'\xff\x01\x00G'), [(255, 1, b'\x01\x04')])

    def test_no_events_without_client(self):
        self.s.client_connected(False)
        self.c.session.state.mon_flags = 'IUS'
        self.s.on_monitor('U', ['MD1ABC'], 'h', b'i')
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2XYZ'), 0)
        self.assertEqual(len(self.s.table.monitor), 0)
        self.assertFalse(self.s.table.ch0_status)


class TestConnections(unittest.TestCase):
    def setUp(self):
        self.c = HostClient({'channels': 4, 'mycalls': ['MD1ABC', 'MD1ABC-1']})
        self.a = self.c.adapter
        self.s = self.c.session

    def test_connect_needs_mycall(self):
        self.assertEqual(self.c.one(1, 'C MD2XYZ'), (1, 2, b'NO SOURCE CALLSIGN'))

    def test_mycall_must_be_allowed(self):
        self.assertEqual(self.c.one(0, 'I MD9OTH'), (0, 2, b'INVALID CALLSIGN'))
        self.assertEqual(self.c.one(0, 'I MD1ABC-1'), (0, 0, b''))
        self.assertEqual(self.c.one(3, 'I'), (3, 1, b'MD1ABC-1'))

    def test_connect_and_paths(self):
        self.c.one(0, 'I MD1ABC')
        self.assertEqual(self.c.one(1, 'C'), (1, 1, b'CHANNEL NOT CONNECTED'))
        self.assertEqual(self.c.one(1, 'C MD2XYZ v MD3DIG MD4DIG-2'), (1, 0, b''))
        name, ch, own, dest, digis, params = self.a.calls[-1]
        self.assertEqual((name, ch, own, dest, digis), ('connect', 1, 'MD1ABC', 'MD2XYZ', ['MD3DIG', 'MD4DIG-2']))
        self.assertEqual(params['n2'], 10)
        self.assertEqual(self.c.one(1, 'C'), (1, 1, b'MD2XYZ via MD3DIG MD4DIG-2'))
        self.assertEqual(self.c.one(1, 'C MD5ZZZ'), (1, 2, b'CHANNEL ALREADY CONNECTED'))
        self.assertEqual(self.c.one(2, 'C MD2XYZ'), (2, 2, b'STATION ALREADY CONNECTED'))
        self.assertEqual(self.c.one(1, 'C MD2XYZ'), (1, 0, b''))      # same station: new route
        self.assertEqual(self.c.one(1, 'I MD1ABC-1'), (1, 2, b'NOT WHILE CONNECTED'))

    def test_connect_invalid(self):
        self.c.one(0, 'I MD1ABC')
        self.assertEqual(self.c.one(1, 'C MD2XYZ-16'), (1, 2, b'INVALID CALLSIGN'))
        self.assertEqual(self.c.one(1, 'C MD2XYZ D1 D2 D3 D4 D5 D6 D7 D8 D9'), (1, 2, b'INVALID CALLSIGN'))

    def test_connect_refused_by_core(self):
        self.c.one(0, 'I MD1ABC')
        self.a.refuse_connect = 'TNC BUSY - LINE IGNORED'
        self.assertEqual(self.c.one(1, 'C MD2XYZ'), (1, 2, b'TNC BUSY - LINE IGNORED'))
        self.assertEqual(self.c.one(1, 'C'), (1, 1, b'CHANNEL NOT CONNECTED'))

    def test_x0_blocks_transmissions(self):
        self.c.one(0, 'I MD1ABC')
        self.c.one(0, 'X 0')
        self.assertEqual(self.c.one(1, 'C MD2XYZ'), (1, 2, b'TNC BUSY - LINE IGNORED'))
        self.assertEqual(self.c.data(0, b'x'), [(0, 2, b'TNC BUSY - LINE IGNORED')])

    def test_ch0_destination_and_ui(self):
        self.assertEqual(self.c.data(0, b'x'), [(0, 2, b'NO SOURCE CALLSIGN')])
        self.c.one(0, 'I MD1ABC')
        self.assertEqual(self.c.one(0, 'C'), (0, 1, b'CQ'))
        self.c.one(0, 'C MD2BCN via MD3DIG')
        self.assertEqual(self.c.data(0, b'beacon'), [(0, 0, b'')])
        self.assertEqual(self.a.ui, [('MD1ABC', 'MD2BCN', ['MD3DIG'], b'beacon')])

    def test_data_unconnected_dropped(self):
        self.assertEqual(self.c.data(2, b'x'), [(2, 0, b'')])
        self.assertEqual(self.a.sent, [])

    def test_data_connected_and_buffer_full(self):
        self.c.one(0, 'I MD1ABC')
        self.c.one(1, 'C MD2XYZ')
        self.assertEqual(self.c.data(1, b'abc'), [(1, 0, b'')])
        self.assertEqual(self.a.sent, [(1, b'abc')])
        self.a.buffer_full = True
        self.assertEqual(self.c.data(1, b'abc'), [(1, 2, b'TNC BUSY - LINE IGNORED')])

    def test_disconnect(self):
        self.assertEqual(self.c.one(0, 'D'), (0, 2, b'INVALID COMMAND: D'))
        self.assertEqual(self.c.one(1, 'D'), (1, 1, b'CHANNEL NOT CONNECTED'))
        self.c.one(0, 'I MD1ABC')
        self.c.one(1, 'C MD2XYZ')
        self.assertEqual(self.c.one(1, 'D'), (1, 0, b''))
        self.assertEqual(self.a.calls[-1], ('disconnect', 1))
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ')
        self.assertEqual(self.c.one(1, 'C'), (1, 1, b'CHANNEL NOT CONNECTED'))

    def test_channel_params_reset_after_disconnect(self):
        self.c.one(0, 'I MD1ABC')
        self.c.one(1, 'N 5')
        self.assertEqual(self.c.one(1, 'N'), (1, 1, b'5'))
        self.c.one(1, 'C MD2XYZ')
        self.assertEqual(self.a.calls[-1][5]['n2'], 5)
        self.c.one(1, 'O 4')
        self.assertEqual(self.a.params[-1], (1, {'maxframe': 4}))
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ')
        self.assertEqual(self.c.one(1, 'N'), (1, 1, b'10'))

    def test_incoming_connect_and_ctext(self):
        self.c.one(0, 'U 1 Hello from the emulator')
        ch = self.s.incoming_connect('MD1ABC', 'MD2XYZ', ['MD3DIG'])
        self.assertEqual(ch, 1)
        self.s.on_link_event(ch, EV_CONNECTED, 'MD2XYZ', ['MD3DIG'])
        self.assertEqual(self.a.sent, [(1, b'Hello from the emulator\r')])
        self.assertEqual(self.c.one(1, 'G'), (1, 3, b'(1) CONNECTED to MD2XYZ via MD3DIG'))
        self.assertEqual(self.c.one(1, 'I'), (1, 1, b'MD1ABC'))

    def test_incoming_connect_respects_y(self):
        self.c.one(0, 'Y 1')
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2XYZ'), 1)
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2QQQ'), 0)
        self.assertEqual(self.c.one(0, 'G'), (0, 3, b'CONNECT REQUEST fm MD2QQQ'))


class TestParameters(unittest.TestCase):
    def setUp(self):
        self.c = HostClient({'channels': 4})

    def test_defaults(self):
        for cmd, value in (('A', b'1'), ('E', b'1'), ('F', b'500'), ('N', b'10'), ('O', b'2'),
                           ('P', b'32'), ('T', b'25'), ('U', b'0'), ('W', b'10'), ('X', b'1'),
                           ('Z', b'3'), ('@T2', b'150'), ('@T3', b'18000'), ('@I', b'60')):
            self.assertEqual(self.c.one(0, cmd), (0, 1, value), cmd)

    def test_f_seconds_and_zero(self):
        self.assertEqual(self.c.one(0, 'F 3'), (0, 0, b''))
        self.assertEqual(self.c.one(0, 'F'), (0, 1, b'150'))
        self.assertEqual(self.c.one(0, 'F 0'), (0, 2, b'INVALID VALUE: 0'))

    def test_t_range(self):
        self.assertEqual(self.c.one(0, 'T 64'), (0, 0, b''))
        self.assertEqual(self.c.one(0, 'T 65'), (0, 2, b'INVALID VALUE: 65'))

    def test_non_digit_is_zero(self):
        self.assertEqual(self.c.one(0, 'O x'), (0, 2, b'INVALID VALUE: 0'))

    def test_u_text(self):
        self.assertEqual(self.c.one(0, 'U 1'), (0, 2, b'NO MESSAGE AVAILABLE'))
        self.assertEqual(self.c.one(0, 'U x'), (0, 2, b'INVALID PARAMETER'))
        self.assertEqual(self.c.one(0, 'U 1 ' + 'x' * 73), (0, 2, b'MESSAGE TOO LONG'))
        self.assertEqual(self.c.one(0, 'U 2 Hi'), (0, 0, b''))
        self.assertEqual(self.c.one(0, 'U'), (0, 1, b'2 Hi'))

    def test_m_invalid(self):
        self.assertEqual(self.c.one(0, 'M IX'), (0, 2, b'INVALID PARAMETER'))
        self.assertEqual(self.c.one(0, 'M IN'), (0, 2, b'INVALID PARAMETER'))

    def test_v_version(self):
        self.assertEqual(self.c.one(0, 'V')[1], 1)

    def test_ext_commands(self):
        self.assertEqual(self.c.one(0, '@S'), (0, 2, b'INVALID EXTENDED COMMAND: S'))
        self.assertEqual(self.c.one(1, '@S'), (1, 1, b'0'))
        self.assertEqual(self.c.one(0, '@Q'), (0, 2, b'INVALID EXTENDED COMMAND: Q'))
        self.assertEqual(self.c.one(0, '@V 1'), (0, 0, b''))
        self.assertEqual(self.c.one(0, '@B')[1], 1)

    def test_at_v_checks_calls(self):
        self.c.one(0, '@V 1')
        self.assertEqual(self.c.one(0, 'I ABCDEF'), (0, 2, b'INVALID CALLSIGN'))
        self.assertEqual(self.c.one(0, 'I MD1ABC'), (0, 0, b''))

    def test_radio_param_callback(self):
        seen = []
        c = HostClient({'radio_params': 'port'})
        c.session.cmds.on_radio_param = lambda k, v: seen.append((k, v))
        c.one(0, 'T 30')
        c.one(0, 'A 0')
        self.assertEqual(seen, [('T', 30)])

    def test_tf_defaults_from_config(self):
        c = HostClient({'tf_defaults': {'T': 40, 'Y': 99}, 'channels': 3})
        self.assertEqual(c.one(0, 'T'), (0, 1, b'40'))
        self.assertEqual(c.one(0, 'Y'), (0, 1, b'3 (0)'))


class TestSessionBasics(unittest.TestCase):
    def test_channel_count_limits(self):
        self.assertEqual(TncSession(FakeAdapter(), {'channels': 99}).channel_count, 27)
        self.assertEqual(TncSession(FakeAdapter(), {'channels': 0}).channel_count, 1)

    def test_default_is_terminal_with_signon(self):
        s = TncSession(FakeAdapter())
        s.client_connected(True)
        self.assertEqual(s.mode, MODE_TERMINAL)
        self.assertTrue(s.take_output().startswith(b'PoPT TNC2-Emulator'))


if __name__ == '__main__':
    unittest.main()
