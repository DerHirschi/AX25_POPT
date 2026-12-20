"""
L3 (TELNET-16): the guest status of a telnet login is bound to the connection and travels with
the user - over local links (node 'BBS', sysop alias 'C <station>'), into PRP function rights
and the converse host link check. A guest never gets the rights of the call it claims.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from UserDB.rights_manager import fixed_rights_level, PRPRightsManager, GUEST_LEVEL
from tests import test_routing_local_link as _ll
from tests.test_converse_links import Clock, Wire, station, cfg, link_cfg, FakeConn


class TestFixedRightsLevel(unittest.TestCase):
    def test_attribute_wins(self):
        self.assertEqual(fixed_rights_level(SimpleNamespace(fixed_rights_level='guest')), 'guest')
        self.assertEqual(fixed_rights_level(SimpleNamespace()), '')
        self.assertEqual(fixed_rights_level(None), '')

    def test_mock_connection_is_no_guest(self):
        """ MagicMock connections in other tests: no str level, no real port check -> '' """
        self.assertEqual(fixed_rights_level(MagicMock()), '')

    def test_port_check(self):
        port = SimpleNamespace(is_guest_user=lambda conn: True)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), GUEST_LEVEL)
        port = SimpleNamespace(is_guest_user=lambda conn: False)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), '')

    def test_port_check_fails_safe(self):
        port = SimpleNamespace(is_guest_user=lambda conn: 1 / 0)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), GUEST_LEVEL)


class TestGuestOverLocalLink(_ll.TestLocalLink):
    """ Reuses the local link fixture of DEV-NetRom/DEV-CLI (only the guest tests run here). """

    def test_guest_stays_guest_over_two_hops(self):
        self.user.fixed_rights_level = 'guest'
        uplink, err = self.connect('BBS')                 # node CLI 'BBS' or sysop alias 'C BBS'
        self.assertEqual(err, '')
        target = self.target_of(uplink)
        self.assertEqual(target.to_call_str, _ll.USER)
        self.assertEqual(fixed_rights_level(target), 'guest')
        self.run_core()
        uplink2, err = local_link_connect(self, target, 'MD3BBB')    # BBS -> next station
        self.assertEqual(err, '')
        self.assertEqual(fixed_rights_level(self.target_of(uplink2)), 'guest')

    def test_normal_user_keeps_call_rights(self):
        uplink, _err = self.connect('BBS')
        self.assertEqual(fixed_rights_level(self.target_of(uplink)), '')


def local_link_connect(case, conn, dest):
    from core.routing import local_link
    return local_link.connect(case.eng, conn, dest)


def _skip_inherited(cls):
    for name in dir(_ll.TestLocalLink):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


_skip_inherited(TestGuestOverLocalLink)


class TestPRPFunctionRights(unittest.TestCase):
    def setUp(self):
        from UserDB.UserDBmain import UserDB
        self.user_db = UserDB()
        entry = self.user_db.get_entry('MD1ADM', add_new=True)
        entry.rights = 'admin'
        self.addCleanup(self.user_db.db.pop, 'MD1ADM', None)

    def rights(self, conn):
        prp_root = SimpleNamespace(connection=conn,
                                   prp_auth=SimpleNamespace(is_authenticated=lambda call: True))
        rm = PRPRightsManager(SimpleNamespace(userDB=self.user_db), prp_root=prp_root)
        rm._send_denied_response = lambda msg: None
        return rm

    def test_guest_has_no_prp_functions(self):
        rm = self.rights(SimpleNamespace(fixed_rights_level='guest'))
        for fnc in ('remote_monitor', 'cli_esc', 'prp_admin', 'gui_rem_mon'):
            self.assertFalse(rm.is_function_allowed('MD1ADM', fnc), fnc)

    def test_password_login_keeps_call_rights(self):
        rm = self.rights(SimpleNamespace())
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'prp_admin'))
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'remote_monitor'))


class TestConverseHostLink(unittest.TestCase):
    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wire = Wire()
        self.st = station('md2nod', self.wire, Clock(),
                          cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept')]), {})

    def test_guest_with_partner_call_is_no_host_link(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.fixed_rights_level = 'guest'
        self.assertFalse(self.st.lc.is_host_partner(conn))
        self.assertFalse(self.st.lc.accept_host_link(conn))

    def test_partner_without_guest_status(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        self.assertTrue(self.st.lc.is_host_partner(conn))
        self.assertTrue(self.st.lc.accept_host_link(conn))


if __name__ == '__main__':
    unittest.main()
