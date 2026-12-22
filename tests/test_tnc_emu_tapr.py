"""DEV-TNC T10: TAPR interface of the TNC2 emulator (cmd:, converse, transparent, core commands)."""
import unittest

from ax25.ax25_ports.tnc_emu.config import START_MODES, normalize_tnc2emu_cfg
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_KISS, MODE_TAPR
from ax25.ax25_ports.tnc_emu.tapr import PROMPT, SUB_CMD, SUB_CONV, SUB_TRANS, GUARD_S
from ax25.ax25_ports.tnc_emu.tf_text import EV_CONNECTED, EV_DISCONNECTED, EV_FAILURE, EV_BUSY
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS


class FakeKiss:
    def __init__(self):
        self.data = b''

    def feed(self, data):
        self.data += data


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TaprBase(unittest.TestCase):
    kiss = None

    def setUp(self):
        self.a = FakeAdapter()
        self.mono = Clock()
        self.s = TncSession(self.a, {'channels': 4, 'start_mode': 'tapr', 'mycalls': ['MD1ABC', 'MD1ABD']},
                            clock=lambda: FIXED_TS, mono=self.mono, kiss_handler=self.kiss)
        self.s.client_connected(True)
        self.signon = self.s.take_output()

    def line(self, text) -> bytes:
        if isinstance(text, str):
            text = text.encode('latin-1')
        self.s.feed(text + b'\r')
        return self.s.take_output()

    def connect(self, call='MD2XYZ'):
        self.line('MYCALL MD1ABC')
        self.line(f'CONNECT {call}')
        self.s.on_link_event(1, EV_CONNECTED, call)
        return self.s.take_output()


class TestTaprCommands(TaprBase):
    def test_signon_and_prompt(self):
        self.assertEqual(self.s.mode, MODE_TAPR)
        self.assertTrue(self.signon.endswith(b'\r\n' + PROMPT))
        self.assertIn(b'PoPT TNC2-Emulator', self.signon)
        self.assertEqual(self.s.state.v['Y'], 1)

    def test_unknown_command(self):
        self.assertEqual(self.line('FOO'), b'FOO\r\n?EH\r\n' + PROMPT)

    def test_empty_line_prompt(self):
        self.assertEqual(self.line(''), b'\r\n' + PROMPT)

    def test_mycall_show_set_was(self):
        self.assertIn(b'MYCALL NOCALL', self.line('MYCALL'))
        self.assertIn(b'was NOCALL', self.line('MY MD1ABC'))
        self.assertEqual(self.s.state.mycall, 'MD1ABC')
        self.assertIn(b'was MD1ABC', self.line('mycall md1abd'))
        self.assertEqual(self.s.state.mycall, 'MD1ABD')

    def test_mycall_not_allowed(self):
        self.assertIn(b'?INVALID CALLSIGN', self.line('MYCALL MD9ZZZ'))
        self.assertEqual(self.s.state.mycall, '')

    def test_abbreviations(self):
        self.assertIn(b'?EH', self.line('F 3'))                 # FRACK needs FR
        self.assertIn(b'was 10', self.line('RE 5'))             # RE = RETRY, not RESTART
        self.assertEqual(self.s.state.v['N'], 5)
        self.assertIn(b'was 25', self.line('TX 30'))            # TX = TXDELAY, T = TRANS
        self.assertEqual(self.s.state.v['T'], 30)
        self.assertIn(b'was 2', self.line('MA 4'))
        self.assertEqual(self.s.state.v['O'], 4)
        self.assertIn(b'?EH', self.line('RES'))                 # RESTART only in full

    def test_numbers_bad(self):
        self.assertIn(b'?bad parameter', self.line('MAXFRAME 9'))
        self.assertIn(b'?bad parameter', self.line('USERS 2'))
        self.assertIn(b'?bad parameter', self.line('PACLEN x'))
        self.assertEqual(self.s.state.v['O'], 2)

    def test_frack_seconds(self):
        self.assertIn(b'was 10', self.line('FRACK 3'))
        self.assertEqual(self.s.state.v['F'], 150)
        self.assertIn(b'FRACK 3', self.line('FRACK'))

    def test_flags(self):
        self.assertIn(b'was ON', self.line('ECHO OFF'))
        self.assertEqual(self.s.state.v['E'], 0)
        self.assertEqual(self.line('AUTOLF'), b'AUTOLF ON\r\n' + PROMPT)     # no echo now
        self.assertIn(b'?bad parameter', self.line('AUTOLF maybe'))
        self.line('MSTAMP ON')
        self.assertEqual(self.s.state.v['K'], 2)

    def test_monitor_flags(self):
        self.assertEqual(self.s.state.mon_flags, 'IU')
        self.line('MCOM ON')
        self.line('MCON ON')
        self.assertEqual(self.s.state.mon_flags, 'IUSC')
        self.line('MONITOR OFF')
        self.assertEqual(self.s.state.mon_flags, '')
        self.assertFalse(self.s.monitor_wanted())

    def test_unproto_and_converse_ui(self):
        self.line('MYCALL MD1ABC')
        self.assertIn(b'was CQ', self.line('UNPROTO MD2BCN VIA MD2DIG,MD3DIG'))
        self.assertIn(b'UNPROTO MD2BCN via MD2DIG MD3DIG', self.line('U'))
        self.line('K')
        self.assertEqual(self.s.tapr.sub, SUB_CONV)
        self.line('hallo')
        self.assertEqual(self.a.ui, [('MD1ABC', 'MD2BCN', ['MD2DIG', 'MD3DIG'], b'hallo\r')])
        out = self.s.feed(b'\x03') or self.s.take_output()
        self.assertTrue(out.endswith(PROMPT))
        self.assertEqual(self.s.tapr.sub, SUB_CMD)

    def test_converse_without_mycall(self):
        self.line('CONV')
        self.assertIn(b'?NO SOURCE CALLSIGN', self.line('x'))

    def test_ctext_cmsg(self):
        self.assertIn(b'?NO MESSAGE AVAILABLE', self.line('CMSG ON'))
        self.line('CTEXT Hallo hier MD1ABC')
        self.assertEqual(self.s.state.utext, b'Hallo hier MD1ABC')
        self.assertIn(b'was OFF', self.line('CMSG ON'))
        self.assertEqual(self.s.state.v['U'], 1)

    def test_display(self):
        out = self.line('DISP')
        for word in (b'MYCALL NOCALL', b'UNPROTO CQ', b'MONITOR ON', b'PACLEN 128', b'USERS 1', b'KISS OFF'):
            self.assertIn(word, out)

    def test_ctrl_c_cancels_line(self):
        self.s.feed(b'MYCA\x03')
        self.assertTrue(self.s.take_output().endswith(b'\r\n' + PROMPT))
        self.assertEqual(self.s.tapr.line, bytearray())

    def test_restart_cold(self):
        self.line('MYCALL MD1ABC')
        self.line('PACLEN 50')
        out = self.line('RESTART')
        self.assertEqual(out.count(PROMPT), 1)
        self.assertTrue(out.endswith(PROMPT))
        self.assertEqual(self.s.state.mycall, '')
        self.assertEqual(self.s.tapr.paclen, 128)
        self.assertEqual(self.a.resets, 1)


