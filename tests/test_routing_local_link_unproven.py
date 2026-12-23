"""
C5 (rights bug hunt R42, CORE>NETROM-13): a call taken over from an alias or a 'reconnected to' line
(conn.call_unproven), or one the user's CLI calls unproven (Telnet guest without login), must stay unproven at the
station behind a local link (node 'C <station>'), also over two hops. Before, the target session had no
call_unproven at all: the station CLI took the call as proven (SYS auto login, rights of its level, user DB writes).
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cli_main.cliMain import DefaultCLI
from core.routing import local_link
from tests import test_routing_local_link as _ll


def station_cli_says_unproven(session) -> bool:
    """what the station CLI on this session decides (DefaultCLI.conn_call_unproven reads the connection)"""
    probe = object.__new__(DefaultCLI)
    probe._connection = session
    probe._logTag = 'test: '
    return probe.conn_call_unproven()


class TestCallUnproven(unittest.TestCase):
    def test_sources(self):
        self.assertTrue(local_link.call_unproven(SimpleNamespace(call_unproven=True)))
        self.assertFalse(local_link.call_unproven(SimpleNamespace(call_unproven=False)))
        self.assertFalse(local_link.call_unproven(SimpleNamespace()))
        guest_cli = SimpleNamespace(call_unproven=lambda: True)
        self.assertTrue(local_link.call_unproven(SimpleNamespace(cli=guest_cli)))
        logged_in = SimpleNamespace(call_unproven=lambda: False)
        self.assertFalse(local_link.call_unproven(SimpleNamespace(cli=logged_in)))

    def test_fail_closed_and_fakes(self):
        broken = SimpleNamespace(call_unproven=lambda: 1 / 0)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(local_link.call_unproven(SimpleNamespace(cli=broken)))
        odd = SimpleNamespace(call_unproven=lambda: 'maybe')         # no bool (MagicMock CLI of other tests)
        self.assertFalse(local_link.call_unproven(SimpleNamespace(cli=odd)))


class TestOverLocalLink(_ll.TestLocalLink):
    """ Reuses the local link fixture (only the tests of this class run here). """

    def test_alias_call_stays_unproven(self):
        self.user.call_unproven = True                   # e.g. call_by_alias on the user's AX.25 link
        uplink, err = self.connect('BBS')
        self.assertEqual(err, '')
        target = self.target_of(uplink)
        self.assertIs(target.call_unproven, True)
        self.assertTrue(station_cli_says_unproven(target))
        self.assertFalse(getattr(uplink, 'call_unproven', False))    # only the target side

    def test_guest_cli_counts_too(self):
        self.user.cli.call_unproven = lambda: True
        uplink, _err = self.connect('BBS')
        self.assertTrue(station_cli_says_unproven(self.target_of(uplink)))

    def test_two_hops_stay_unproven(self):
        self.user.call_unproven = True
        uplink, _err = self.connect('BBS')
        target = self.target_of(uplink)
        self.run_core()
        uplink2, err = local_link.connect(self.eng, target, 'MD3BBB')
        self.assertEqual(err, '')
        self.assertTrue(station_cli_says_unproven(self.target_of(uplink2)))

    def test_session_default_and_read_only(self):
        from ax25.ax25_netrom.local_link import LocalLinkSession
        uplink, _err = self.connect('BBS')
        self.assertIs(uplink.call_unproven, False)
        self.assertIsInstance(LocalLinkSession.__dict__['call_unproven'], property)
        with self.assertRaises(AttributeError):
            uplink.call_unproven = True

    def test_proven_call_stays_proven(self):
        uplink, _err = self.connect('BBS')
        self.assertFalse(station_cli_says_unproven(self.target_of(uplink)))


def _skip_inherited(cls):
    for name in dir(_ll.TestLocalLink):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


_skip_inherited(TestOverLocalLink)


if __name__ == '__main__':
    unittest.main()
