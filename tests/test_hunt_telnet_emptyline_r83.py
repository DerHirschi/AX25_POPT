"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234, follow-up CORE-326), part 7: empty lines in one frame/segment.
Written BLIND against CORE-326 (hint of the coordinator: since CORE-326 an empty line in a frame is an input of its
own; during the link setup it ends the connect). Expectation from doc/protokolle/zeilenende.md and the rule of the
user: CR is the line end, CR LF / LF CR / CR NUL are ONE end, CR CR is an empty line, an empty line is data, also
across frame and segment borders. Help CONNECT: "eine Leerzeile bricht nur ab" (during the setup).

    - a connect typed with ONE Return (CR LF, CR NUL, LF CR, CR|LF split) never ends itself: it connects;
      locally on A and on B after the onward connect (C from B back to A);
    - C with CR CR in one segment: the empty line ends the setup (help CONNECT), the session goes on;
    - a pasted paragraph with empty lines on the command line: each command once, each empty line a prompt;
    - a pasted mail text with empty lines (SP at the box of B): the empty lines are in the mail, nothing ends
      early, nothing runs as a command.

Instances: A (MD1NOD, AXIP + Telnet), B (MD2NOD node + box MD2BOX on AXIP). Start:
    suite.sh -v tests.test_hunt_telnet_emptyline_r83
