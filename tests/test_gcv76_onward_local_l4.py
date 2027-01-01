"""
GCV-76 (KOORDINATION>CORE-292, live 31.12.) and GCV-73 (CORE-291). A terminal channel of the station that runs the
node itself, connected to the own node over the local interlink (N191, local_link.connect_outgoing(dest=node)):
'c md2bbb' at the node, the node's 'Interlink setup (AXIP) ...' and '*** Connected to GW-B:MD2BBB' - the channel
kept the node as partner (no onward connect detection on L4 / local sessions, only on AX25Conn). Now the sessions a
terminal channel built (NetRomL4Session.onward_operator) take the node's answers by the rules of an AX.25 link
(fwd_connect): onward connect, 'reconnected to' back, onward again, back over two hops.
GCV-73: the answer's ALIAS:CALL is taken apart - the destination is reached when it is the call or the alias (a
digit says nothing: alias ZZZ3, CB calls without digit, pure numbers); an alias that is neither: not clear, not taken.
Counter-checks: an answer without our C, foreign destination, the BBS forward way (onward_detect) unchanged, an
incoming session takes nothing. Harness of tests/test_routing_local_link (invented calls MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest

from ax25.ax25_l3.fwd_connect import answer_by_alias, command_target, target_matches
from core.routing import local_link
from tests import test_routing_local_link as rl

TERM, NODE = 'MD3BBB', 'MD1NOD'


class _Base(unittest.TestCase):
    setUp = rl.TestLocalLink.setUp
    run_core = rl.TestLocalLink.run_core

    def terminal(self):
        uplink, err = local_link.connect_outgoing(self.eng, TERM, channel=4, dest=NODE, popt=self.popt)
        self.assertEqual(err, '')
        self.run_core()
        return uplink, uplink._wire

    def node_says(self, uplink, target, typed: bytes, answer: bytes):
        """ the operator types into the channel, the node CLI (target side) answers """
        uplink.send_data(typed)
        self.run_core()
        target.send_data(answer)
        self.run_core()


class TestTerminalOverTheOwnNode(_Base):
    def test_live_form(self):
        uplink, target = self.terminal()
        self.assertTrue(uplink.onward_operator())
        self.node_says(uplink, target, b'c md2bbb\r', b'NODEA:MD1NOD> Interlink setup (AXIP) ...\r'
                       b'*** Connected to GW-B:MD2BBB\r{PoPTNode-2.127.101-4DCLA}\r  ##  ##\rWelcome\r')
        self.assertEqual((uplink.to_call_str, uplink.to_call_str_add), ('MD2BBB', 'MD2BBB'))
        self.assertFalse(uplink.call_by_alias)          # the call typed: proven as far as the node goes
        self.assertTrue(uplink.call_by_line)            # ... but never a SYS auto login (call_by_line)

    def test_onward_reconnect_onward_again(self):
        """ user wish 31.12.: onward, reconnect back, onward again """
        uplink, target = self.terminal()
        self.node_says(uplink, target, b'C MD2BBB\r', b'*** Connected to GW-B:MD2BBB\r')
        self.assertEqual(uplink.to_call_str, 'MD2BBB')
        target.send_data(b'*** Reconnected to POPTNO:MD1NOD\r')
        self.run_core()
        self.assertEqual(uplink.to_call_str, NODE)
        self.assertTrue(uplink.call_by_reconnect)
        self.node_says(uplink, target, b'C MD4CCC\r', b'*** Connected to MD4CCC\r')
        self.assertEqual(uplink.to_call_str, 'MD4CCC')
        target.send_data(b'*** Reconnected to POPTNO:MD1NOD\r')
        self.run_core()
        self.assertEqual(uplink.to_call_str, NODE)

    def test_onward_onward_back_over_two_hops(self):
        """ user wish 31.12.: onward connect back - from the second hop straight to the start """
        uplink, target = self.terminal()
        self.node_says(uplink, target, b'C MD2BBB\r', b'*** Connected to GW-B:MD2BBB\r')
        self.node_says(uplink, target, b'C MD4CCC\r', b'GW-B:MD2BBB} Connected to MD4CCC\r')
        self.assertEqual(uplink.to_call_str, 'MD4CCC')
        target.send_data(b'*** Reconnected to GW-B:MD2BBB\r')          # one hop back
        self.run_core()
        self.assertEqual(uplink.to_call_str, 'MD2BBB')
        self.node_says(uplink, target, b'C MD4CCC\r', b'GW-B:MD2BBB} Connected to MD4CCC\r')
        target.send_data(b'*** Reconnected to POPTNO:MD1NOD\r')        # two hops back at once
        self.run_core()
        self.assertEqual(uplink.to_call_str, NODE)

    def test_alias_with_digit(self):
        """ GCV-73: 'C ZZZ3' and '*** Connected to ZZZ3:MD3ZZZ' - the alias reached, the call unproven """
        uplink, target = self.terminal()
        self.node_says(uplink, target, b'C ZZZ3\r', b'*** Connected to ZZZ3:MD3ZZZ\r')
        self.assertEqual(uplink.to_call_str, 'MD3ZZZ')
        self.assertTrue(uplink.call_by_alias)

    def test_no_c_of_ours(self):
        """ counter-check: the line without our connect command is text, nothing taken """
        uplink, target = self.terminal()
        target.send_data(b'*** Connected to GW-B:MD2BBB\r')
        self.run_core()
        self.assertEqual(uplink.to_call_str, NODE)

    def test_foreign_destination(self):
        """ counter-check: another call than typed is no answer to it """
        uplink, target = self.terminal()
        self.node_says(uplink, target, b'C MD2BBB\r', b'*** Connected to XX:MD5XXX\r')
        self.assertEqual(uplink.to_call_str, NODE)

    def test_reconnect_never_on_the_stack(self):
        """ counter-check: 'reconnected to' a call that was no hop of this channel """
        uplink, target = self.terminal()
        self.node_says(uplink, target, b'C MD2BBB\r', b'*** Connected to GW-B:MD2BBB\r')
        target.send_data(b'*** Reconnected to MD5XXX\r')
        self.run_core()
        self.assertEqual(uplink.to_call_str, 'MD2BBB')

    def test_incoming_side_takes_nothing(self):
        """ counter-check: the node's side of the local link (incoming) never takes a call from the user's text """
        uplink, target = self.terminal()
        self.assertFalse(target.onward_operator())
        uplink.send_data(b'*** Connected to MD5XXX\r')
        self.run_core()
        self.assertEqual(target.to_call_str, TERM)

    def test_bbs_forward_way_unchanged(self):
        """ counter-check: the R48 forward over the own node keeps its own detection (onward_detect) """
        uplink, err = local_link.connect_outgoing(self.eng, 'MD2BOX', channel=11)
        self.assertEqual(err, '')
        self.assertTrue(uplink.onward_detect)
        self.assertFalse(uplink.onward_operator())


class TestL4Session(_Base):
    """ the other way of a terminal channel: an outgoing NET/ROM L4 session (GUI 'C <node>' over NET/ROM) """

    def session(self):
        from types import SimpleNamespace
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        sent = []
        self.eng.l4_send = lambda circuit, data: sent.append(bytes(data)) or True
        s = NetRomL4Session(self.popt, dest_call=NODE, own_call=TERM, port_id=0,
                            circuit=SimpleNamespace(state=2))
        s._prp_remote = __import__('ax25.ax25_netrom.l4_session', fromlist=['_DummyPRP'])._DummyPRP()
        return s, sent

    def test_onward_and_back(self):
        s, sent = self.session()
        self.assertTrue(s.onward_operator())
        s.send_data(b'C ZZZ3\r')
        self.assertEqual(sent, [b'C ZZZ3\r'])
        s.receive_netrom_data(b'*** Connected to ZZZ3:MD3ZZZ\r')
        self.assertEqual(s.to_call_str, 'MD3ZZZ')
        s.receive_netrom_data(b'*** Reconnected to POPTNO:MD1NOD\r')
        self.assertEqual(s.to_call_str, NODE)

    def test_cli_answer_is_no_command(self):
        """ counter-check: a line our CLI sends (cli_send, from_cli) sets no expectation """
        from cli.cli_send import send_cli
        s, _sent = self.session()
        send_cli(s, b'C MD2BBB\r')
        s.receive_netrom_data(b'*** Connected to GW-B:MD2BBB\r')
        self.assertEqual(s.to_call_str, NODE)


class TestAliasCall(unittest.TestCase):
    """ GCV-73: fwd_connect.target_matches takes the answer's ALIAS:CALL apart """

    def test_matches(self):
        cases = (('ZZZ3', 'MD3ZZZ', 'ZZZ3', True),         # alias with a digit
                 ('zzz3', 'MD3ZZZ', 'ZZZ3', True),
                 ('MD3ZZZ', 'MD3ZZZ', 'ZZZ3', True),
                 ('MD3ZZZ-1', 'MD3ZZZ', 'ZZZ3', False),     # SSID exact
                 ('BOX', 'MD5BOX', 'BOX', True),
                 ('BOX', 'MD5BOX', '', False),              # GCV-107: no alias, assignment unknown: candidate
                 ('BOX', 'MD5BOX', 'OTHER', False),         # an alias that is neither: not clear
                 ('ABCDE', 'ABCDE', '', True),              # CB call without a digit
                 ('1234', '1234', '', True),                # pure number as call
                 ('1234', '1235', '', False),
                 ('ZZZ3', 'MD3ZZZ', '', False))             # looks like a call, no alias to confirm it
        for typed, call, alias, want in cases:
            with self.subTest(typed=typed, call=call, alias=alias):
                self.assertEqual(target_matches(typed, call, alias), want)

    def test_by_alias(self):
        self.assertTrue(answer_by_alias('ZZZ3', 'MD3ZZZ'))
        self.assertFalse(answer_by_alias('ABCDE', 'ABCDE'))
        self.assertFalse(answer_by_alias('1234', '1234'))
        self.assertFalse(answer_by_alias('MD3ZZZ-0', 'MD3ZZZ'))

    def test_number_is_a_destination(self):
        self.assertEqual(command_target(b'C 1234'), '1234')
        self.assertEqual(command_target(b'C 2 1234'), '1234')
        self.assertIsNone(command_target(b'c 73'))          # chat


if __name__ == '__main__':
    unittest.main()