class TestTaprLinks(TaprBase):
    def test_connect_converse_disconnect(self):
        self.line('MYCALL MD1ABC')
        out = self.line('C MD2XYZ VIA MD2DIG')
        self.assertTrue(out.endswith(PROMPT))
        self.assertEqual(self.a.calls[0][:5], ('connect', 1, 'MD1ABC', 'MD2XYZ', ['MD2DIG']))
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ', ['MD2DIG'])
        out = self.s.take_output()
        self.assertIn(b'*** CONNECTED to MD2XYZ via MD2DIG', out)
        self.assertFalse(out.endswith(PROMPT))
        self.assertEqual(self.s.tapr.sub, SUB_CONV)
        self.line('Guten Tag')
        self.assertEqual(self.a.sent, [(1, b'Guten Tag\r')])
        self.s.on_rx_data(1, b'Antwort\r')
        self.assertIn(b'Antwort\r\n', self.s.take_output())
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ')
        out = self.s.take_output()
        self.assertIn(b'*** DISCONNECTED', out)
        self.assertTrue(out.endswith(PROMPT))
        self.assertEqual(self.s.tapr.sub, SUB_CMD)

    def test_connect_state_and_disconnect_cmd(self):
        self.assertIn(b'Link state is: DISCONNECTED', self.line('CONNECT'))
        self.assertIn(b'*** not connected', self.line('D'))
        self.connect()
        self.s.feed(b'\x03')
        self.s.take_output()
        self.assertIn(b'Link state is: CONNECTED to MD2XYZ', self.line('C'))
        self.line('DISC')
        self.assertIn(('disconnect', 1), self.a.calls)

    def test_failure_and_busy_texts(self):
        self.line('MYCALL MD1ABC')
        self.line('C MD2XYZ')
        self.s.on_link_event(1, EV_FAILURE, 'MD2XYZ')
        self.assertIn(b'*** retry count exceeded\r\n*** DISCONNECTED', self.s.take_output())
        self.line('C MD2XYZ')
        self.s.on_link_event(1, EV_BUSY, 'MD2XYZ')
        self.assertIn(b'*** MD2XYZ busy\r\n*** DISCONNECTED', self.s.take_output())

    def test_incoming_connect_one_stream(self):
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2XYZ'), 1)
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ')
        self.assertEqual(self.s.tapr.sub, SUB_CONV)
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD3XYZ'), 0)      # USERS 1
        self.assertIn(b'*** CONNECT REQUEST fm MD3XYZ', self.s.take_output())

    def test_paclen_split(self):
        self.line('PACLEN 4')
        self.connect()
        self.line('abcdefghij')
        self.assertEqual(self.a.sent, [(1, b'abcd'), (1, b'efgh'), (1, b'ij\r')])

    def test_monitor_in_cmd_mode_not_while_connected(self):
        self.s.on_monitor('U', ['MD2A', 'CQ'], 'fm MD2A to CQ ctl UI^ pid F0', b'beacon')
        out = self.s.take_output()
        self.assertIn(b'MD2A>CQ:beacon\r\n', out)             # TNC-2 format (Fehlerjagd R42 F2)
        self.assertTrue(out.endswith(PROMPT))
        self.connect()
        self.s.on_monitor('U', ['MD2A', 'CQ'], 'fm MD2A to CQ ctl UI^ pid F0', b'beacon')
        self.assertNotIn(b'beacon', self.s.take_output())                    # MCON OFF