"""
import re
import time
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE_A, NODE_B, BOX = 'MD1NOD', 'MD2NOD', 'MD2BOX'
CALLS = ['MD3EL%s' % chr(ord('A') + i) for i in range(24)]
STATE = {}
WAIT_S = 30
PROMPT_A, PROMPT_B = lib.PROMPT % NODE_A.encode(), lib.PROMPT % NODE_B.encode()
BOX_PROMPT = rb'\(\d\d:\d\d:\d\d\) %s>' % BOX.encode()


def _password(call) -> str:
    return 'Hunt-Tn83-El-%s' % call[-2:]


def setUpModule():
    axip_a, axip_b, tcp = lib.free_ports(3, block=6)
    a, b = lib.Instance(NODE_A), lib.Instance(NODE_B)
    try:
        a.setup_node(axip_a, alias='ELA')
        a.link(NODE_B, axip_b)
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        for call in CALLS:
            a.set_password(call, _password(call))
        b.setup_node(axip_b, alias='ELB')
        b.link(NODE_A, axip_a)
        b.tool('--add-station', BOX, '--cli', 'BOX', '--regio', '#TST.DEU.EU', '--port', '0')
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


class EmptyLineBase(unittest.TestCase):

    def setUp(self):
        if 'a' not in STATE:
            self.skipTest('no instances')
        self.client = lib.Client(STATE['tcp'], lib.LineClient())
        self.addCleanup(self.client.close)
        self.call = STATE['calls'].pop(0)
        lib.login(self.client, self.call, _password(self.call), NODE_A)

    def send(self, *chunks, pause=0.4):
        p0 = len(self.client.data)
        for n, chunk in enumerate(chunks):
            if n:
                time.sleep(pause)
            self.client.sock.sendall(chunk)
        return p0

    def text(self, p0) -> bytes:
        return bytes(self.client.data[p0:])

    def settle(self, seconds=2.0):
        self.client.pump(seconds)

    def connect(self, target, *chunks, prompt=PROMPT_B):
        """ C typed as chunks; -> the answer; fails if the connect ended instead of connecting """
        p0 = self.send(*chunks)
        try:
            self.client.read_until(b'Connected to ' + target.encode(), p0, wait_s=WAIT_S)
            self.client.read_until(prompt, p0, wait_s=WAIT_S)
        except AssertionError:
            self.settle(1.0)
            self.fail('connect with %r did not connect: %r' % (chunks, self.text(p0)[-500:]))
        self.settle(1.0)
        return self.text(p0)

    def to_b(self):
        self.connect(NODE_B, b'C %s 0\r' % NODE_B.encode())

    def cmd_count(self, inst, before):
        return inst.cmds(self.call)[before:]


class TestConnectOneReturn(EmptyLineBase):
    """ ONE Return in the forms of different clients: the connect goes through """

    def test_local_crlf(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.connect(NODE_B, b'C MD2NOD 0\r\n')

    def test_local_crnul(self):
        self.connect(NODE_B, b'C MD2NOD 0\r\x00')

    def test_local_lfcr(self):
        self.connect(NODE_B, b'C MD2NOD 0\n\r')

    def test_local_cr_lf_split(self):
        self.connect(NODE_B, b'C MD2NOD 0\r', b'\n')

    def test_local_cr_nul_split(self):
        self.connect(NODE_B, b'C MD2NOD 0\r', b'\x00')

    def test_onward_crlf(self):
        self.to_b()
        self.connect(NODE_A, b'C MD1NOD 0\r\n', prompt=PROMPT_A)

    def test_onward_crnul(self):
        self.to_b()
        self.connect(NODE_A, b'C MD1NOD 0\r\x00', prompt=PROMPT_A)

    def test_onward_lfcr(self):
        self.to_b()
        self.connect(NODE_A, b'C MD1NOD 0\n\r', prompt=PROMPT_A)

    def test_onward_cr_lf_split(self):
        self.to_b()
        self.connect(NODE_A, b'C MD1NOD 0\r', b'\n', prompt=PROMPT_A)


class TestConnectEmptyLine(EmptyLineBase):
    """ C + CR CR in one segment: the empty line comes during the setup and ends it (help CONNECT); the session goes
    on. (Split over two segments the outcome depends on how fast the link is up - not checked.) """

    def check(self, line, home, target):
        p0 = self.send(line)
        self.settle(12.0)
        got = self.text(p0)
        self.assertNotIn(b'Connected to ' + target.encode(), got,
                         'help CONNECT: an empty line ends the setup - it connected: %r' % got[-300:])
        self.assertTrue(re.search(home, got), 'no prompt after the ended setup: %r' % got[-300:])
        p1 = self.send(b'MH\r')
        self.client.read_until(home, p1)

    def test_local_crcr(self):
        self.check(b'C MD2NOD 0\r\r', PROMPT_A, NODE_B)

    def test_onward_crcr(self):
        self.to_b()
        self.check(b'C MD1NOD 0\r\r', PROMPT_B, NODE_A)


class TestPaste(EmptyLineBase):
    """ a pasted block with empty lines on the command line """

    def paste(self, block, prompt, inst, count_prompts):
        before = len(inst.cmds(self.call))
        p0 = self.send(block)
        self.client.read_until(prompt, p0, count=count_prompts)
        self.settle(1.5)
        got = self.text(p0)
        self.assertEqual(len(re.findall(prompt, got)), count_prompts, 'prompts: %r' % got[-500:])
        self.assertEqual(self.cmd_count(inst, before), ['MH', 'MH'], got[-500:])
        self.assertNotIn(b'Invalid command', got)

    def test_local_cr(self):
        self.paste(b'MH\r\rMH\r', PROMPT_A, STATE['a'], 3)

    def test_local_crlf(self):
        self.paste(b'MH\r\n\r\nMH\r\n', PROMPT_A, STATE['a'], 3)

    def test_local_crnul(self):
        self.paste(b'MH\r\x00\r\x00MH\r\x00', PROMPT_A, STATE['a'], 3)

    def test_onward_cr(self):
        self.to_b()
        self.paste(b'MH\r\rMH\r', PROMPT_B, STATE['b'], 3)

    def test_onward_crlf(self):
        self.to_b()
        self.paste(b'MH\r\n\r\nMH\r\n', PROMPT_B, STATE['b'], 3)


class TestPasteLong(EmptyLineBase):
    """ hunt at the CORE-326 diff (read after the blind cases): since the empty lines of a frame count as inputs,
    they also count against the limit of lines per frame (CLI_MAX_FRAME_LINES). A pasted block of 6 commands with
    an empty line after each (12 lines, one segment) must still run all 6 commands - empty lines are data, not a
    reason to drop commands """

    def block(self, prompt, inst):
        before = len(inst.cmds(self.call))
        p0 = self.send(b'MH\r\r' * 6)
        self.client.read_until(prompt, p0, count=6, wait_s=WAIT_S)
        self.settle(2.0)
        got = self.text(p0)
        self.assertEqual(self.cmd_count(inst, before), ['MH'] * 6, 'commands of the paste dropped: %r' % got[-400:])
        self.assertNotIn(b'lines per frame', got)

    def test_local(self):
        self.block(PROMPT_A, STATE['a'])

    def test_onward(self):
        self.to_b()
        self.block(PROMPT_B, STATE['b'])


class TestMailPaste(EmptyLineBase):
    """ SP at the box of B, the text pasted with empty lines; read back with R """
    BODY = [b'Zeile eins', b'', b'Zeile drei', b'', b'', b'Zeile sechs']

    def box(self):
        self.to_b()
        p0 = self.send(b'C %s\r' % BOX.encode())
        self.client.read_until(b'Connected to ' + BOX.encode(), p0, wait_s=WAIT_S)
        self.settle(2.0)
        # first visit: language, then the user data dialog of the box, until its prompt
        answers = []
        for _ in range(10):
            got = self.text(p0)
            if re.search(BOX_PROMPT, got[-80:]):
                return
            if b'choose a language' in got[-400:]:
                answer = b'1'
            elif b'Y/N' in got[-80:]:
                answer = b'Y'
            elif b'ocator' in got[-120:]:
                answer = b'JO40AA'
            else:
                answer = b'Test'
            answers.append(answer)
            p0 = self.send(answer + b'\r')
            self.settle(2.0)
        self.fail('no box prompt after %r: %r' % (answers, self.text(p0)[-500:]))

    def quiet_answer(self, data, seconds=2.5) -> bytes:
        p0 = self.send(data)
        self.settle(seconds)
        return self.text(p0)

    def mail(self, eol):
        self.box()
        title = b'Leerzeilen %s' % self.call.encode()
        self.quiet_answer(b'SP %s\r' % self.call.encode())
        self.quiet_answer(title + b'\r')
        body = eol.join(self.BODY) + eol + b'/EX' + eol
        saved = self.quiet_answer(body, 4.0)
        listing = self.quiet_answer(b'L\r')
        nums = re.findall(rb'(?m)^\s*(\d+)\s', listing)
        self.assertTrue(nums, 'no mail listed after /EX: send %r\nafter /EX %r\nL %r' % (body, saved, listing))
        read = self.quiet_answer(b'R %s\r' % nums[-1], 4.0).replace(b'\r\n', b'\r')
        start = read.find(b'Zeile eins')
        self.assertGreaterEqual(start, 0, 'mail text: %r' % read)
        want = b'\r'.join(self.BODY)
        self.assertIn(want, read[start:], 'empty lines lost in the mail: %r' % read[start:start + 200])

    def test_mail_cr(self):
        self.mail(b'\r')

    def test_mail_crlf(self):
        self.mail(b'\r\n')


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
