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

    def test_over_several_frames(self):
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(self.mask(PW[:5]), b'***')
        self.assertEqual(self.mask(PW[5:] + b'\r'), b'***\r')
        self.assertEqual(self.mask(b'more'), b'more')

    def test_leading_line_end_keeps_it_armed(self):
        """ SECURITY>CORE-152 SOLL: the rest of the command's CRLF (or CR NUL) does not use up the mark """
        for lead in (b'\n', b'\r\x00', b'\r\n', b'\n\n'):
            qso_secret.arm(self.conn, clock=self.clock)
            self.assertEqual(self.mask(lead), lead)
            self.assertEqual(self.mask(PW + b'\r'), b'***\r', lead)
            qso_secret.arm(self.conn, clock=self.clock)
            self.assertEqual(self.mask(lead + PW + b'\r'), lead + b'***\r', lead)

    def test_type_ahead_in_one_frame(self):
        """ SECURITY>CORE-152 KANN: a dialog asking twice arms two lines - both typed ahead in one frame masked """
        qso_secret.arm(self.conn, clock=self.clock, lines=2)
        self.assertEqual(self.mask(b'alt-beispiel\rneu-beispiel\r'), b'***\r***\r')
        self.assertFalse(qso_secret.armed(self.conn, clock=self.clock))
        qso_secret.arm(self.conn, clock=self.clock, lines=2)
        self.assertEqual(self.mask(b'alt\r\nneu'), b'***\r\n***')
        self.assertTrue(qso_secret.armed(self.conn, clock=self.clock))      # the second line goes on
        self.assertEqual(self.mask(b'-beispiel\rLB\r'), b'***\rLB\r')

    def test_line_after_the_armed_ones_shown(self):
        """ KOORDINATION>CORE-212: the command after a login answer is no password """
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(self.mask(b'ab12cd\rLB\r'), b'***\rLB\r')
        self.assertFalse(qso_secret.armed(self.conn, clock=self.clock))
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(self.mask(b'\nab'), b'\n***')                    # across frames: one line
        self.assertEqual(self.mask(b'12\rdir\r'), b'***\rdir\r')
        qso_secret.arm(self.conn, clock=self.clock, lines=2)
        self.assertEqual(self.mask(b'eins\r'), b'***\r')
        self.assertTrue(qso_secret.armed(self.conn, clock=self.clock))
        self.assertEqual(self.mask(b'zwei\rLB\r'), b'***\rLB\r')
        self.assertFalse(qso_secret.armed(self.conn, clock=self.clock))

    def test_expires_and_disarm(self):
        qso_secret.arm(self.conn, seconds=5, clock=self.clock)
        self.clock.t += 6
        self.assertEqual(self.mask(b'hallo\r'), b'hallo\r')
        qso_secret.arm(self.conn, clock=self.clock)
        qso_secret.disarm(self.conn)
        self.assertEqual(self.mask(b'hallo\r'), b'hallo\r')

    def test_peek_keeps_the_mark(self):
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(qso_secret.peek(self.conn, b'\n', clock=self.clock), b'\n')
        self.assertEqual(qso_secret.peek(self.conn, PW + b'\r', clock=self.clock), b'***\r')
        self.assertTrue(qso_secret.armed(self.conn, clock=self.clock))
        self.assertEqual(self.mask(PW + b'\r'), b'***\r')                   # the QSO still masks it

    def test_not_bytes_and_unarmable(self):
        qso_secret.arm(self.conn, clock=self.clock)
        self.assertEqual(qso_secret.mask(self.conn, 'text'), 'text')
        self.assertFalse(qso_secret.arm(object()))


