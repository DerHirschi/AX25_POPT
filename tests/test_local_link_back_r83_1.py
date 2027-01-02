"""
R83-1 B4 (KOORDINATION>CORE-346): 'C <own call>' in the own node was refused as 'loop' (core/routing/local_link.
connect: the station is in the user's chain). A user whose connection ends in the node station and who has its call
(MD1NOD-2 at MD1NOD) gets a new local link to it, as an AX.25 connect MD1NOD-2 > MD1NOD would; with the very same
call the sender takes the next free SSID (one address pair is never both ends). Real loops stay refused.
Harness of tests/test_routing_local_link.py. Calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.local_link import LocalLinkSession
from tests import test_routing_local_link as rl


class TestBackToOwnStation(rl.TestLocalLink):
    # only the new cases; the inherited ones run in their own module
    def setUp(self):
        super().setUp()

    def _back(self, user_call):
        self.user = rl.FakeUser(my_call='MD1NOD', to_call=user_call)
        uplink, err = self.connect('POPTNO')
        self.assertEqual(err, '')
        self.assertIsInstance(uplink, LocalLinkSession)
        self.user.cli.change_cli_state(4)
        target = self.target_of(uplink)
        self.run_core()
        self.assertIn('*** Connected to POPTNO:MD1NOD', self.user.out.decode())
        self.assertIn(b'CTEXT MD1NOD', self.user.out)
        return target

    def test_ssid_user_back_to_own_station(self):
        target = self._back('MD1NOD-2')
        self.assertEqual((target.my_call_str, target.to_call_str), ('MD1NOD', 'MD1NOD-2'))

    def test_same_call_takes_next_ssid(self):
        target = self._back('MD1NOD')
        self.assertEqual((target.my_call_str, target.to_call_str), ('MD1NOD', 'MD1NOD-1'))

    def test_other_user_still_refused(self):
        self.assertEqual(self.connect('POPTNO'), (None, '*** Failure with POPTNO:MD1NOD'))

    def test_longer_chain_still_a_loop(self):
        self.user = rl.FakeUser(my_call='MD1NOD', to_call='MD1NOD-2')
        up1, _ = self.connect('BBS')
        bbs = self.target_of(up1)
        self.run_core()
        self.assertEqual(self.connect('POPTNO', bbs), (None, '*** Failure with POPTNO:MD1NOD'))


def load_tests(loader, tests, pattern):
    """ only this module's own cases (not the inherited ones of TestLocalLink) """
    suite = unittest.TestSuite()
    for name in ('test_ssid_user_back_to_own_station', 'test_same_call_takes_next_ssid',
                 'test_other_user_still_refused', 'test_longer_chain_still_a_loop'):
        suite.addTest(TestBackToOwnStation(name))
    return suite


if __name__ == '__main__':
    unittest.main()
