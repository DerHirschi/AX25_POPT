"""
Telnet robustness probe (tests/telnet_probe.py, black box over TCP) against the full in-process stack:
TCP client -> TelnetServer -> TelnetPort -> AX25Conn -> node CLI. The same probe runs in DEV-Testwache's
end-to-end run against a real PoPT instance. After each probe: a fresh login still works (inside the probe)
and nothing is left over (session, station, reserved call, AX.25 connection, thread, file descriptor).

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import threading
import unittest

from tests.telnet_probe import Probe, main as probe_main
from tests.test_telnet_dauerbetrieb import _Stack, USERS, open_fds


class TestRobustProbe(_Stack):

    def setUp(self):
        super().setUp()
        self.probe = Probe(self.addr, USERS[0], prompt=b')>')
        self.probe.health()                     # warm up: lazily started threads (access log writer)
        self.assert_all_gone()
        self.threads = {t.name for t in threading.enumerate()}
        self.fds = open_fds()

    def run_probe(self, name):
        (result,) = self.probe.run([name])
        self.assertTrue(result[1], result)
        self.assert_all_gone()
        new = {t.name for t in threading.enumerate()} - self.threads
        self.assertFalse(new, f'new threads after {name}: {new}')
        if self.fds >= 0:
            self.assertLessEqual(open_fds(), self.fds + 3, name)

    def test_iac_storm(self):
        self.run_probe('iac_storm')

    def test_iac_split(self):
        self.run_probe('iac_split')

    def test_sb_endless(self):
        self.run_probe('sb_endless')

    def test_iac_online(self):
        self.run_probe('iac_online')

    def test_long_line_login(self):
        self.run_probe('long_line_login')

    def test_long_line_online(self):
        self.run_probe('long_line_online')

    def test_binary_login(self):
        self.run_probe('binary_login')

    def test_binary_online(self):
        self.run_probe('binary_online')

    def test_abort_login(self):
        self.run_probe('abort_login')

    def test_command_line(self):
        host, port = self.addr
        self.assertEqual(probe_main([host, str(port), '--call', USERS[1], '--prompt', ')>',
                                     '--only', 'iac_split']), 0)
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
