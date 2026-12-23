"""
KOORDINATION>TELNET-23 / PLAN-PROTOKOLL>TELNET-1: PRP over Telnet needs TRANSMIT-BINARY (RFC 856).

After the login the server accepts BINARY per direction: client -> PoPT the bytes go unchanged into the link (no
line editor: no CR/LF rule, no NUL drop, no BS/DEL, no 1024 split), only IAC IAC -> FF; PoPT -> client only FF is
doubled. In the login dialog BINARY stays refused. PRP runs on a Telnet link only with BINARY both ways.

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, encode_output, IAC, WILL, WONT, DO, DONT, OPT_BINARY
from tests.test_telnet_hardening import _ServerCase

ALL = bytes(range(256))
ALL_ESCAPED = ALL.replace(b'\xff', b'\xff\xff')


def cmd(c, opt=OPT_BINARY):
    return bytes((IAC, c, opt))


class TestDecoderBinary(unittest.TestCase):
    def test_refused_before_the_login(self):
        d = TelnetDecoder()
        _clean, answer = d.feed(cmd(WILL) + cmd(DO))
        self.assertEqual(answer, cmd(DONT) + cmd(WONT))
        self.assertFalse(d.rx_binary or d.tx_binary)

    def test_each_direction_on_its_own(self):
        d = TelnetDecoder()
        d.allow_binary(True)
        self.assertEqual(d.feed(cmd(WILL))[1], cmd(DO))
        self.assertEqual((d.rx_binary, d.tx_binary), (True, False))
        self.assertEqual(d.feed(cmd(DO))[1], cmd(WILL))
        self.assertEqual((d.rx_binary, d.tx_binary), (True, True))
        self.assertEqual(d.feed(cmd(WILL))[1], b'')                  # no answer to a repeat (RFC 854)
        self.assertEqual(d.feed(cmd(WONT))[1], cmd(DONT))
        self.assertEqual((d.rx_binary, d.tx_binary), (False, True))
        self.assertEqual(d.feed(cmd(DONT))[1], cmd(WONT))
        self.assertFalse(d.tx_binary)

    def test_refused_before_then_accepted_after_the_login(self):
        d = TelnetDecoder()
        self.assertEqual(d.feed(cmd(WILL))[1], cmd(DONT))
        d.allow_binary(True)
        self.assertEqual(d.feed(cmd(WILL))[1], cmd(DO))
        self.assertTrue(d.rx_binary)

    def test_parts_switch_at_the_byte_after_the_command(self):
        d = TelnetDecoder()
        d.allow_binary(True)
        parts, _answer = d.feed_parts(b'ab\r' + cmd(WILL) + b'\x00\r\n\xff\xff' + cmd(WONT) + b'cd\r')
        self.assertEqual(parts, [(False, b'ab\r'), (True, b'\x00\r\n\xff'), (False, b'cd\r')])

    def test_all_bytes_in_binary(self):
        d = TelnetDecoder()
        d.allow_binary(True)
        d.feed(cmd(WILL))
        parts, answer = d.feed_parts(ALL_ESCAPED)
        self.assertEqual((parts, answer), ([(True, ALL)], b''))

    def test_feed_stays_the_same_for_text(self):
        d = TelnetDecoder()
        self.assertEqual(d.feed(b'MD1ABC\r\n'), (b'MD1ABC\r\n', b''))
        self.assertEqual(d.feed_parts(b''), ([(False, b'')], b''))

    def test_encode_output_binary(self):
        self.assertEqual(encode_output(ALL, binary=True), ALL_ESCAPED)
        self.assertEqual(encode_output(b'a\rb\n', binary=True), b'a\rb\n')
        self.assertEqual(encode_output(b'a\rb\n'), b'a\r\nb\r\n')           # text mode unchanged


class TestServerBinary(_ServerCase):
    def _online(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertTrue(self.wait(lambda: self.port.sessions))
        return c, self.port.sessions[0]

    def _binary(self, c):
        c.send(cmd(WILL) + cmd(DO))
        self.assertIsNotNone(c.read_until(cmd(DO)))
        self.assertTrue(self.wait(lambda: self.port.sessions[0].binary))

    def _inputs_after(self, n0, size):
        self.assertTrue(self.wait(lambda: len(b''.join(self.port.inputs[n0:])) >= size, 5))
        return b''.join(self.port.inputs[n0:])

    def test_all_256_bytes_both_ways(self):
        c, session = self._online()
        self._binary(c)
        n0 = len(self.port.inputs)
        c.send(ALL_ESCAPED)
        self.assertEqual(self._inputs_after(n0, 256), ALL)
        session.send(ALL)
        got = c.read_until(b'\xfe\xff\xff', timeout=5)
        self.assertIsNotNone(got)
        self.assertTrue(got.endswith(ALL_ESCAPED), got[-40:])
        self.assertNotIn(b'\r\n\n', got)

    def test_long_binary_run_is_not_split_into_lines(self):
        c, _session = self._online()
        self._binary(c)
        n0 = len(self.port.inputs)
        data = (b'\x08\x7f\x00\r\n' + b'x' * 1500) * 3
        c.send(data)
        self.assertEqual(self._inputs_after(n0, len(data)), data)

    def test_login_dialog_refuses_binary(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(cmd(WILL) + cmd(DO))
        self.assertIsNotNone(c.read_until(cmd(DONT)))
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        n0 = len(self.port.inputs)
        c.send(b'AB\x08C\r\n')                       # text mode: line editor as before
        self.assertEqual(self._inputs_after(n0, 3), b'AC\r')
        self.assertFalse(self.port.sessions[0].binary)

    def test_half_typed_line_goes_first_when_binary_starts(self):
        """ PLAN-PROTOKOLL>TELNET-3 NIT: text typed half before WILL BINARY stayed in the line editor. """
        c, _session = self._online()
        n0 = len(self.port.inputs)
        c.send(b'ab' + cmd(WILL) + b'\x00cd')
        self.assertIsNotNone(c.read_until(cmd(DO)))
        self.assertEqual(self._inputs_after(n0, 5), b'ab\x00cd')

    def test_back_to_text_mode(self):
        c, _session = self._online()
        self._binary(c)
        c.send(cmd(WONT))
        self.assertIsNotNone(c.read_until(cmd(DONT)))
        n0 = len(self.port.inputs)
        c.send(b'X\x08Y\r\n')
        self.assertEqual(self._inputs_after(n0, 2), b'Y\r')

    def test_text_mode_output_unchanged_with_rx_binary_only(self):
        c, session = self._online()
        c.send(cmd(WILL))
        self.assertIsNotNone(c.read_until(cmd(DO)))
        session.send(b'a\rb')
        self.assertIsNotNone(c.read_until(b'a\r\nb'))
        self.assertFalse(session.binary)


class TestPortTransparent(unittest.TestCase):
    def test_prp_transparent_needs_both_directions(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        port = TelnetPort.__new__(TelnetPort)
        session = SimpleNamespace(binary=False)
        port._stations = {'MD1ABC': (object(), session)}
        self.assertFalse(port.prp_transparent('MD1ABC'))
        session.binary = True
        self.assertTrue(port.prp_transparent('MD1ABC'))
        self.assertTrue(port.prp_transparent('md1abc'))
        self.assertFalse(port.prp_transparent('MD1OTH'))


class TestPrpGate(unittest.TestCase):
    def _remote(self, transparent):
        from prp.prp_remote import PRPremote
        prp = PRPremote.__new__(PRPremote)
        port = SimpleNamespace(prp_transparent=transparent)
        prp._connection = SimpleNamespace(own_port=port)
        prp._to_call_str = 'MD1ABC'
        prp._uid = 'MD1NOD:MD1ABC'
        prp._stream_warned = False
        prp._rx_processor = mock.Mock(process=mock.Mock(return_value=b'rest'))
        prp._protocol = mock.Mock()
        prp._tx_buffer = mock.Mock()
        prp._handshake = mock.Mock()
        return prp

    def test_without_binary_no_prp_and_one_warning(self):
        prp = self._remote(lambda call: False)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(prp.prp_rx(b'\x8d\x81data'), b'\x8d\x81data')        # to the CLI, not answered
            self.assertFalse(prp.prp_tx(20, True, b'x'))
            self.assertFalse(prp.prp_tx_l3(1, b'x'))
            self.assertFalse(prp.prp_tx_l3_ctrl(1, b'x'))
            self.assertFalse(prp.manual_handshake())
            prp.init_prp_handshake(object())
        self.assertEqual(len(logs.records), 1)
        self.assertIn('without BINARY', logs.output[0])
        prp._rx_processor.process.assert_not_called()
        prp._protocol.encode_frame.assert_not_called()
        prp._tx_buffer.write_to_buffer.assert_not_called()
        prp._handshake.initiate.assert_not_called()
        prp._handshake.init_from_cli.assert_not_called()

    def test_plain_text_session_logs_nothing(self):
        """ Login soak: every Telnet text session logged the WARNING at its first input (prp_rx sees every byte).
        Text is the normal case: the warning only for a PRP frame start or a PRP send. """
        from tests.log_assert import assert_no_logs
        prp = self._remote(lambda call: False)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(prp.prp_rx(b'HELP\r'), b'HELP\r')
            self.assertEqual(prp.prp_rx(b'ECHO x\r'), b'ECHO x\r')
        with self.assertLogs('PoPT', level='WARNING'):
            prp.prp_rx(b'\x8d\x81\x14\x05\x00')

    def test_with_binary_prp_as_before(self):
        prp = self._remote(lambda call: True)
        self.assertEqual(prp.prp_rx(b'x'), b'rest')
        prp.manual_handshake()
        prp._handshake.initiate.assert_called_once()

    def test_other_ports_unchanged(self):
        prp = self._remote(None)
        prp._connection = SimpleNamespace(own_port=SimpleNamespace())          # no prp_transparent: radio, AXIP
        self.assertTrue(prp.stream_ok())

    def test_check_raises_fail_closed(self):
        def broken(call):
            raise RuntimeError('x')
        prp = self._remote(broken)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(prp.stream_ok())



class TestPlainSessionRealStackQuiet(unittest.TestCase):
    """ Real TelnetPort: a text-mode login with a few commands logs no PRP warning. """
    def test_text_session_without_prp_warning(self):
        import tests.test_telnet_dauerbetrieb as dauer
        from tests.log_assert import assert_no_logs

        class Stack(dauer._Stack):
            def runTest(self):
                pass

        stack = Stack()
        stack.setUp()
        try:
            with assert_no_logs(self, 'PoPT', 'WARNING'):
                c = stack.login(dauer.USERS[0])
                c.send(b'ECHO plain\r\n')
                self.assertIsNotNone(c.read_until(b'plain', timeout=10))
                c.send(b'BYE\r\n')
                self.assertTrue(c.closed(10))
                c.close()
                stack.assert_all_gone()
        finally:
            stack.tearDown()


if __name__ == '__main__':
    unittest.main()