class Commands(unittest.TestCase):
    """ KOORDINATION>CORE-201: a command with the password in its own line (ALTER PW <new>) """

    def setUp(self):
        patch = mock.patch.object(qso_secret, '_COMMANDS', [])
        patch.start()
        self.addCleanup(patch.stop)
        qso_secret.register_command('ALTER', 1, 'PASSWORD', 2, ('PW',))
        self.conn = SimpleNamespace()

    def mask(self, data):
        return qso_secret.mask(self.conn, data)

    def test_command_shown_secret_masked(self):
        for line in (b'ALTER PW geheim-beispiel\r', b'alter pw geheim-beispiel\r', b'A PW geheim\r',
                     b'al pass geheim\r', b'  ALTER  PASSWORD  geheim\r'):
            with self.subTest(line=line):
                out = self.mask(line)
                self.assertNotIn(b'geheim', out)
                self.assertTrue(out.endswith(b'***\r'), out)
                self.assertEqual(out.split()[0].upper()[:1], b'A')

    def test_other_lines_unchanged(self):
        for line in (b'ALTER\r', b'ALTER PW\r', b'ALTER LO MD5\r', b'ALTERX PW x\r', b'dir\r', b'APW x\r',
                     b'ALTER P x\r', b'list ALTER PW x\r'):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), line)

    def test_split_over_frames(self):
        self.assertEqual(self.mask(b'ALTER PW gehe'), b'ALTER PW ***')
        self.assertEqual(self.mask(b'im-beispiel'), b'***')
        self.assertEqual(self.mask(b'\r'), b'\r')
        self.assertEqual(self.mask(b'dir\r'), b'dir\r')            # the CR in its own frame ended the line

    def test_only_at_a_line_start(self):
        self.assertEqual(self.mask(b'text vor '), b'text vor ')
        self.assertEqual(self.mask(b'ALTER PW x\r'), b'ALTER PW x\r')      # inside the line of the last frame
        self.assertEqual(self.mask(b'ok\rALTER PW geheim\rdir\r'), b'ok\rALTER PW ***\rdir\r')

    def test_peek_keeps_the_line_state(self):
        self.assertEqual(qso_secret.peek(self.conn, b'ALTER PW gehe'), b'ALTER PW ***')
        self.assertEqual(self.mask(b'ALTER PW gehe'), b'ALTER PW ***')

    def test_register_once(self):
        qso_secret.register_command('alter', 1, 'password', 2, ('pw',))
        self.assertEqual(len(qso_secret._COMMANDS), 1)



