"""
KOORDINATION>CORE-326, findings of the blind Telnet hunt R83 (DEV-Testwache, test/tw-r83-hunt-telnet):

  TN83-2  LF CR was two line ends in the Telnet line editor (an empty line more); zeilenende.md rule 2: one.
  TN83-1  DO ECHO after the login got no answer (the server had taken ECHO back itself); telnet_login.md 2.2:
          DO -> WONT. A repeated DO gets no second WONT (loop rule), a DONT none at all.
  TN83-4  relayed over the node, an empty line sometimes got no prompt at the far node: its NODE CLI skipped an
          empty line inside a frame, but ran one that came in a frame of its own - so it depended on where the
          link cut the frames. Now an empty line in a frame is an input like one alone (zeilenende.md rule 3).
Calls MD<n>xxx.
"""
import cli  # noqa: F401
import re
import unittest
from unittest import mock

from ax25.ax25_ports.telnet.telnet_proto import encode_output, LineEditor, TelnetDecoder, IAC, WILL, WONT, DO, DONT, OPT_ECHO, \
    OPT_SGA
from cli.cli_main.cliMain import split_frame_lines
import test_node_conn_matrix as M

TTYPE = 24
PROMPT = re.compile(r'MD1NODE \(\d\d:\d\d:\d\d\)>')


class TestLfCr(unittest.TestCase):
    def feed_all(self, *chunks):
        ed = LineEditor()
        out = []
        for chunk in chunks:
            out += ed.feed(chunk)
        return out

    def test_lf_cr_is_one_end(self):
        self.assertEqual(self.feed_all(b'QZCE\n\rNEXT\r'), [b'QZCE', b'NEXT'])

    def test_across_reads(self):
        self.assertEqual(self.feed_all(b'QZCE\n', b'\rNEXT\n', b'\r'), [b'QZCE', b'NEXT'])

    def test_empty_lines_stay(self):
        self.assertEqual(self.feed_all(b'A\n\n'), [b'A', b''])
        self.assertEqual(self.feed_all(b'A\n\r\n\r'), [b'A', b''])
        self.assertEqual(self.feed_all(b'A\r\r'), [b'A', b''])
        self.assertEqual(self.feed_all(b'A\r\n\r\n'), [b'A', b''])

    def test_cr_lf_cr_pairs_from_the_left(self):
        """ zeilenende.md: 'a CR LF CR b' is a, an empty line, b """
        self.assertEqual(self.feed_all(b'a\r\n\rb\r'), [b'a', b'', b'b'])


class TestDoEcho(unittest.TestCase):
    def after_login(self):
        dec = TelnetDecoder()
        dec.offer(OPT_ECHO, True)
        dec.offer(OPT_SGA, True)
        dec.feed(bytes((IAC, DO, OPT_ECHO, IAC, DO, OPT_SGA)))
        dec.offer(OPT_ECHO, False)          # the end of the hidden password (LoginMachine._echo_back)
        dec.offer(OPT_SGA, False)
        return dec

    def test_do_echo_after_the_login_refused(self):
        dec = self.after_login()
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], bytes((IAC, WONT, OPT_ECHO)))
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'', 'the same DO again: no loop')
        self.assertEqual(dec.feed(bytes((IAC, DONT, OPT_ECHO)))[1], b'')
        # CORE-335 (decision TN83-1): a DO after a DONT is a new request (RFC 854) and gets its WONT
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], bytes((IAC, WONT, OPT_ECHO)), 'DO after DONT')
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'', 'the same DO again: no loop')
        dec.offer(OPT_ECHO, False)          # a change of the server: the next DO is refused again
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], bytes((IAC, WONT, OPT_ECHO)))

    def test_flips_bounded_per_option_and_time(self):
        """ CORE-335: against ping-pong REFUSE_MAX answers per option in REFUSE_WINDOW_S, then quiet with one log
            line; after the window a DO is answered again; another option has its own budget """
        from ax25.ax25_ports.telnet.telnet_proto import REFUSE_MAX, REFUSE_WINDOW_S
        now = [100.0]
        dec = TelnetDecoder(clock=lambda: now[0])
        flip = bytes((IAC, DO, OPT_ECHO, IAC, DONT, OPT_ECHO))
        with self.assertLogs('PoPT', level='INFO') as logs:
            answers = b''.join(dec.feed(flip)[1] for _ in range(50))
        self.assertEqual(answers, bytes((IAC, WONT, OPT_ECHO)) * REFUSE_MAX)
        self.assertEqual(len([r for r in logs.records if 'flips option' in r.getMessage()]), 1)
        self.assertEqual(dec.feed(bytes((IAC, DO, TTYPE)))[1], bytes((IAC, WONT, TTYPE)), 'own budget')
        now[0] += REFUSE_WINDOW_S + 0.1
        self.assertEqual(dec.feed(flip)[1], bytes((IAC, WONT, OPT_ECHO)), 'after the window: answered again')

    def test_dont_after_our_wont_unanswered(self):
        dec = self.after_login()
        self.assertEqual(dec.feed(bytes((IAC, DONT, OPT_ECHO, IAC, DONT, OPT_SGA)))[1], b'')

    def test_without_echo_off(self):
        dec = TelnetDecoder()
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], bytes((IAC, WONT, OPT_ECHO)))
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'')
        self.assertEqual(dec.feed(bytes((IAC, DO, TTYPE, IAC, DO, TTYPE)))[1], bytes((IAC, WONT, TTYPE)))

    def test_offered_do_still_confirmed_once(self):
        dec = TelnetDecoder()
        dec.offer(OPT_ECHO, True)
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'', 'it was offered: no answer')
        self.assertEqual(dec.feed(bytes((IAC, WILL, OPT_ECHO)))[1], bytes((IAC, DONT, OPT_ECHO)))


