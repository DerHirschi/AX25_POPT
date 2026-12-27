"""
R72 PRIO 106 (KOORDINATION): the facade query rights.function_right(call, name) -> bool for the setup check
(DEV-Plan-Wizard rule "no peer station has gpio.read"): userdb.access shows only inherited rights, this one asks the
real rights check (PRPRightsManager.is_cli_right(call, name, True), as prp_gpio/wiring.make_has_right).
Admin and local only; only names of FUNCTION_RIGHTS; a valid call; never writes.
"""
import unittest

import UserDB.rights_ui_port  # noqa: F401  (registers rights.*)
from core.rights.registry import FUNCTION_RIGHTS
from core.ui_port import QUERIES, LocalClient
from core.ui_port.commands import CommandRefused, dispatch
from test_rights_n54 import RightsCase, _FakeDB, entry
from test_ui_port_s2_facade import cid, fake_core, tasker_round

NAME = 'rights.function_right'
BOTH = 'MD1GPI'
READ = 'MD2RD'
ADMIN = 'MD4ADM'
BLOCKED = 'MD6BLK'


class FunctionRightTest(RightsCase):
    def setUp(self):
        super().setUp()
        self.entries = {BOTH: entry(rights={'no_login': [], 'with_login': ['gpio_read', 'gpio_set']}),
                        READ: entry(rights={'no_login': ['gpio_read'], 'with_login': []}),
                        ADMIN: entry(rights='admin'),
                        BLOCKED: entry(rights={'no_login': [], 'with_login': ['gpio_read']}, blocked=True)}
        self.udb = _FakeDB(self.entries)
        self.before = {c: (e.rights, e.blocked) for c, e in self.entries.items()}
        self.core = fake_core()
        self.core.get_userDB = lambda: self.udb
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        tasker_round(self.core)
        self.client = LocalClient(self.core)

    def ask(self, call, name):
        return self.client.query(NAME, call=call, name=name)

    def test_registered_admin_local_only(self):
        entry_ = QUERIES.get(NAME)
        self.assertIsNotNone(entry_)
        self.assertEqual(entry_.role, 'admin')
        self.assertTrue(entry_.local_only)

    def test_operator_and_net_refused(self):
        for origin, role in (('local', 'operator'), ('net', 'operator'), ('net', 'admin')):
            with self.subTest(origin=origin, role=role):
                with self.assertRaises(CommandRefused):
                    dispatch(self.core, origin, role, NAME, {'call': BOTH, 'name': 'gpio_read'},
                             client=cid(self.core, origin, role))

    def test_own_rights_count(self):
        """ the own rights of the entry, which userdb.access does not show """
        self.assertIs(self.ask(BOTH, 'gpio_read'), True)
        self.assertIs(self.ask(BOTH, 'gpio_set'), True)
        self.assertIs(self.ask(READ, 'gpio_read'), True)         # in no_login: counts with the login
        self.assertIs(self.ask(READ, 'gpio_set'), False)

    def test_ssid_and_lower_case(self):
        self.assertIs(self.ask('md1gpi', 'gpio_read'), True)     # lower case
        self.assertIs(self.ask('MD1GPI-7', 'gpio_read'), False)  # an SSID: only this call (SECURITY-540 K1)

    def test_never_from_a_level_or_unknown_call(self):
        self.assertIs(self.ask(ADMIN, 'gpio_read'), False)       # explicit_only: not even admin
        self.assertIs(self.ask('MD9ZZZ', 'gpio_read'), False)    # no entry: the default level

    def test_blocked_and_block_list(self):
        self.assertIs(self.ask(BLOCKED, 'gpio_read'), False)
        self.glb['block_list'] = [BOTH]
        self.assertIs(self.ask(BOTH, 'gpio_read'), False)

    def test_bad_arguments_refused(self):
        for call, name in ((BOTH, 'MH'), (BOTH, 'all'), (BOTH, 'gpio.read'), (BOTH, ''),
                           ('', 'gpio_read'), ('MD1 GPI', 'gpio_read'), ('MD1GPI-1-2', 'gpio_read'),
                           ('x' * 20, 'gpio_read')):
            with self.subTest(call=call, name=name):
                with self.assertRaises(Exception):
                    self.ask(call, name)

    def test_every_function_right_answers_a_bool(self):
        for name in FUNCTION_RIGHTS:
            with self.subTest(name=name):
                self.assertIsInstance(self.ask(ADMIN, name), bool)

    def test_never_writes(self):
        for name in ('gpio_read', 'gpio_set'):
            for call in self.entries:
                self.ask(call, name)
        self.assertEqual({c: (e.rights, e.blocked) for c, e in self.entries.items()}, self.before)
        self.assertEqual(self.glb['block_list'], [])

    def test_no_userdb(self):
        self.core.get_userDB = lambda: None
        with self.assertRaises(Exception):
            self.ask(BOTH, 'gpio_read')


if __name__ == '__main__':
    unittest.main()
