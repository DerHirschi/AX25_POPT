"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234, follow-up CORE-325 Telnet charset), part 4: character sets.
Written BLIND against the fix, from data/help (UMLAUT, ENCODER), doc/protokolle/telnet_login.md and the rule of the
user: binary data are never converted (binary cases: tests/test_hunt_telnet_binary_r83.py).

Expectation (help UMLAUT/ENCODER):
    - PoPT finds the encoding of the terminal at the first umlauts: valid UTF-8 is UTF-8, else CP437; 'UM <ae>'
      and 'ENC <n>' set it by hand (Latin-1 = ENC 3, or UM with a Latin-1 ae);
    - text arrives right: a CP437/Latin-1/UTF-8 NAME or QTH comes back in the same bytes, and after ENC <n> in
      the bytes of the new set (so PoPT read the right characters: umlauts and CP437 box characters);
    - pure ASCII neither sets the detection (ASCII first, then CP437 still gives CP437) nor flips it afterwards
      (CP437 stays CP437 after ASCII lines, UTF-8 stays UTF-8);
    - back direction over the node: after 'C MD2NOD 0' the second instance (AXIP) answers the Telnet user in his
      set (the node passes the bytes on unchanged).

Start:  suite.sh -v tests.test_hunt_telnet_charset_r83
"""
import re
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE_A, NODE_B = 'MD1NOD', 'MD2NOD'
CALLS = ['MD3CS%s' % chr(ord('A') + i) for i in range(16)]
STATE = {}
CONNECT_WAIT_S = 30

JUERGEN = {'cp437': b'J\x81rgen\xe1', 'latin1': b'J\xfcrgen\xdf', 'utf8': 'Jürgenß'.encode('utf-8')}
BOX = {'cp437': b'\xc4\xb3Box\xda', 'utf8': '─│Box┌'.encode('utf-8')}
ENC = {'cp437': b'ENC 0', 'latin1': b'ENC 3', 'utf8': b'ENC 4'}
UM_NAME = {'cp437': 'CP437', 'latin1': 'LATIN_1', 'utf8': 'UTF-8'}


def _password(call) -> str:
    return 'Hunt-Tn83-Cs-%s' % call[-2:]


def setUpModule():
    axip_a, axip_b, tcp = lib.free_ports(3, block=3)
    a, b = lib.Instance(NODE_A), lib.Instance(NODE_B)
    try:
        a.setup_node(axip_a, alias='CSA')
        a.link(NODE_B, axip_b)
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        for call in CALLS:
            a.set_password(call, _password(call))
        b.setup_node(axip_b, alias='CSB')
        b.link(NODE_A, axip_a)
        a.start()
        b.start()
        lib.wait_port(tcp, [a, b])
    except Exception:
        a.cleanup()
        b.cleanup()
        raise
    STATE.update(a=a, b=b, tcp=tcp, calls=list(CALLS))


def tearDownModule():
    for key in ('a', 'b'):
        if key in STATE:
            STATE[key].cleanup()


class CharsetBase(unittest.TestCase):

    def setUp(self):
        if 'a' not in STATE:
            self.skipTest('no instances')
        self.client = lib.Client(STATE['tcp'], lib.LineClient())
        self.addCleanup(self.client.close)
        self.call = STATE['calls'].pop(0)
        self.node = NODE_A
        lib.login(self.client, self.call, _password(self.call), NODE_A)
        self.start = len(self.client.data)

    def cmd(self, line) -> bytes:
        """ one line (CR), -> the answer up to the next prompt """
        p0 = len(self.client.data)
        self.client.type(line + b'\r')
        self.client.read_until(lib.PROMPT % self.node.encode(), p0)
        self.client.pump(0.3)
        return bytes(self.client.data[p0:])

    def expect_in(self, line, want, why):
        got = self.cmd(line)
        self.assertIn(want, got, '%s: %r -> %r' % (why, line, got))
        return got

    def um(self) -> str:
        got = self.cmd(b'UM')
        m = re.search(rb'Current setting:+ *([A-Z0-9_-]+)', got)
        self.assertIsNotNone(m, 'UM answer: %r' % got)
        return m.group(1).decode()

    def roundtrip(self, charset, field=b'NAME', value=None, why=''):
        """ set field in charset, read it back: the same bytes """
        value = value if value is not None else JUERGEN[charset]
        self.expect_in(field + b' ' + value, value, '%s set %s' % (why or charset, field))
        self.expect_in(field, value, '%s read %s' % (why or charset, field))

    def converts(self, field, now, then, table):
        """ after ENC of another set the stored text comes back in that set """
        self.cmd(ENC[then])
        self.expect_in(field, table[then], 'stored in %s, read after %s' % (now, ENC[then]))

    def connect_b(self):
        p0 = len(self.client.data)
        self.client.type(b'C %s 0\r' % NODE_B.encode())
        self.client.read_until(b'Connected to ' + NODE_B.encode(), p0, wait_s=CONNECT_WAIT_S)
        self.client.read_until(lib.PROMPT % NODE_B.encode(), p0, wait_s=CONNECT_WAIT_S)
        self.client.pump(0.5)
        self.node = NODE_B

    def back_to_a(self):
        p0 = len(self.client.data)
        self.client.type(b'Q\r')
        self.client.read_until(b'Reconnected', p0, wait_s=CONNECT_WAIT_S)
        self.client.read_until(lib.PROMPT % NODE_A.encode(), p0, wait_s=CONNECT_WAIT_S)
        self.client.pump(0.3)
        self.node = NODE_A

    def tearDown(self):
        self.assertEqual(self.client.out_problems(self.start), [], 'control bytes came back')


class TestCharsetOnTheNode(CharsetBase):

    def test_cp437_name_arrives_and_goes_back(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.roundtrip('cp437')
            self.assertEqual(self.um(), 'CP437')
            self.converts(b'NAME', 'cp437', 'utf8', JUERGEN)
            self.converts(b'NAME', 'cp437', 'latin1', JUERGEN)

    def test_cp437_box_characters(self):
        self.roundtrip('cp437', b'QTH', BOX['cp437'])
        self.converts(b'QTH', 'cp437', 'utf8', BOX)

    def test_cp437_box_characters_first(self):
        """ box characters before any umlaut (not valid UTF-8): CP437, nothing lost """
        self.roundtrip('cp437', b'QTH', b'\xc4\xc4\xb3')
        self.converts(b'QTH', 'cp437', 'utf8', {'utf8': '──│'.encode('utf-8')})

    def test_latin1_by_um(self):
        self.expect_in(b'UM \xe4', b'LATIN_1', 'UM with a Latin-1 ae')
        self.assertEqual(self.um(), 'LATIN_1')
        self.roundtrip('latin1')
        self.converts(b'NAME', 'latin1', 'cp437', JUERGEN)
        self.converts(b'NAME', 'latin1', 'utf8', JUERGEN)

    def test_latin1_by_enc(self):
        self.cmd(ENC['latin1'])
        self.assertEqual(self.um(), 'LATIN_1')
        self.roundtrip('latin1')
        self.converts(b'NAME', 'latin1', 'utf8', JUERGEN)

    def test_utf8_unchanged(self):
        self.roundtrip('utf8')
        self.assertEqual(self.um(), 'UTF-8')
        self.roundtrip('utf8', b'QTH', BOX['utf8'])
        got = self.cmd(b'NAME')
        self.assertNotIn(b'\xc3\x83', got, 'UTF-8 encoded twice')
        self.converts(b'NAME', 'utf8', 'cp437', JUERGEN)

    def test_ascii_first_does_not_set_utf8(self):
        """ ASCII is valid UTF-8 too: it must not fix the detection before the first umlaut """
        for line in (b'MH', b'QZAA', b'NAME Max', b'QZAB'):
            self.cmd(line)
        self.roundtrip('cp437')
        self.assertEqual(self.um(), 'CP437')
        self.converts(b'NAME', 'cp437', 'utf8', JUERGEN)

    def test_ascii_first_then_utf8(self):
        for line in (b'MH', b'QZAC', b'NAME Max'):
            self.cmd(line)
        self.roundtrip('utf8')
        self.assertEqual(self.um(), 'UTF-8')

    def test_cp437_stays_after_ascii(self):
        self.roundtrip('cp437')
        self.assertEqual(self.um(), 'CP437')
        for line in (b'MH', b'QZAD', b'NAME Max', b'QTH Berlin', b'QZAE'):
            self.cmd(line)
        self.assertEqual(self.um(), 'CP437', 'ASCII lines flipped CP437')
        self.roundtrip('cp437', why='after ASCII')

    def test_utf8_stays_after_ascii(self):
        self.roundtrip('utf8')
        self.assertEqual(self.um(), 'UTF-8')
        for line in (b'MH', b'QZAF', b'NAME Max', b'QTH Berlin', b'QZAG'):
            self.cmd(line)
        self.assertEqual(self.um(), 'UTF-8', 'ASCII lines flipped UTF-8')
        self.roundtrip('utf8', why='after ASCII')


class TestCharsetOverTheNode(CharsetBase):
    """ C to the second instance: it answers in the set of the Telnet user, the node passes the bytes on """

    def test_cp437_over_the_node(self):
        self.roundtrip('cp437', why='on A')
        self.connect_b()
        self.roundtrip('cp437', why='on B')
        self.assertEqual(self.um(), 'CP437', 'B')
        self.roundtrip('cp437', b'QTH', BOX['cp437'], why='on B')
        self.back_to_a()
        self.assertEqual(self.um(), 'CP437', 'A after the connect to B')

    def test_utf8_over_the_node(self):
        self.roundtrip('utf8', why='on A')
        self.connect_b()
        self.roundtrip('utf8', why='on B')
        self.assertEqual(self.um(), 'UTF-8', 'B')
        self.roundtrip('utf8', b'QTH', BOX['utf8'], why='on B')
        self.back_to_a()
        self.assertEqual(self.um(), 'UTF-8', 'A after the connect to B')

    def test_latin1_over_the_node(self):
        self.cmd(b'UM \xe4')
        self.connect_b()
        self.expect_in(b'UM \xe4', b'LATIN_1', 'UM with a Latin-1 ae on B')
        self.roundtrip('latin1', why='on B')
        self.back_to_a()
        self.assertEqual(self.um(), 'LATIN_1', 'A after the connect to B')

    def test_utf8_of_b_to_the_cp437_user(self):
        """ the set of the client counts (CORE-335): the user is CP437 on A; B is set to send UTF-8 (ENC 4); once
        the bridge found B's UTF-8 it turns it into CP437 for the user and the CP437 input into UTF-8 for B.
        Back on A: CP437 """
        self.roundtrip('cp437', why='on A')
        self.connect_b()
        self.cmd(ENC['utf8'])
        # B has sent only ASCII so far: the bridge has no finding yet and passes the input as it is, so the
        # first NAME goes in UTF-8 (the test client sends the bytes); B's UTF-8 answer is the finding
        self.cmd(b'NAME ' + JUERGEN['utf8'])
        self.expect_in(b'NAME', JUERGEN['cp437'], 'UTF-8 of B to the CP437 user')
        self.roundtrip('cp437', why='CP437 user to the UTF-8 of B')
        self.back_to_a()
        self.assertEqual(self.um(), 'CP437', 'A after the UTF-8 of B')
        self.roundtrip('cp437', why='A again')


class TestZZLog(unittest.TestCase):
    """ last: both instances stop cleanly, no error in their logs """

    def test_log_clean(self):
        if 'a' not in STATE:
            self.skipTest('no instances')
        for key in ('a', 'b'):
            inst = STATE[key]
            rc, text = inst.stop()
            self.assertEqual(rc, 0, '%s: %s' % (inst.call, text[-3000:]))
            self.assertEqual(inst.log_problems(text), [], inst.call)


if __name__ == '__main__':
    unittest.main()
