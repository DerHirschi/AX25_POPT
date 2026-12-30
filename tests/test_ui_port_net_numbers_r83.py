"""
R83 (DEV-Web review W2-1, KOORDINATION): commands._check_size limited texts, lists, dicts and depth, but no number -
a network client could send 10**100000 (inside NET_MAX_BYTES), and str(), ** or a range on it cost seconds of the
core. Now an int from the network fits in 64 bits and a float is finite; bool stays; local callers are not limited
(as the other limits). Queries check their arguments the same way (Command.check_args).
"""
import unittest
from unittest import mock

from core.ui_port import commands
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.commands import COMMANDS, CommandRefused, command
from tests.test_ui_port_s2_facade import Conn, fake_core, tasker_round


class NetNumbersTest(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_numbers_from_the_net(self):
        big = commands.NET_MAX_INT
        with mock.patch.dict(COMMANDS):
            command('t.num', role='viewer', local_only=False, args={'v': object})(lambda core, v: None)
            net, loc = NetSession(self.core, 'viewer'), LocalClient(self.core)
            for i, bad in enumerate((10 ** 100000, big + 1, -big - 2, [1, {'a': 10 ** 30}], float('inf'),
                                     float('nan'), -float('inf'))):
                with self.subTest(bad=i), self.assertRaises(CommandRefused):     # never str() of 10**100000
                    net.call('t.num', v=bad)
            for i, good in enumerate((0, -1, big, -big - 1, True, False, 1.5, -1e300, [3, {'a': 2 ** 40}])):
                with self.subTest(good=i):
                    self.assertGreater(net.call('t.num', v=good), 0)
                    tasker_round(self.core)
            self.assertGreater(loc.call('t.num', v=10 ** 30), 0)         # local: not limited
            tasker_round(self.core)

    def test_check_size_direct(self):
        for bad in (10 ** 19, float('nan')):
            with self.assertRaises(CommandRefused):
                commands._check_size('t', {'v': bad})
        commands._check_size('t', {'v': 2 ** 62, 'b': True})


if __name__ == '__main__':
    unittest.main()
