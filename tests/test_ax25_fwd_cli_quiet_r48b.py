"""
F3 (TestBBS R48b night test, TESTBBS>KOORDINATION-112; live case: outgoing forward over the own node).

Box A forwards over its own node (AutoConnTask via_node: local link box -> node, script 'C <partner>'). The
forward task gives its connection a NoneCLI, and NoneCLI.cli_exec still runs the station ID check
(_software_identifier). The other side's '{PoPTNode-2.127.64-0DC?}' (the '?' asks for our name) came in before the
onward connect was taken, so A sent '\\rN VN A Box\\r' to B; B read it as its first line, no SID, and refused the
forward. On the direct L2 way the forward takes the data at once, so the line never came.

Now the CLI sends nothing by itself (name, //SI, PRP handshake) on a forward task connection, on one with a running
BBS forward, and on one linked through to another station. The station ID is still taken. Invented calls
(MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from ax25.ax25_netrom.local_link import LocalLinkSession
from cfg.constant import CLI_TYP_NO_CLI, CLI_TYP_TASK_FWD
from cli import NoneCLI
from cli.cli_main.cliMain import DefaultCLI
from tests import test_bbs_fwd_via_node as vn

NODE_ID_ASKS_NAME = b'{PoPTNode-2.127.64-0DC?}\r'


class _Sent:
    """ records what a given session sends (LocalLinkSession.send_data) """

    def __init__(self, test, session):
        self.data = []
        orig = LocalLinkSession.send_data

        def rec(s, data, *a, **kw):
            if s is session:
                self.data.append(bytes(data))
            return orig(s, data, *a, **kw)
        patcher = mock.patch.object(LocalLinkSession, 'send_data', rec)
        patcher.start()
        test.addCleanup(patcher.stop)


class TestForwardOverTheOwnNode(vn.Base):
    """ the flow of the capture: script 'C MD6BOX', the other side's station ID with '?', then 'connected to' """
    setUp = vn.TestAutoConnTask.setUp
    task = vn.TestAutoConnTask.task

    def test_no_name_line_before_the_onward_connect(self):
        task = self.task()
        uplink = task._connection
        uplink._stat_cfg['stat_parm_Name'] = 'VN A Box'
        self.assertEqual(uplink.cli_type, CLI_TYP_TASK_FWD)
        sent = _Sent(self, uplink)
        self.run_core()                                     # the script sends 'C MD6BOX'
        self.link_partner(uplink)
        self.answer(uplink, NODE_ID_ASKS_NAME)
        self.run_core()
        self.assertEqual(sent.data, [], 'the forward connection sent a line of its own')
        self.assertEqual(getattr(uplink.cli.stat_identifier, 'typ', ''), 'NODE')     # still taken
        self.answer(uplink, b'*** connected to MD6BOX\r')
        task.crone()
        task.crone()
        self.bbs.init_tx_fwd.assert_called_once_with(uplink)
        self.assertEqual(sent.data, [])

    def test_counter_check_plain_session_still_sends_its_name(self):
        # the same NoneCLI on a connection that is no forward task, not linked: the name goes out as before
        uplink = self.connect_out()[0]
        self.run_core()
        uplink._stat_cfg['stat_parm_Name'] = 'VN A Box'
        uplink.cli = NoneCLI(uplink)
        uplink.cli_type = CLI_TYP_NO_CLI
        sent = _Sent(self, uplink)
        # B-0564: a node ID gets no bare 'N <name>' any more (PoPTNode reads it as NODES); a SYSOP ID gets '//N'
        self.answer(uplink, b'{PoPT-2.127.64-0DC?}\r')
        self.run_core()
        self.assertEqual(len(sent.data), 1)
        self.assertTrue(sent.data[0].startswith(b'\r//N VN A Box\r'), sent.data)


def _cli(**conn):
    cli_obj = DefaultCLI.__new__(DefaultCLI)
    cli_obj._connection = NS(**conn)
    return cli_obj


class TestRule(unittest.TestCase):

    def test_forward_task(self):
        self.assertFalse(_cli(cli_type=CLI_TYP_TASK_FWD)._may_send_on_its_own())

    def test_running_bbs_forward(self):
        self.assertFalse(_cli(cli_type='BOX', bbs_connection=object())._may_send_on_its_own())

    def test_linked_through(self):
        self.assertFalse(_cli(cli_type=CLI_TYP_NO_CLI, is_link=True)._may_send_on_its_own())

    def test_served_connection(self):
        self.assertTrue(_cli(cli_type='USER', bbs_connection=None, is_link=False)._may_send_on_its_own())
        self.assertTrue(_cli()._may_send_on_its_own())                 # stand-in without the flags
        self.assertTrue(_cli(cli_type='USER', bbs_connection=False)._may_send_on_its_own())     # forward refused

    def test_mock_link_flag_is_no_flag(self):
        self.assertTrue(_cli(cli_type='USER', is_link=mock.Mock())._may_send_on_its_own())

    def test_unreadable_sends_nothing(self):
        class Boom:
            @property
            def cli_type(self):
                raise RuntimeError('half built')
        cli_obj = DefaultCLI.__new__(DefaultCLI)
        cli_obj._connection = Boom()
        self.assertFalse(cli_obj._may_send_on_its_own())


if __name__ == '__main__':
    unittest.main()
