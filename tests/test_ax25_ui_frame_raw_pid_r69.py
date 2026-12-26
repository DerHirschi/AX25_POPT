"""
B-0566 / KOORDINATION (R69, PACSAT stages 2/3, doc/protokolle/PACSAT_BROADCAST.md 3.5/3.6):
- send_UI_frame sent every PID outside PIDByte.pac_types as F0 without a word: no correct PACSAT frame (0xBB,
  0xBD). Now the PID goes out as given; pac_types is unchanged. A PID that is no octet (0, > 0xFF, not a number)
  sends nothing, with an ERROR; a text PID of a saved beacon ('0xF0') counts as its number, as before.
- AX25Port.connected_waiting(): a connection of the port has data or frames waiting to be sent (connected traffic
  first, 3.5.4/3.6.3); unacknowledged I frames do not count; a connection that cannot be read counts (fail closed).
Example values only (calls MD1xxx).
"""
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l2.ax25dec_enc import AX25Frame, PIDByte
from ax25.ax25_ports.ax25Port import AX25Port


def port():
    p = object.__new__(AX25Port)
    p.port_id, p.port_typ = 0, 'KISSTCP'
    p._mh = mock.Mock(get_AXIP_fm_DB_MH=mock.Mock(return_value=('', 0)))
    p._unProto_buf = mock.Mock()
    return p


def sent_pids(p):
    out = []
    for call in p._unProto_buf.buffer_write.call_args_list:
        frame = call.args[0]
        again = AX25Frame()
        again.decode_ax25frame(bytes(frame.data_bytes))
        out.append(again.pid_byte.hex)
    return out


class TestRawPid(unittest.TestCase):

    def test_pacsat_pids_go_out_as_given(self):
        p = port()
        for pid in (0xBB, 0xBD):
            self.assertTrue(AX25Port.send_UI_frame(p, 'MD1ABC', 'QST', b'\x00\x01', pid=pid))
        self.assertEqual(sent_pids(p), [0xBB, 0xBD])

    def test_known_pids_unchanged(self):
        p = port()
        for pid in (0xF0, 0xCF, 0xCC):
            self.assertTrue(AX25Port.send_UI_frame(p, 'MD1ABC', 'QST', b'x', pid=pid))
        self.assertEqual(sent_pids(p), [0xF0, 0xCF, 0xCC])

    def test_text_pid_of_a_saved_beacon(self):
        p = port()
        self.assertTrue(AX25Port.send_UI_frame(p, 'MD1ABC', 'QST', b'x', pid='0xF0'))
        self.assertEqual(sent_pids(p), [0xF0])

    def test_bad_pid_sends_nothing(self):
        p = port()
        for pid in (0, 0x100, -1, 'abc', None, True):
            with self.assertLogs('PoPT', 'ERROR'):
                self.assertFalse(AX25Port.send_UI_frame(p, 'MD1ABC', 'QST', b'x', pid=pid), repr(pid))
        p._unProto_buf.buffer_write.assert_not_called()

    def test_pac_types_unchanged(self):
        self.assertNotIn(0xBB, PIDByte().pac_types)
        self.assertNotIn(0xBD, PIDByte().pac_types)


class Conn:
    def __init__(self, to_send=(), buffered=False, unacked=None):
        self.tx_buf_2send = list(to_send)
        self._is_tx_buffer = lambda: buffered
        self.tx_buf_unACK = unacked or {}


class Broken:
    @property
    def tx_buf_2send(self):
        raise RuntimeError('half torn down')


class TestConnectedWaiting(unittest.TestCase):

    def check(self, *conns):
        p = object.__new__(AX25Port)
        p.connections = {i: c for i, c in enumerate(conns)}
        return AX25Port.connected_waiting(p)

    def test_cases(self):
        self.assertFalse(self.check())
        self.assertFalse(self.check(Conn(), Conn(unacked={0: object()})))     # sent, waits for the ack only
        self.assertTrue(self.check(Conn(), Conn(to_send=[object()])))
        self.assertTrue(self.check(Conn(buffered=True)))                     # user data not framed yet
        self.assertTrue(self.check(Broken()))                                # fail closed


if __name__ == '__main__':
    unittest.main()
