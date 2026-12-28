"""
Converse interop (KOORDINATION, 28.12.): replay of the structure of an anonymised live capture of a PoPT node
(AXIP, 27./28.12.; the capture itself stays outside the repo). A user enters the converse of the node and gets, in
this order: '*** Looking up Converse-Mode', the conversd greeting, '*** (h:mm) You are now talking to channel 0 ...',
'*** current Topic by: <name> ( h:mm):', the topic line, '*** Please set your personal text. ( /H PERS )'; later
'*** (h:mm) <name>@<host> joined channel 0'. Here the same lines come from our own code and must have that shape,
so a change of the greeting that the live users (and other hosts' users) see shows up. Calls MD<n>xxx, texts invented.
"""
import re
import unittest

from test_converse_local import TS, _CFG_PATCH, make_conv_cli, text   # noqa: F401  (_CFG_PATCH: module setup)
from cli.LocalConverse import LocalConverse

# the line kinds of the capture, in order (anonymised: <text n Zeichen> and <ID> became the patterns below)
LIVE_GREETING = (
    re.compile(r'\*\*\* Looking up Converse-Mode$'),
    re.compile(r'conversd @ \S+ PoPT-Converse \S+ - Type /HELP for help\.$'),
    re.compile(TS + r'You are now talking to channel 0\. There are \d+ users\.$'),
    re.compile(r'\*\*\* current Topic by: \S+ \( ?[ \d]\d:\d\d\):$'),
    re.compile(r' {15}\S.*$'),
    re.compile(r'\*\*\* Please set your personal text\. \( /H PERS \)$'),
)
LIVE_JOIN = re.compile(TS + r'\S+@\S+ joined channel 0$')
LIVE_TIME_LINE = re.compile(r'\*\*\* \( ?\d{1,2}:\d{2}\) ')         # '*** ( 1:28) ...' of the capture


def lines(sent) -> list:
    return [line for line in text(sent).split('\r') if line]


def setUpModule():
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


class Greeting(unittest.TestCase):
    def setUp(self):
        self.lc = LocalConverse(None, hostname='md0xaa')
        self.a, _c, self.sent_a = make_conv_cli(self.lc, 1, 'MD1XAB')
        self.a.cli_exec(b'/topic Packet radio round tonight at nine\r')
        self.sent_a.clear()

    def test_greeting_in_live_order(self):
        _cli, _c, sent = make_conv_cli(self.lc, 2, 'MD2XAC')
        got = lines(sent)
        at = 0
        for kind in LIVE_GREETING:
            while at < len(got) and not kind.match(got[at]):
                at += 1
            self.assertLess(at, len(got), f'{kind.pattern} missing or out of order in {got}')
            at += 1

    def test_every_system_line_has_the_live_time_form(self):
        _cli, _c, sent = make_conv_cli(self.lc, 2, 'MD2XAC')
        for line in lines(sent):
            if line.startswith('*** (') or line.startswith('*** ( '):
                self.assertRegex(line, LIVE_TIME_LINE)

    def test_join_seen_by_the_others(self):
        make_conv_cli(self.lc, 2, 'MD2XAC')
        self.assertTrue(any(LIVE_JOIN.match(line) for line in lines(self.sent_a)), lines(self.sent_a))

    def test_without_topic_no_topic_lines(self):
        lc = LocalConverse(None, hostname='md0xaa')
        _cli, _c, sent = make_conv_cli(lc, 1, 'MD1XAB')
        got = lines(sent)
        self.assertFalse(any(line.startswith('*** current Topic by:') for line in got))
        self.assertTrue(any(line.startswith('*** You created a new channel 0') for line in got), got)


if __name__ == '__main__':
    unittest.main()
