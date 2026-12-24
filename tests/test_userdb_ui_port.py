"""S2 facade of the User-DB (UserDB/userdb_ui_port.py, GUI>KOORDINATION-294 Q8): contract test of
core/ui_port/REGISTRIEREN.md plus own cases - names/types/distances of calls without making entries, the
startup notice state, the limits and roles. Calls invented (MD<n>xxx)."""
import threading
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from core.ui_port import LocalClient
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


def _udb():
    from UserDB.UserDBmain import UserDB
    db = UserDB()
    ent = db.get_entry('MD1ABC', add_new=True)
    ent.Name, ent.TYP, ent.Distance = 'Ann', 'BBS', 123.456
    sysop = db.get_entry('MD3OPS', add_new=True)
    sysop.TYP, sysop.PRmail = 'SYSOP', 'MD3OPS@MD4BBS.#XX.DEU.EU'
    db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
    db.get_entry('MD2XYZ', add_new=True).Distance = -1
    return db


class TestUserDbUiPortContract(TmpDataDirMixin, AreaContract, unittest.TestCase):
    MODULE = 'UserDB.userdb_ui_port'
    AREA = 'userdb'
    SAMPLE_ARGS = {'calls': ['MD1ABC', 'MD9ZZZ'], 'call': 'MD3OPS-2'}

    def make_core(self):
        core = fake_core()
        db = _udb()
        # the leak scan takes the region part of a hierarchical BBS address ('.#XX.DEU.EU') for a host name -
        # reported to DEV-Core; a home BBS address is radio data. The contract sample uses the flat form.
        db.get_entry('MD3OPS', add_new=False).PRmail = 'MD3OPS@MD4BBS'
        core.get_userDB = lambda: db
        return core


class TestUserDbQueries(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.core = fake_core()
        self.db = _udb()
        self.core.get_userDB = lambda: self.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.client = LocalClient(self.core, role='operator')

    def test_stations(self):
        got = self.client.query('userdb.stations', calls=['md1abc', 'MD1ABC-7', 'MD2XYZ', 'MD9ZZZ', '', 'MD1ÄB', 7])
        self.assertEqual(got, {'MD1ABC': {'name': 'Ann', 'typ': 'BBS', 'dist': 123.5},
                               'MD1ABC-7': {'name': 'Ann', 'typ': '', 'dist': None},     # name of the base call
                               'MD2XYZ': {'name': '', 'typ': '', 'dist': None}})
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))                   # nothing made

    def test_limit(self):
        with self.assertRaises(Exception):
            self.client.query('userdb.stations', calls=[f'MD{i % 10}A{i}' for i in range(201)])

    def test_state(self):
        self.assertEqual(self.client.query('userdb.state'), {'save_blocked': False})
        self.db._save_blocked = True
        self.assertEqual(self.client.query('userdb.state'), {'save_blocked': True})

    def test_prmail(self):
        self.assertEqual(self.client.query('userdb.prmail', call='md3ops-2'), 'MD3OPS@MD4BBS.#XX.DEU.EU')
        for call in ('MD9ZZZ', '', 'MD3ÖPS'):
            self.assertEqual(self.client.query('userdb.prmail', call=call), '', call)
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))
        self.assertEqual(self.client.query('userdb.prmail_all'), ['MD3OPS@MD4BBS.#XX.DEU.EU'])

    def test_roles(self):
        from core.ui_port import QUERIES
        self.assertEqual((QUERIES['userdb.stations'].role, QUERIES['userdb.state'].role), ('operator', 'viewer'))
        self.assertEqual({QUERIES[n].role for n in ('userdb.prmail', 'userdb.prmail_all')}, {'operator'})

    def test_listed_in_areas(self):
        from core.ui_port import areas
        self.assertIn('UserDB.userdb_ui_port', areas.AREA_MODULES)
        self.assertEqual(areas.load(['UserDB.userdb_ui_port']).get('UserDB.userdb_ui_port', ''), '')


if __name__ == '__main__':
    unittest.main()