class TestTaprTransparent(TaprBase):
    def test_trans_data_and_exit(self):
        self.connect()
        self.s.feed(b'\x03')
        self.line('T')
        self.assertEqual(self.s.tapr.sub, SUB_TRANS)
        self.a.sent.clear()
        self.s.feed(b'a\x03b\r')                         # ^C inside data stays data
        self.assertEqual(b''.join(d for _c, d in self.a.sent), b'a\x03b\r')
        self.a.sent.clear()
        self.mono.now += GUARD_S + 0.5
        self.s.feed(b'\x03\x03\x03')
        self.assertEqual(self.a.sent, [])
        self.assertEqual(self.s.tapr.sub, SUB_CMD)
        self.assertTrue(self.s.take_output().endswith(PROMPT))

    def test_trans_two_ctrl_c_are_data(self):
        self.connect()
        self.s.feed(b'\x03')
        self.line('TRANS')
        self.a.sent.clear()
        self.mono.now += 5
        self.s.feed(b'\x03\x03x')
        self.assertEqual(b''.join(d for _c, d in self.a.sent), b'\x03\x03x')
        self.assertEqual(self.s.tapr.sub, SUB_TRANS)

    def test_trans_no_echo_no_monitor(self):
        self.connect()
        self.s.feed(b'\x03')
        self.line('MCON ON')
        self.line('TRANS')
        self.s.take_output()
        self.s.feed(b'xyz')
        self.s.on_monitor('U', ['MD2A', 'CQ'], 'fm MD2A to CQ ctl UI^ pid F0', b'beacon')
        self.s.on_rx_data(1, b'r\r')
        self.assertEqual(self.s.take_output(), b'r\r')

    def test_link_down_ends_trans(self):
        self.connect()
        self.s.feed(b'\x03')
        self.line('TRANS')
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ')
        self.assertEqual(self.s.tapr.sub, SUB_CMD)
        self.assertTrue(self.s.take_output().endswith(PROMPT))


class TestTaprKiss(TaprBase):
    kiss = FakeKiss()

    def setUp(self):
        TestTaprKiss.kiss = FakeKiss()
        super().setUp()

    def test_kiss_on_restart(self):
        self.assertIn(b'was OFF', self.line('KISS ON'))
        self.s.feed(b'RESTART\r\xc0\x00ab\xc0')
        self.assertEqual(self.s.mode, MODE_KISS)
        self.assertEqual(self.s.kiss_handler.data, b'\xc0\x00ab\xc0')
        self.s.take_output()
        self.s.leave_kiss()
        self.assertEqual(self.s.mode, MODE_TAPR)
        out = self.s.take_output()
        self.assertIn(b'PoPT TNC2-Emulator', out)
        self.assertTrue(out.endswith(PROMPT))
        self.assertFalse(self.s.tapr.kiss_on)

    def test_kissm(self):
        self.line('KISSM')
        self.assertEqual(self.s.mode, MODE_KISS)


class TestTaprNoKiss(TaprBase):
    def test_kiss_refused_without_handler(self):
        self.line('KISS ON')
        self.assertIn(b'?KISS not available', self.line('RESTART'))
        self.assertEqual(self.s.mode, MODE_TAPR)
        self.assertIn(b'?KISS not available', self.line('KISSM'))


class TestTaprConfig(unittest.TestCase):
    def test_start_mode_choice(self):
        self.assertIn('tapr', START_MODES)
        self.assertEqual(normalize_tnc2emu_cfg({'start_mode': 'tapr'})['start_mode'], 'tapr')


if __name__ == '__main__':
    unittest.main()