class TxEcho(unittest.TestCase):
    """ BBS>CORE-27: the station's own secret line (answer to the forward partner's password challenge) """

    def test_next_echo_only(self):
        conn = SimpleNamespace()
        self.assertEqual(qso_secret.mask_tx(conn, b'SB MD1ABC\r'), b'SB MD1ABC\r')
        self.assertTrue(qso_secret.hide_next_tx(conn))
        self.assertEqual(qso_secret.mask_tx(conn, b'12 34 56 78 90\r'), b'***\r')
        self.assertEqual(qso_secret.mask_tx(conn, b'F>\r'), b'F>\r')

    def test_expired(self):
        conn = SimpleNamespace()
        clock = Clock()
        qso_secret.hide_next_tx(conn, seconds=5, clock=clock)
        clock.t += 6
        self.assertEqual(qso_secret.mask_tx(conn, b'x\r', clock=clock), b'x\r')
        self.assertEqual(qso_secret.mask_tx(conn, b'y\r', clock=clock), b'y\r')

    def check(self, cls):
        conn = fake_conn()
        qso_secret.hide_next_tx(conn)
        with mock.patch(cls.__module__ + '.boxmail_tap') as box, mock.patch(cls.__module__ + '.conv_tap'):
            cls._send_gui_QSO_tx(conn, b'geheim-beispiel\r')
            cls._send_gui_QSO_tx(conn, b'F>\r')
        lines = [item[1] for item in conn.rx_tx_buf_guiData.buffer_read_all()]
        self.assertEqual(lines, [b'***\r', b'F>\r'])
        self.assertEqual(box.call_args_list[0].args[2], b'***\r')

    def test_ax25_connection(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        self.check(AX25Conn)

    def test_l4_session(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        self.check(NetRomL4Session)


class SysLogin(unittest.TestCase):
    """ KOORDINATION>CORE-202: the answer to the SYS challenge tells characters of the sysop password """

    def server(self, conn):
        from cli.cli_main.BaycomLoginServer import BaycomLoginServer
        srv = BaycomLoginServer.__new__(BaycomLoginServer)
        srv._password, srv._own_state_id, srv._fails = 'ab cdefg', 50, 0
        srv._my_call_str, srv._to_call_str, srv._connection = 'MD1NOD', 'MD2XYZ', conn
        srv._cliMain = SimpleNamespace(state_index=0, skip_prompt=False, change_cli_state=lambda i: None,
                                       rights_manager=SimpleNamespace(get_auth_password=lambda c: 'ab cdefg'))
        return srv

    def test_challenge_arms(self):
        conn = SimpleNamespace()
        with mock.patch('cli.cli_main.BaycomLoginServer.is_remote_locked', return_value=False):
            out = self.server(conn).cmd_baycomSrv_login()
        self.assertIn('Enter password chars>', out)
        self.assertEqual(qso_secret.mask(conn, b'xx cdeab yy\r'), b'***\r')

    def test_via_a_local_link_the_users_leg_too(self):
        user = SimpleNamespace()
        link = SimpleNamespace(is_local_link=lambda: True, _wire=SimpleNamespace(LINK_Connection=user))
        self.assertEqual(qso_secret.arm_line(link), 2)
        self.assertTrue(qso_secret.armed(user) and qso_secret.armed(link))
        qso_secret.disarm_line(link)                        # SECURITY>CORE-158: every leg
        self.assertFalse(qso_secret.armed(user) or qso_secret.armed(link))
        loop = SimpleNamespace(is_local_link=lambda: True)
        loop._wire = SimpleNamespace(LINK_Connection=loop)
        self.assertEqual(qso_secret.arm_line(loop), 1)

    def test_empty_answer_disarms_every_leg(self):
        user = SimpleNamespace()
        link = SimpleNamespace(is_local_link=lambda: True, _wire=SimpleNamespace(LINK_Connection=user))
        srv = self.server(link)
        srv._cliMain.raw_input, srv._old_cli_statt = b'', 0
        srv._get_ts_prompt = lambda: ''
        with mock.patch('cli.cli_main.BaycomLoginServer.is_remote_locked', return_value=False):
            srv.cmd_baycomSrv_login()
        self.assertTrue(qso_secret.armed(user))
        srv.cli_state_baycom_auth_response()
        self.assertFalse(qso_secret.armed(user) or qso_secret.armed(link))

    def test_refused_login_arms_nothing(self):
        conn = SimpleNamespace()
        srv = self.server(conn)
        srv._fails = 99
        self.assertIn('not allowed', srv.cmd_baycomSrv_login())
        self.assertFalse(qso_secret.armed(conn))


class CliBoxList(unittest.TestCase):
    def test_cli_box_registers_alter_pw(self):
        import cli.cli_frontends.cliBOX  # noqa: F401
        self.assertIn(('ALTER', 1, 'PASSWORD', 2, ('PW',)), qso_secret._COMMANDS)
        conn = SimpleNamespace()
        self.assertEqual(qso_secret.mask(conn, b'AL PW geheim-beispiel\r'), b'AL PW ***\r')
        self.assertIn(('WEBCODE', 4, '', 1, ()), qso_secret._COMMANDS)
        self.assertEqual(qso_secret.mask(conn, b'webc 123456\r'), b'webc ***\r')
        self.assertEqual(qso_secret.mask(conn, b'web 123456\r'), b'web 123456\r')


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


class TelnetMonitor(unittest.TestCase):
    """ SECURITY>CORE-152 question: a Telnet port with show_monitor shows I frames; the monitor sees the frame
    before the connection - payload and raw frame masked, the mark stays for the QSO """

    def port(self, conn, show=True):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        got = []
        port = TelnetPort.__new__(TelnetPort)
        port.telnet_cfg = {'show_monitor': show}
        port.connections = {'k': conn}
        port._monitor_conf = lambda frame, tx: dict(frame)
        port._popt_handler = SimpleNamespace(update_monitor=lambda ax25frame_conf: got.append(ax25frame_conf))
        return port, got

    def frame(self, payload):
        return {'from_call_str': 'MD1ABC', 'payload': payload, 'payload_len': len(payload),
                'ax25_raw': b'HEADER' + payload}

    def test_rx_frame_masked_mark_kept(self):
        conn = SimpleNamespace(to_call_str='MD1ABC')
        port, got = self.port(conn)
        qso_secret.arm(conn)
        port._update_monitor(self.frame(PW + b'\r'), tx=False)
        self.assertEqual(got[-1]['payload'], b'***\r')
        self.assertEqual(got[-1]['ax25_raw'], b'HEADER***\r')
        self.assertEqual(got[-1]['payload_len'], 4)
        self.assertTrue(qso_secret.armed(conn))

    def test_raw_without_the_payload_at_its_end_goes(self):
        """ SECURITY>CORE-158: never the clear raw frame """
        conn = SimpleNamespace(to_call_str='MD1ABC')
        port, got = self.port(conn)
        qso_secret.arm(conn)
        frame = self.frame(PW + b'\r')
        frame['ax25_raw'] = b'HEADER' + PW + b'\rFCS'
        port._update_monitor(frame, tx=False)
        self.assertEqual(got[-1]['ax25_raw'], b'')
        self.assertEqual(got[-1]['payload'], b'***\r')

    def test_other_call_tx_and_off(self):
        conn = SimpleNamespace(to_call_str='MD1ABC')
        port, got = self.port(conn)
        qso_secret.arm(conn)
        other = self.frame(PW)
        other['from_call_str'] = 'MD2XYZ'
        port._update_monitor(other, tx=False)
        port._update_monitor(self.frame(PW), tx=True)
        self.assertEqual([g['payload'] for g in got], [PW, PW])
        port, got = self.port(conn, show=False)
        port._update_monitor(self.frame(PW), tx=False)
        self.assertEqual(got, [])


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
            self.assertTrue(qso_secret.armed(c._connection))       # armed for two: the repetition may follow at once
            c._mailpw_answer(PW + b'\r')
            self.assertTrue(qso_secret.armed(c._connection))                       # the repetition
            self.assertEqual(qso_secret.mask(c._connection, PW + b'\rLB\r'), b'***\rLB\r')
            self.assertFalse(qso_secret.armed(c._connection))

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
