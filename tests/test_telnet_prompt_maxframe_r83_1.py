"""
R83-1 C10 / C11 (KOORDINATION>CORE-354, user 01.01.), Telnet:
  C10  after Enter one empty line too many - the Telnet client (local echo, or the server's echo) has moved to a new
       line already, the CLI's answer began with one more CR. Now on a Telnet port the first output after an input
       line that ended with CR / LF loses ONE leading CR (cli_send.FRESH_LINE); AX.25 unchanged.
  C11  the C-text / info said 'Max-Frame: -' (Telnet has no MaxFrame): on a Telnet port the label with its
       variable goes (cli/StringVARS); AX.25 keeps it.
A real instance with a Telnet port (tests/hunt_telnet_r83_lib), and the AX.25 side as units. Calls MD<n>xxx, port
10093+n from the library, password made up.
"""
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import hunt_telnet_r83_lib as lib

NODE = 'MD1NOD'
CALL = 'MD3TPA'
PASSWORD = 'Hunt-R83-1-Tp-A'
STATE = {}
PROMPT = lib.PROMPT % NODE.encode()
CTEXT = '-= Hallo $destName =-\n-= $ver - Max-Frame: $parmMaxFrame - Pac-Len: $parmPacLen =-\n'


def setUpModule():
    axip, tcp = lib.free_ports(2, block=11)
    a = lib.Instance(NODE)
    try:
        a.setup_node(axip, alias='TPA')
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        a.set_password(CALL, PASSWORD)
        folder = os.path.join(a.dir, 'data', 'userdata', NODE)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, NODE + '.ctx'), 'w', encoding='utf-8') as out:
            out.write(CTEXT)
        a.start()
        lib.wait_port(tcp, [a])
    except Exception:
        a.cleanup()
        raise
    STATE.update(a=a, tcp=tcp)


def tearDownModule():
    a = STATE.get('a')
    if a is not None:
        a.cleanup()


class TestTelnetSession(unittest.TestCase):
    def setUp(self):
        self.c = lib.Client(STATE['tcp'], lib.LineClient())
        self.addCleanup(self.c.close)
        self.start = lib.login(self.c, CALL, PASSWORD)

    def after(self, line: bytes, pattern=PROMPT) -> bytes:
        at = len(self.c.data)
        self.c.line(line)
        return self.c.read_until(pattern, start=at)

    def test_enter_gives_the_prompt_on_the_next_line(self):
        out = self.after(b'')
        self.assertRegex(out, rb'^' + PROMPT, out)          # no CR LF before it: the client is on a new line

    def test_answer_starts_on_the_next_line(self):
        out = self.after(b'XYZZY')                            # unknown command
        self.assertFalse(out.startswith(b'\r\n'), out)
        self.assertRegex(out, PROMPT)

    def test_login_text_has_no_maxframe(self):
        text = bytes(self.c.data[:self.start])
        self.assertIn(b'Pac-Len: ', text)                     # the C-text came
        self.assertNotIn(b'Max-Frame', text)


class TestAx25Unchanged(unittest.TestCase):
    def conn(self, kind):
        sent = []
        conn = SimpleNamespace(own_port=SimpleNamespace(port_kind=kind), send_data=lambda d, **k: sent.append(d))
        return conn, sent

    def cli(self, conn):
        from cli.cli_main.cliMain import DefaultCLI
        c = DefaultCLI.__new__(DefaultCLI)
        c.__dict__['_connection'] = conn
        return c

    def test_mark_only_on_telnet_with_line_end(self):
        from cli.cli_send import FRESH_LINE
        for kind, inp, want in (('TELNET', b'I\r', True), ('TELNET', b'I\r\n', True), ('TELNET', b'I', False),
                                ('KISSSER', b'I\r', None), ('AXIP', b'\r', None)):
            with self.subTest(kind=kind, inp=inp):
                conn, _sent = self.conn(kind)
                self.cli(conn)._telnet_line_mark(inp)
                self.assertEqual(getattr(conn, FRESH_LINE, None), want)

    def test_one_cr_only_and_only_once(self):
        from cli.cli_send import FRESH_LINE, send_cli
        conn, sent = self.conn('TELNET')
        setattr(conn, FRESH_LINE, True)
        send_cli(conn, b'\r\rMD1NOD>')
        send_cli(conn, b'\rnext')
        self.assertEqual(sent, [b'\rMD1NOD>', b'\rnext'])
        conn, sent = self.conn('KISSSER')                     # AX.25: never marked, nothing taken
        send_cli(conn, b'\rMD1NOD>')
        self.assertEqual(sent, [b'\rMD1NOD>'])

    def test_maxframe_label_kept_on_ax25_gone_on_telnet(self):
        from cli import StringVARS as sv
        text = '-= $ver - Max-Frame: $parmMaxFrame - Pac-Len: $parmPacLen =-'
        ax25 = SimpleNamespace(port_kind='KISSSER', popt_handler=None)
        telnet = SimpleNamespace(port_kind='TELNET', popt_handler=None)
        conn = SimpleNamespace(parm_MaxFrame=3, parm_MaxFrameAuto=False, parm_PacLen=128)
        with mock.patch.object(sv, 'sensor_lookup', return_value=lambda name: None), \
                mock.patch.object(sv.POPT_CFG, 'get_1wire_sensor_cfg', return_value={}):
            conn.own_port = ax25
            out = sv.replace_StringVARS(text, connection=conn, user_db=object())
            self.assertIn('Max-Frame: 3 - Pac-Len: 128', out)
            conn.own_port = telnet
            out = sv.replace_StringVARS(text, connection=conn, user_db=object())
            self.assertNotIn('Max-Frame', out)
            self.assertTrue(re.search(r' - Pac-Len: 128 =-$', out), out)
            self.assertEqual(sv.replace_StringVARS('Max-Frame: $parmMaxFrame', port=None, user_db=object()), '')

    def test_free_sysop_text_never_dash(self):
        """ KOORDINATION>CORE-357: the live C-text is the sysop's - other labels go too, a free text gets 'n/a' """
        from cli import StringVARS as sv
        telnet = SimpleNamespace(port_kind='TELNET', popt_handler=None)
        ax25 = SimpleNamespace(port_kind='KISSSER', popt_handler=None)
        conn = SimpleNamespace(parm_MaxFrame=3, parm_MaxFrameAuto=False, parm_PacLen=128, own_port=telnet)
        cases = (('PL $parmPacLen - MaxFrame: $parmMaxFrame', 'PL 128'),
                 ('PL $parmPacLen - max frame $parmMaxFrame', 'PL 128'),
                 ('PL $parmPacLen  Frames=$parmMaxFrame!', 'PL 128!'),
                 ('PL $parmPacLen, Rahmen: $parmMaxFrame', 'PL 128, Rahmen: n/a'),
                 ('$parmMaxFrameX $parmMaxFrame', '$parmMaxFrameX n/a'))
        with mock.patch.object(sv, 'sensor_lookup', return_value=lambda name: None), \
                mock.patch.object(sv.POPT_CFG, 'get_1wire_sensor_cfg', return_value={}):
            for text, want in cases:
                with self.subTest(text=text):
                    out = sv.replace_StringVARS(text, connection=conn, user_db=object())
                    self.assertEqual(out, want)
                    self.assertNotIn(' -', out.replace(' - ', ''))
            conn.own_port = ax25
            self.assertEqual(sv.replace_StringVARS('Rahmen: $parmMaxFrame', connection=conn, user_db=object()),
                             'Rahmen: 3')


if __name__ == '__main__':
    unittest.main()
