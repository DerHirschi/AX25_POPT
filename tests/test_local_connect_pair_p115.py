"""
PRIO 115 (live 2.127.91, second finding): the N191 rule 'one local connect per pair' counted the uplinks of the BBS
forward over the own node (connect_outgoing without dest, onward_detect). While a forward link box > node ran or
hung, the sysop's local connect from the box's call to the node was refused with 'busy, already linked'.
Harness of tests/test_routing_local_link (invented calls MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest

from core.routing import local_link
from tests import test_routing_local_link as rl

BOX, NODE = 'MD2BOX', 'MD1NOD'


class TestPairRuleAndForwardLinks(unittest.TestCase):
    setUp = rl.TestLocalLink.setUp
    run_core = rl.TestLocalLink.run_core

    def forward_link(self):
        uplink, err = local_link.connect_outgoing(self.eng, BOX, channel=11, port_id=1)
        self.assertEqual(err, '')
        self.assertTrue(uplink.onward_detect)
        return uplink

    def local(self):
        return local_link.connect_outgoing(self.eng, BOX, channel=4, dest=NODE, popt=self.popt)

    def test_local_connect_while_forward_links_run(self):
        fwd = [self.forward_link() for _ in range(3)]       # live: 3-4 forward tasks at once
        self.run_core()
        uplink, err = self.local()
        self.assertEqual(err, '')
        self.assertIsNotNone(uplink)
        self.assertFalse(uplink.onward_detect)
        self.assertTrue(all(not f.is_disco() for f in fwd))   # the forward links are not touched

    def test_second_local_connect_still_refused(self):
        self.forward_link()
        first, _ = self.local()
        self.assertIsNotNone(first)
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertEqual(self.local()[0], None)
        self.assertIn('busy, already linked', ''.join(logs.output))

    def test_forward_links_never_refused_by_the_rule(self):
        self.local()
        self.forward_link()             # the R48 way has no pair rule (to_node), with a local connect running
        self.forward_link()


if __name__ == '__main__':
    unittest.main()
