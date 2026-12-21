"""
TNN user commands TIME and TALK of the node CLI (U1 gap list, KANN; cli/cli_commands/cli_cmd_tnn.py).
Real NodeCLI on a fake connection (cli_fake), the line goes through cli_exec. Invented calls only.
"""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from cli.cli_commands import cli_cmd_tnn as T
from cli_fake import make_cli


def conn(call, cli=True, bbs=False, free=True):
    """ Another connection; its CLI takes lines through offer_notice (False: busy/gone) """
    sent = []

    def offer_notice(text):
        if free:
            sent.append(text)
        return free

    fake_cli = SimpleNamespace(offer_notice=offer_notice)
    c = SimpleNamespace(to_call_str=call, cli=fake_cli if cli else None, bbs_connection=bbs, sent=sent)
    c.send_data = lambda data, use_prp=False: sent.append(bytes(data))
    return c


class TestTargets(unittest.TestCase):
    def test_exact_base_and_filters(self):
        own = conn('MD1USR')
        a, a2, b = conn('MD2ABC'), conn('MD2ABC-7'), conn('MD3XYZ-1')
        nocli, fwd = conn('MD4NOC', cli=False), conn('MD5BBS', bbs=True)
        allc = [own, a, a2, b, nocli, fwd]
        self.assertEqual(T.find_talk_targets(allc, own, 'md2abc-7'), [a2])
        self.assertEqual(T.find_talk_targets(allc, own, 'MD2ABC'), [a])             # exact wins
        self.assertEqual(T.find_talk_targets(allc, own, 'MD2ABC-0'), [a])
        self.assertEqual(T.find_talk_targets(allc, own, 'MD3XYZ'), [b])             # unique base call
        self.assertEqual(T.find_talk_targets(allc, own, 'MD3XYZ-2'), [])
        self.assertEqual(T.find_talk_targets(allc, own, 'MD1USR'), [])              # never the own one
        self.assertEqual(T.find_talk_targets(allc, own, 'MD4NOC'), [])
        self.assertEqual(T.find_talk_targets(allc, own, 'MD5BBS'), [])
        two = [own, conn('MD6DUP-1'), conn('MD6DUP-2')]
        self.assertEqual(len(T.find_talk_targets(two, own, 'MD6DUP')), 2)

    def test_time_line(self):
        line = T.CliCmdTnn.time_line(datetime(2026, 12, 21, 20, 50, 3, tzinfo=timezone.utc))
        self.assertIn('20:50:03 UTC', line)
        self.assertRegex(line, r'^2026-12-2[12] \d\d:\d\d:03')


class TestNodeCli(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('NODE')
        self.c.change_cli_state(0)
        self.c.cli_exec(b'')
        self.others = {1: conn('MD2ABC'), 2: conn('MD6DUP-1'), 3: conn('MD6DUP-2'),
                       4: conn('MD7BSY', free=False)}
        self.others[0] = self.c._connection
        self.c._port_handler.get_all_connections.return_value = self.others

    def run_line(self, line: bytes) -> str:
        self.sent.clear()
        self.c.cli_exec(line + b'\r')
        return b''.join(self.sent).decode('utf-8', 'ignore')

    def test_time(self):
        out = self.run_line(b'TIME')
        self.assertIn('UTC', out)
        self.assertIn(datetime.now().strftime('%Y-%m-%d'), out)
        self.assertIn('UTC', self.run_line(b'TI'))

    def test_talk(self):
        out = self.run_line(b'TALK md2abc Hallo du')
        self.assertIn('Sent to MD2ABC', out)
        self.assertEqual(self.others[1].sent, ['TALK MD1USR: Hallo du'])
        self.assertIn('MD7BSY can not get messages now', self.run_line(b'TALK MD7BSY hi'))
        self.assertIn('ambiguous: MD6DUP-1 MD6DUP-2', self.run_line(b'TA MD6DUP hi'))
        self.assertIn('MD9NIX is not connected', self.run_line(b'TALK MD9NIX hi'))
        self.assertIn('TALK <call> <text>', self.run_line(b'TALK MD2ABC'))
        self.assertIn('Too long', self.run_line(b'TALK MD2ABC ' + b'x' * 201))
        self.assertEqual(len(self.others[1].sent), 1)
        self.assertEqual(self.others[2].sent + self.others[3].sent, [])

    def test_offered_in_the_node_lists(self):
        from cli.cli_const import CLI_DEF_CMD_NODE, CLI_RIGHTS_MIGRATION
        self.assertIn('TIME', CLI_DEF_CMD_NODE)
        self.assertIn('TALK', CLI_DEF_CMD_NODE)
        self.assertIn((8, 'no_login', ['TIME', 'TALK']), CLI_RIGHTS_MIGRATION)


if __name__ == '__main__':
    unittest.main()
