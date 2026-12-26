"""
KOORDINATION>CORE-113 (Security-382): a call that came only from a node's line ('*** reconnected to', an exact
typed C - call_unproven) or a local link of a claimed call must never become the converse host partner in the
name of another station: it stays a normal user, one log line per link. Invented calls.
"""
import unittest
from unittest.mock import patch

import cli  # noqa: F401  (import order)
from tests.test_converse_links import Clock, Wire, station, cfg, link_cfg, FakeConn


class TestUnprovenPartnerCall(unittest.TestCase):
    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wire = Wire()
        self.st = station('md2nod', self.wire, Clock(),
                          cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept')]), {})

    def test_unproven_call_is_a_user(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.call_unproven = True
        with self.assertLogs(level='WARNING') as cm:
            self.assertFalse(self.st.lc.is_host_partner(conn))
            self.assertFalse(self.st.lc.accept_host_link(conn))
        self.assertEqual(len([r for r in cm.output if 'unproven' in r]), 1)      # once per link

    def test_proven_call_still_the_partner(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.call_unproven = False
        self.assertTrue(self.st.lc.is_host_partner(conn))
        self.assertTrue(self.st.lc.accept_host_link(conn))

    def test_raising_proof_is_a_user(self):
        """ SECURITY>CORE-53: fail closed - a property that raises or a CLI answer that is no bool """
        class Raising(FakeConn):
            @property
            def call_unproven(self):
                raise RuntimeError('boom')
        conn = Raising(self.wire, 'MD1NOD')
        with self.assertLogs(level='WARNING'):
            self.assertFalse(self.st.lc.accept_host_link(conn))
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.call_unproven = None
        conn.cli = type('Cli', (), {'call_unproven': lambda self: 'yes'})()
        with self.assertLogs(level='WARNING'):
            self.assertFalse(self.st.lc.is_host_partner(conn))

    def test_cli_says_guest(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.cli = type('Cli', (), {'call_unproven': lambda self: True})()
        with self.assertLogs(level='WARNING'):
            self.assertFalse(self.st.lc.accept_host_link(conn))


if __name__ == '__main__':
    unittest.main()
