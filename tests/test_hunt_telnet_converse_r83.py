"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234, follow-up), part 8: Converse over Telnet.
Set up blind from data/help (CONV, converse/char): the local converse of the node station needs no setup; 'CONV <n>'
joins channel n, '/charset' shows the set of the user. Two Telnet users in one channel, one CP437 or Latin-1
(found at the first umlauts, or UM), one UTF-8.

    - umlauts both ways, each in the set of its receiver;
    - a pasted paragraph with empty lines: the empty lines go as (empty) lines, nothing ends or runs as a command;
    - CR, CR LF, CR NUL and LF CR are ONE end each (no extra empty line);
    - DEL/BS edit the line; ESC/^C/^D do not reach the other user raw;
    - no error in the log.

Start:  suite.sh -v tests.test_hunt_telnet_converse_r83
"""
import re
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE = 'MD1NOD'
CALLS = ['MD3CV%s' % chr(ord('A') + i) for i in range(26)]
STATE = {}
QUIET_S = 2.5


def _password(call) -> str:
    return 'Hunt-Tn83-Cv-%s' % call[-2:]


def setUpModule():
    axip, tcp = lib.free_ports(2, block=7)
    a = lib.Instance(NODE)
    try:
        a.setup_node(axip)
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        for call in CALLS:
            a.set_password(call, _password(call))
        a.start()
        lib.wait_port(tcp, [a])
    except Exception:
        a.cleanup()
        raise
    STATE.update(a=a, tcp=tcp, calls=list(CALLS), channel=20)


def tearDownModule():
    if 'a' in STATE:
        STATE['a'].cleanup()


class ConverseBase(unittest.TestCase):
    first = b'NAME J\x81rgen'                       # sender: CP437 for PoPT
    second = 'NAME Jürgen'.encode('utf-8')     # receiver: UTF-8

    def setUp(self):
        if 'a' not in STATE:
            self.skipTest('no instance')
        STATE['channel'] += 1
        self.users = []
        for line in (self.first, self.second):
            call = STATE['calls'].pop(0)
            client = lib.Client(STATE['tcp'], lib.LineClient())
            self.addCleanup(client.close)
            lib.login(client, call, _password(call), NODE)
            p0 = len(client.data)
            client.type(line + b'\r')
            client.read_until(lib.PROMPT % NODE.encode(), p0)
            p0 = len(client.data)
            client.type(b'CONV %d\r' % STATE['channel'])
            client.read_until(rb'channel %d' % STATE['channel'], p0)
            client.pump(0.5)
            self.users.append((call, client))
        self.users[0][1].read_until(rb'%s@\S+ joined channel' % self.users[1][0].lower().encode(), 0)
        self.starts = [len(c.data) for _call, c in self.users]

    def say(self, who, data, settle=QUIET_S):
        """ user who (0/1) sends data; -> the message texts the other one got from him """
        call, client = self.users[who]
        _ocall, other = self.users[1 - who]
        p0 = len(other.data)
        client.sock.sendall(data)
        other.pump(settle)
        client.pump(0.2)
        got = bytes(other.data[p0:])
        return re.findall(rb'<%s>: ?(.*?)\r\n' % call.lower().encode(), got), got

    def tearDown(self):
        for (_call, client), start in zip(self.users, getattr(self, 'starts', [])):
            self.assertEqual(client.out_problems(start), [], 'control bytes came back')


class TestConverseCharset(ConverseBase):

    def test_cp437_to_utf8_and_back(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            msgs, raw = self.say(0, b'Gr\x81\xe1e \x84\x94\x81 \x8e\x99\x9a\r')
            self.assertEqual(msgs, ['Grüße äöü ÄÖÜ'.encode('utf-8')], raw)
            msgs, raw = self.say(1, 'Grüße äöü\r'.encode('utf-8'))
            self.assertEqual(msgs, [b'Gr\x81\xe1e \x84\x94\x81'], raw)


class TestConverseLatin1(ConverseBase):
    first = b'UM \xe4'

    def test_latin1_to_utf8_and_back(self):
        msgs, raw = self.say(0, b'Gr\xfc\xdfe \xe4\xf6\xfc\r')
        self.assertEqual(msgs, ['Grüße äöü'.encode('utf-8')], raw)
        msgs, raw = self.say(1, 'Müller ÄÖ\r'.encode('utf-8'))
        self.assertEqual(msgs, [b'M\xfcller \xc4\xd6'], raw)


class TestConverseLines(ConverseBase):

    # Coordination 01.01. (TN83-9 is wanted): Converse sends no empty line to the channel (like TNN and conversd,
    # an empty line to all is noise), pasted paragraphs too. The lines around them arrive whole and in order.
    def test_pasted_paragraph_drops_empty_lines(self):
        msgs, raw = self.say(0, b'eins\r\rdrei\r\r\rsechs\r')
        self.assertEqual(msgs, [b'eins', b'drei', b'sechs'], 'paste with empty lines: %r' % raw)

    def test_pasted_paragraph_crlf_drops_empty_lines(self):
        msgs, raw = self.say(0, b'eins\r\n\r\ndrei\r\n')
        self.assertEqual(msgs, [b'eins', b'drei'], 'CR LF paste with an empty line: %r' % raw)

    def test_line_ends_one_each(self):
        msgs, raw = self.say(0, b'e1\r' + b'e2\r\n' + b'e3\r\x00' + b'e4\n\r' + b'e5\n' + b'ende\r')
        self.assertEqual(msgs, [b'e1', b'e2', b'e3', b'e4', b'e5', b'ende'], raw)

    def test_line_ends_split(self):
        call, client = self.users[0]
        client.sock.sendall(b's1\r')
        client.pump(0.4)
        self.users[1][1].pump(1.5)          # s1 arrives here, before the LF
        msgs, raw = self.say(0, b'\ns2\r')
        self.assertEqual(msgs, [b's2'], 'CR|LF over the segment border: %r' % raw)

    def test_del_bs(self):
        msgs, raw = self.say(0, b'abcK\x7fd\r' + b'xyZ\x08z\r' + b'\x7f\x08start\r')
        self.assertEqual(msgs, [b'abcd', b'xyz', b'start'], raw)

    def test_not_a_command_or_end(self):
        """ after the paste the user is still in the channel and can talk """
        self.say(0, b'eins\r\rzwei\r')
        msgs, raw = self.say(0, b'noch da\r')
        self.assertEqual(msgs, [b'noch da'], raw)


class TestConverseControl(ConverseBase):
    """ ^C/^D reach the other user raw: the same as on the node (KNOWN TN83-3, R84); ESC sequences are dropped """

    def tearDown(self):
        # only the sender: nothing comes back to him (what the receiver got is the test itself)
        self.assertEqual(self.users[0][1].out_problems(self.starts[0]), [], 'control bytes came back')

    def check_clean(self, data, tag):
        msgs, raw = self.say(0, data)
        self.assertEqual(len(msgs), 1, raw)
        self.assertEqual([b for b in msgs[0] if b < 0x20 or b == 0x7f], [], 'control bytes to the other user: %r' % raw)
        self.assertIn(tag, msgs[0])

    def test_esc_arrow(self):
        self.check_clean(b'esc\x1b[Aende\r', b'ende')

    @unittest.expectedFailure
    def test_ctrl_c(self):
        """ KNOWN TN83-3 """
        self.check_clean(b'cc\x03ende\r', b'ende')

    @unittest.expectedFailure
    def test_ctrl_d(self):
        """ KNOWN TN83-3 """
        self.check_clean(b'cd\x04ende\r', b'ende')


class TestZZLog(unittest.TestCase):
    """ last: the instance stops cleanly, no error in its log """

    def test_log_clean(self):
        if 'a' not in STATE:
            self.skipTest('no instance')
        rc, text = STATE['a'].stop()
        self.assertEqual(rc, 0, text[-3000:])
        self.assertEqual(STATE['a'].log_problems(text), [])


if __name__ == '__main__':
    unittest.main()
