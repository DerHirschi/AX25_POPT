"""
KOORDINATION>CORE-113 (Security-382), fix 7b940270b: an unproven call (a node's line, a claimed local link) never
becomes the converse host partner, it stays a user; exactly one log line per link. Independent tests and a
mutation probe of DEV-Testwache. Station and fakes from tests/test_converse_links. Calls made up.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from tests.log_assert import assert_no_logs
from tests.test_converse_links import Clock, Wire, station, cfg, link_cfg, FakeConn


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        p.start()
        self.addCleanup(p.stop)
        self.wire = Wire()
        self.clock = Clock()
        self.st = station('md2nod', self.wire, self.clock,
                          cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept')]), {})
        self.lc = self.st.lc

    def conn(self, unproven):
        c = FakeConn(self.wire, 'MD1NOD')
        if unproven is not None:
            c.call_unproven = unproven
        return c

    def unproven_lines(self, cm):
        return [r for r in cm.output if 'unproven' in r]


class UnprovenIsAUser(Base):
    def test_never_partner_never_host_link(self):
        c = self.conn(True)
        with self.assertLogs(level='WARNING'):
            self.assertFalse(self.lc.is_host_partner(c))
            self.assertFalse(self.lc.accept_host_link(c))

    def test_exactly_one_line_per_link_over_many_calls(self):
        c = self.conn(True)
        with self.assertLogs(level='WARNING') as cm:
            for _ in range(5):
                self.lc.is_host_partner(c)
                self.lc.accept_host_link(c)
        self.assertEqual(len(self.unproven_lines(cm)), 1)

    def test_one_line_per_link_also_after_ten_minutes(self):
        """ the order: exactly one log line per link - the same link much later gives no second one """
        c = self.conn(True)
        with self.assertLogs(level='WARNING') as cm:
            self.lc.is_host_partner(c)
            self.clock.t += 700
            self.lc.is_host_partner(c)
        self.assertEqual(len(self.unproven_lines(cm)), 1, cm.output)

    def test_a_second_link_has_its_own_line(self):
        a, b = self.conn(True), self.conn(True)
        with self.assertLogs(level='WARNING') as cm:
            self.lc.is_host_partner(a)
            self.lc.is_host_partner(b)
        self.assertEqual(len(self.unproven_lines(cm)), 2)

    def test_log_names_the_call_and_says_user(self):
        with self.assertLogs(level='WARNING') as cm:
            self.lc.is_host_partner(self.conn(True))
        (line,) = self.unproven_lines(cm)
        self.assertIn('MD1NOD', line)
        self.assertIn('user', line)


class FailClosed(Base):
    """ B-0318 (as local_link.call_unproven): an answer that is no bool, or a proof that raises, is unproven """

    def test_non_bool_truthy_is_unproven(self):
        for v in (1, 'yes', mock.Mock()):
            with self.subTest(v=v):
                self.setUp()
                c = self.conn(v)
                self.assertFalse(self.lc.is_host_partner(c), 'a call proof that is no bool counts as unproven')

    def test_raising_proof_is_unproven_and_does_not_raise(self):
        class Broken(FakeConn):
            @property
            def call_unproven(self):
                raise RuntimeError('state lost')
        c = Broken(self.wire, 'MD1NOD')
        try:
            got = self.lc.is_host_partner(c)
        except RuntimeError:
            self.fail('is_host_partner raised')
        self.assertFalse(got)


class Counter(Base):
    def test_proven_call_still_the_partner_no_log(self):
        for v in (False, None):                          # None: no attribute (a connection type without it)
            with self.subTest(v=v):
                self.setUp()
                c = self.conn(v)
                with assert_no_logs(self, level='WARNING'):
                    self.assertTrue(self.lc.is_host_partner(c))
                    self.assertTrue(self.lc.accept_host_link(c))

    def test_other_call_not_a_partner_anyway(self):
        c = FakeConn(self.wire, 'MD9XXX')
        c.call_unproven = False
        self.assertFalse(self.lc.is_host_partner(c))


if __name__ == '__main__':
    unittest.main()
