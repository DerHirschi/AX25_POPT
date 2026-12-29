"""
SECURITY>KOORDINATION-753 MUSS (KOORDINATION>CORE-200): a password line a CLI dialog asks for (MAILPW of the BBS,
later TELPW of the UserDB) never reaches the QSO in clear: core/qso_secret.arm before the question, mask on the
connection's RX path. Checked: the RX of ax25Connection and l4_session to the GUI buffer, the QSO ring of the
facade (what the remote GUI gets, core/ui_port/streams.pump_qso), over several frames, what follows the line, the
end of the arm (one line, ARM_S); MAILPW arms the box connection and, via a node, the user's own leg.
Calls MD<n>xxx; nothing over the net.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from classes.CLbuffers import ListBuffer
from core import qso_secret

PW = b'geheim-beispiel'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Mask(unittest.TestCase):
    def setUp(self):
        self.conn = SimpleNamespace()
        self.clock = Clock()

    def mask(self, data):
        return qso_secret.mask(self.conn, data, clock=self.clock)

    def test_one_line_then_off(self):
        self.assertEqual(self.mask(PW + b'\r'), PW + b'\r')    # unarmed: as it is
        self.assertTrue(qso_secret.arm(self.conn, clock=self.clock))
        self.assertEqual(self.mask(PW + b'\r'), b'***\r')
        self.assertEqual(self.mask(b'dir\r'), b'dir\r')       # the next line is no password
        self.assertFalse(qso_secret.armed(self.conn, clock=self.clock))

    def test_over_several_frames_and_the_rest_stays(self):
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(self.mask(PW[:5]), b'***')
        self.assertEqual(self.mask(PW[5:] + b'\rlist\r'), b'***\rlist\r')
        self.assertEqual(self.mask(b'more'), b'more')

    def test_expires_and_disarm(self):
        qso_secret.arm(self.conn, seconds=5, clock=self.clock)
        self.clock.t += 6
        self.assertEqual(self.mask(b'hallo\r'), b'hallo\r')
        qso_secret.arm(self.conn, clock=self.clock)
        qso_secret.disarm(self.conn)
        self.assertEqual(self.mask(b'hallo\r'), b'hallo\r')

    def test_not_bytes_and_unarmable(self):
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(qso_secret.mask(self.conn, 'text'), 'text')
        self.assertFalse(qso_secret.arm(object()))


def fake_conn(ch=3):
    return SimpleNamespace(ft_obj=None, pipe=None, app_bind=None, rx_tx_buf_guiData=ListBuffer(), ch_index=ch,
                           uid='MD1ABC:MD2BOX', channel_gen=1)


class RxPaths(unittest.TestCase):
    def rx(self, cls, conn, data):
        with mock.patch(cls.__module__ + '.boxmail_tap') as box, mock.patch(cls.__module__ + '.conv_tap') as conv:
            cls._send_gui_QSO_rx(conn, data)
        return box.call_args.args[2], conv.call_args.args[2]

    def check(self, cls):
        conn = fake_conn()
        qso_secret.arm(conn)
        taps = self.rx(cls, conn, PW + b'\r')
        self.rx(cls, conn, b'dir\r')
        lines = [item[1] for item in conn.rx_tx_buf_guiData.buffer_read_all()]
        self.assertEqual(lines, [b'***\r', b'dir\r'])
        self.assertEqual(taps, (b'***\r', b'***\r'))          # box mail and converse taps: masked too

    def test_ax25_connection(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        self.check(AX25Conn)

    def test_l4_session(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session as L4Session
        self.check(L4Session)

    def test_qso_ring_of_the_facade(self):
        """ what the remote GUI (and with P169 the disk) gets: the ring the pump fills from the buffer """
        from ax25.ax25_l3.ax25Connection import AX25Conn
        from core.ui_port.streams import Streams, decode_qso
        conn = fake_conn(ch=3)
        qso_secret.arm(conn)
        self.rx(AX25Conn, conn, PW + b'\r')
        st = Streams()
        st.qso_on = True
        st.pump_qso(SimpleNamespace(get_all_connections=lambda: {3: conn}))
        texts = [decode_qso(e) for e in st.qso_ring(3).read(0)['entries']]
        self.assertTrue(texts and all(PW.decode() not in t for t in texts), texts)
        self.assertIn('***', ''.join(texts))


class MailPw(unittest.TestCase):
    """ MAILPW (BBS-126) arms before each of its two questions """

    def box(self):
        from cli_fake import allowed_full, make_cli
        c, _sent = make_cli('BOX', allowed=allowed_full('BOX') + ['MAILPW'], sysop=False, call='MD1XYZ')
        c._bbs.mail_servers = lambda: SimpleNamespace(set_password=lambda *a, **k: '')
        c._connection.own_port.port_kind = 'TELNET'
        c._connection.telnet_tls = True
        c._connection.is_local_link = lambda: False
        c._user_login_passed = True
        return c

    def test_both_questions_arm(self):
        c = self.box()
        c._parameter = []
        with mock.patch.object(c, '_mailpw_kind', return_value='telnet_tls'):
            c._cmd_box_mailpw()
            self.assertTrue(qso_secret.armed(c._connection))
            self.assertEqual(qso_secret.mask(c._connection, PW + b'\r'), b'***\r')    # the first line
            self.assertFalse(qso_secret.armed(c._connection))
            c._mailpw_answer(PW + b'\r')
            self.assertTrue(qso_secret.armed(c._connection))                       # the repetition

    def test_via_a_node_the_users_leg_too(self):
        c = self.box()
        c._parameter = []
        user_leg = SimpleNamespace()
        with mock.patch.object(c, '_mailpw_kind', return_value='telnet_tls'), \
                mock.patch.object(c, '_origin_conn', return_value=user_leg):
            c._cmd_box_mailpw()
        self.assertTrue(qso_secret.armed(c._connection))
        self.assertTrue(qso_secret.armed(user_leg))


if __name__ == '__main__':
    unittest.main()