class TestOutputAcrossBlocks(unittest.TestCase):
    """ the user's hint (CORE-326): is a line end passed on raw or lost at a block border? encode_output never
        passes a CR raw in text mode; but CR | LF across two blocks were two line ends (an empty line more) """

    def out(self, *blocks, binary=False):
        state = {}
        return b''.join(encode_output(block, binary=binary, state=state) for block in blocks)

    def test_same_bytes_any_cut(self):
        for text in (b'A\r\nB\r\n\r\nC\r', b'A\rB\r\rC\r', b'A\n\rB\n\r\n\rC\n', b'A\nB\n\nC\n'):
            whole = self.out(text)
            for cut in range(1, len(text)):
                self.assertEqual(self.out(text[:cut], text[cut:]), whole, (text, cut))

    def test_empty_line_kept_and_no_raw_cr(self):
        got = self.out(b'A\r', b'\r', b'B\r')
        self.assertEqual(got, b'A\r\n\r\nB\r\n')
        self.assertNotIn(b'\r\r', got)
        self.assertEqual(got.count(b'\r'), got.count(b'\r\n'), 'every CR with its LF')

    def test_cr_then_lf_block_one_end(self):
        self.assertEqual(self.out(b'A\r', b'\nB\r'), b'A\r\nB\r\n')
        self.assertEqual(self.out(b'A\r', b'\n', b'B\r'), b'A\r\nB\r\n')

    def test_without_state_as_before(self):
        self.assertEqual(encode_output(b'A\r') + encode_output(b'\nB\r'), b'A\r\n\r\nB\r\n')

    def test_binary_unchanged(self):
        self.assertEqual(self.out(b'A\r', b'\n\xff', binary=True), b'A\r\n\xff\xff')


class TestEmptyLineInAFrame(unittest.TestCase):
    def prompts(self, frames) -> int:
        node_cli = M.make_node_cli('AXIP', 'userdb')
        M.start(node_cli)
        conn = node_cli._connection
        conn.sent.clear()
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', M._load):
            for frame in frames:
                node_cli.cli_exec(frame)
        return len(PROMPT.findall(conn.text()))

    def test_one_frame_as_two(self):
        together = self.prompts([b'QZCF\r\r'])
        apart = self.prompts([b'QZCF\r', b'\r'])
        self.assertEqual(together, apart, 'the frame border must not decide')
        self.assertEqual(together, 2)

    def test_empty_lines_count_each(self):
        self.assertEqual(self.prompts([b'\r\r\r']), self.prompts([b'\r', b'\r', b'\r']))
        self.assertEqual(self.prompts([b'QZCG\r\r']), self.prompts([b'QZCG\r', b'\r']))
        self.assertEqual(self.prompts([b'QZCH\r\n\r\n']), self.prompts([b'QZCH\r\n', b'\r\n']))

    def test_split_keep_empty(self):
        self.assertEqual([l for l, _r in split_frame_lines(b'A\r\rB\r')], [b'A\r', b'B\r'])
        self.assertEqual([l for l, _r in split_frame_lines(b'A\r\rB\r', keep_empty=True)], [b'A\r', b'\r', b'B\r'])
        self.assertEqual([l for l, _r in split_frame_lines(b'A\r\n\r\n', keep_empty=True)], [b'A\r\n', b'\r\n'])


if __name__ == '__main__':
    unittest.main()
