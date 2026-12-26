"""S2 facade of the User-DB (UserDB/userdb_ui_port.py, GUI>KOORDINATION-294 Q8, Fern-S2 order 7): contract test
of core/ui_port/REGISTRIEREN.md plus own cases - names/types/distances of calls without making entries, the
startup notice state, the limits and roles; the window part: the plain copy of an entry without passwords, the
writable fields, delete/new/save, rights/telnet/System-Web access, overview and map. Calls invented (MD<n>xxx),
addresses RFC 5737."""
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports, as the Testwache tests)
import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* area (module run of suite.sh, Security KANN)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from core.ui_port import COMMANDS, CommandRefused, LocalClient, QueryRefused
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
    SAMPLE_ARGS = {'calls': ['MD1ABC', 'MD9ZZZ'], 'call': 'MD3OPS-2', 'limit': 10, 'on': False,
                   'password': 'Probe-Mail-1'}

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
        self.assertEqual(self.client.query('userdb.state')['save_blocked'], False)
        self.db._save_blocked = True
        self.assertEqual(self.client.query('userdb.state')['save_blocked'], True)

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

    def test_window_names_local_only_and_roles(self):
        from core.ui_port import QUERIES
        want_q = {'userdb.calls': 'operator', 'userdb.entry': 'admin', 'userdb.sysop_stations': 'operator',
                  'userdb.access': 'admin', 'userdb.overview': 'operator', 'userdb.map_points': 'operator',
                  'userdb.location': 'operator', 'userdb.axip': 'admin', 'userdb.bbs_pw_set': 'admin',
                  'userdb.locations': 'operator'}
        want_c = {'userdb.entry_set': 'admin', 'userdb.entry_new': 'operator', 'userdb.entry_delete': 'admin',
                  'userdb.copy_from_sysop': 'operator', 'userdb.save': 'operator',
                  'userdb.prp_password_set': 'admin', 'userdb.telnet_access_set': 'admin',
                  'userdb.telnet_password_clear': 'admin', 'userdb.sysweb_access_set': 'admin',
                  'userdb.sysweb_password_clear': 'admin'}
        self.assertEqual({n: QUERIES[n].role for n in want_q}, want_q)
        self.assertEqual({n: COMMANDS[n].role for n in want_c}, want_c)
        self.assertTrue(all(QUERIES[n].local_only for n in want_q) and all(COMMANDS[n].local_only for n in want_c))

    def test_distance_for_monitor_rows(self):
        """ R56 (USERDB-67): km of every call asked, None without entry or distance; never a place; limit """
        from core.ui_port.queries import QUERIES
        self.assertEqual((QUERIES['userdb.distance'].role, QUERIES['userdb.distance'].local_only,
                          QUERIES['userdb.distance'].slow), ('operator', True, False))
        self.db.get_entry('MD1ABC', add_new=False).LOC = 'JO31AB'
        got = self.client.query('userdb.distance', calls=['md1abc', 'MD1ABC-7', 'MD2XYZ', 'MD9ZZZ', '', 'MD1ÄB', 7])
        self.assertEqual(got, {'MD1ABC': 123.5, 'MD1ABC-7': None, 'MD2XYZ': None, 'MD9ZZZ': None})
        self.assertNotIn('JO31', repr(got))
        self.assertNotIn('MD9ZZZ', self.db.db)                          # reading never makes an entry
        with self.assertRaises(Exception):
            self.client.query('userdb.distance', calls=['MD1ABC'] * 201)

    def test_bbs_windows(self):
        """ BBS>USERDB-8: AXIP proposal, BBS password yes/no (never the password), places of the path plot """
        admin = LocalClient(self.core)
        ent = self.db.get_entry('MD1ABC', add_new=False)
        ent.AXIP, ent.bbs_pw, ent.LOC = ('192.0.2.7', 10093), 'GEHEIMbbs1', 'JO31AB'
        self.assertEqual(admin.query('userdb.axip', call='MD1ABC-7'), {'host': '192.0.2.7', 'port': 10093})
        self.assertEqual(admin.query('userdb.axip', call='MD9ZZZ'), {})
        got = admin.query('userdb.bbs_pw_set', calls=['MD1ABC-2', 'MD3OPS', 'MD9ZZZ'])
        self.assertEqual(got, {'MD1ABC-2': True, 'MD3OPS': False, 'MD9ZZZ': False})
        self.assertNotIn('GEHEIM', repr(got))
        places = self.client.query('userdb.locations', calls=['MD1ABC', 'MD9ZZZ'])
        self.assertEqual(list(places), ['MD1ABC'])
        self.assertEqual(places['MD1ABC'][2], 'JO31AB')
        self.assertNotIn('MD9ZZZ', self.db.db)                          # reading never makes an entry
        with self.assertRaises(QueryRefused):
            self.client.query('userdb.bbs_pw_set', calls=['MD1ABC'])
        with self.assertRaises(Exception):
            self.client.query('userdb.locations', calls=['MD1ABC'] * 201)

    def test_listed_in_areas(self):
        from core.ui_port import areas
        self.assertIn('UserDB.userdb_ui_port', areas.AREA_MODULES)
        self.assertEqual(areas.load(['UserDB.userdb_ui_port']).get('UserDB.userdb_ui_port', ''), '')



class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, kind, fields):
        self.got.append((kind, fields))


class TestUserDbWindow(TmpDataDirMixin, unittest.TestCase):
    """ Fern-S2 order 7: what the User-DB window reads and writes through the facade """

    def setUp(self):
        super().setUp()
        self.core = fake_core()
        self.db = _udb()
        self.core.get_userDB = lambda: self.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.op = LocalClient(self.core, role='operator')
        self.rec = Rec()
        self.admin.subscribe(self.rec, kinds={'job_done'})
        self.op.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, client, name, /, ask='call', **args):
        """ the job_done of the command (fast: in this thread; slow: from the worker, waited for); ask='query': a
            slow query (its answer is job_done.result) """
        job = getattr(client, ask)(name, **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail(f'{name}: no job_done')

    def test_slow_reads_peer_params_and_net_seen(self):
        """ R56 (USERDB-66): the two DB reads of the window are slow queries - the answer comes as job_done.result """
        from core.ui_port.queries import QUERIES
        for name in ('userdb.peer_params', 'userdb.net_seen'):
            self.assertTrue(QUERIES[name].slow, name)
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True), name)
        recs = [{'call': 'MD1ABC', 'port': 0, 'last_seen': 2}, {'call': 'MD1ABC', 'port': 1, 'last_seen': 1}]
        store = mock.Mock()
        store.get_all_ports.return_value = recs
        self.core.get_peer_params = lambda: store
        done = self.run_job(self.op, 'userdb.peer_params', ask='query', call='md1abc-7')
        self.assertEqual((done['ok'], done['result']), (True, recs))
        store.get_all_ports.assert_called_once_with('MD1ABC-7')
        store.get_all_ports.side_effect = RuntimeError('db gone')
        with self.assertLogs('PoPT', 'WARNING'):
            done = self.run_job(self.op, 'userdb.peer_params', ask='query', call='MD1ABC')
        self.assertEqual((done['ok'], done['result']), (True, None))       # "not available", no error text
        self.core.get_peer_params = lambda: None
        self.assertIsNone(self.run_job(self.op, 'userdb.peer_params', ask='query', call='MD1ABC')['result'])
        with mock.patch('core.net_inventory.seen.net_seen_line', return_value='MD1ABC via MD2XYZ') as line:
            done = self.run_job(self.op, 'userdb.net_seen', ask='query', call='md1abc')
        self.assertEqual(done['result'], 'MD1ABC via MD2XYZ')
        line.assert_called_once_with(self.core, 'MD1ABC', sysop=True)
        self.core.get_database = mock.Mock(side_effect=RuntimeError('no db yet'))
        self.assertEqual(self.run_job(self.op, 'userdb.net_seen', ask='query', call='MD1ABC')['result'], '---')
        self.assertFalse(self.run_job(self.op, 'userdb.net_seen', ask='query', call='MD1 ÄB')['ok'])

    def test_entry_is_a_plain_copy_without_passwords(self):
        ent = self.db.get_entry('MD1ABC', add_new=False)
        ent.sys_pw, ent.bbs_pw, ent.bbs_pw_type, ent.AXIP = 'geheim1', 'geheim2', 'MD5', ('192.0.2.9', 10093)
        ent.sys_pw_parm = [3, 70]
        got = self.admin.query('userdb.entry', call='md1abc')
        self.assertEqual((got['call_str'], got['Name'], got['TYP']), ('MD1ABC', 'Ann', 'BBS'))
        self.assertEqual((got['sys_pw_set'], got['bbs_pw_set'], got['bbs_pw_type']), (True, True, 'MD5'))
        self.assertEqual((got['AXIP'], got['sys_pw_parm'], got['last_conn']), (['192.0.2.9', 10093], [3, 70, 'SYS'],
                                                                              '---'))
        self.assertNotIn('geheim', repr(got))
        self.assertEqual(ent.sys_pw_parm, [3, 70])                          # the stored entry is untouched
        self.assertIsNone(self.admin.query('userdb.entry', call='MD9ZZZ'))
        with self.assertRaises(QueryRefused):
            self.op.query('userdb.entry', call='MD1ABC')

    def test_entry_set_writes_the_changed_fields_like_the_window(self):
        with mock.patch.object(self.db, 'note_local_edit') as note:
            done = self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                                fields={'Name': 'Bob', 'LOC': 'JO31', 'AXIP': ['192.0.2.7', 10093],
                                        'sys_pw_parm': [4, 60, 'PRIV'], 'prp_auto_login': True, 'rights': 'basic',
                                        'sys_pw': 'neu\r\n1', 'bbs_pw': '', 'bbs_pw_type': 'OFF'})
        self.assertTrue(done['ok'], done)
        ent = self.db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.Name, ent.AXIP, ent.sys_pw_parm, ent.prp_auto_login, ent.rights),
                         ('Bob', ('192.0.2.7', 10093), [4, 60, 'PRIV'], True, 'basic'))
        self.assertEqual((ent.sys_pw, ent.bbs_pw, ent.bbs_pw_type), ('neu1', '', 'OFF'))
        self.assertNotEqual((ent.Lat, ent.Lon), (0, 0))                     # place from the locator
        note.assert_called_once_with('MD1ABC', 'M')

    def test_entry_set_refuses_what_the_window_never_writes(self):
        for fields in ({'auth_password': 'x'}, {'gui_pw_hash': 'x'}, {'Name': 7}, {'pac_len': True},
                       {'AXIP': ['192.0.2.7', 70000]}, {'sys_pw_parm': [1, 2]}, {'Info': 'x' * 4001}):
            with self.subTest(fields):
                self.assertFalse(self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC', fields=fields)['ok'])
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).Name, 'Ann')
        done = self.run_job(self.admin, 'userdb.entry_set', call='MD9ZZZ', fields={'Name': 'x'})
        self.assertEqual((done['ok'], done['error']), (False, 'MD9ZZZ: no User-DB entry'))
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))
        with self.assertRaises(CommandRefused):
            self.op.call('userdb.entry_set', call='MD1ABC', fields={'Name': 'x'})

    def test_entry_set_baycom_needs_a_long_stored_password(self):
        """ the window keeps a stored BBS password (it never sees it): BAYCOM needs 5 characters (ALTER rule) -
            refused with the window's text key, password and type kept, the other fields stored """
        ent = self.db.get_entry('MD1ABC', add_new=False)
        ent.bbs_pw, ent.bbs_pw_type = 'old', 'MD5'
        done = self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                            fields={'Name': 'Bob', 'bbs_pw_type': 'BAYCOM'})
        self.assertEqual((done['ok'], done['error']), (False, 'userdb_bbs_pw_short'))
        self.assertEqual((ent.Name, ent.bbs_pw, ent.bbs_pw_type), ('Bob', 'old', 'MD5'))
        ent.bbs_pw = 'abcdefg'
        self.assertTrue(self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                                     fields={'bbs_pw_type': 'BAYCOM'})['ok'])
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type), ('abcdefg', 'BAYCOM'))

    def test_sys_profile_goes_through_set_sys_profile(self):
        with mock.patch.object(self.db, 'set_sys_profile', return_value=True) as setter:
            self.assertTrue(self.run_job(self.admin, 'userdb.entry_set', call='MD1ABC',
                                         fields={'sys_profile': ''})['ok'])
        setter.assert_called_once_with('MD1ABC', '')

    def test_new_delete_copy_save(self):
        self.assertTrue(self.run_job(self.op, 'userdb.entry_new', call='md5new-3')['ok'])
        self.assertIsNotNone(self.db.get_entry('MD5NEW-3', add_new=False, with_ssid=True))
        self.assertTrue(self.run_job(self.admin, 'userdb.entry_delete', calls=['MD5NEW-3', 'MD2XYZ', 'MD9ZZZ'])['ok'])
        self.assertNotIn('MD2XYZ', self.db.db)
        sysop = self.db.get_entry('MD3OPS', add_new=False)
        sysop.QTH = 'Irgendwo'
        self.db.get_entry('MD1ABC', add_new=False).Sysop_Call = 'MD3OPS'
        self.assertTrue(self.run_job(self.op, 'userdb.copy_from_sysop', call='MD1ABC', sysop='MD3OPS')['ok'])
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).QTH, 'Irgendwo')
        self.assertEqual(self.op.query('userdb.sysop_stations', call='MD3OPS'), {'NODE': [], 'BBS': ['MD1ABC']})
        with mock.patch.object(self.db, 'save_data') as save, \
                mock.patch.object(self.db, 'set_distance_for_all') as dist:
            self.assertTrue(self.run_job(self.op, 'userdb.save', distances=True)['ok'])
        save.assert_called_once_with()
        dist.assert_called_once_with()
        self.assertEqual(self.op.query('userdb.calls', typ='SYSOP'), ['MD3OPS'])
        self.assertEqual(self.op.query('userdb.calls'), sorted(self.db.db))

    def test_access_and_passwords(self):
        done = self.run_job(self.admin, 'userdb.prp_password_set', call='MD1ABC-7', password='kurz')
        self.assertFalse(done['ok'])
        self.assertTrue(self.run_job(self.admin, 'userdb.prp_password_set', call='MD1ABC-7',
                                     password='Lang-genug-42')['ok'])
        got = self.admin.query('userdb.access', call='MD1ABC-7')
        # N169: the PRP password is a hash - only 'set' goes to the window, never the password or the hash
        self.assertEqual((got['prp_set'], got['auth_password']), (True, ''))
        self.assertNotIn('Lang-genug-42', repr(got))
        self.assertEqual(got['inherited']['from_base'], False)
        self.assertTrue(self.run_job(self.admin, 'userdb.prp_password_set', call='MD1ABC', password='')['ok'])
        self.assertFalse(self.admin.query('userdb.access', call='MD1ABC')['prp_set'])
        # N169: the SYS password apart, shown to the sysop as before; it leaves the PRP one alone
        self.assertFalse(self.run_job(self.admin, 'userdb.sys_password_set', call='MD1ABC-7', password='kurz')['ok'])
        self.assertTrue(self.run_job(self.admin, 'userdb.sys_password_set', call='MD1ABC-7',
                                     password='Sys-genug-43')['ok'])
        got = self.admin.query('userdb.access', call='MD1ABC')
        self.assertEqual((got['auth_password'], got['prp_set']), ('Sys-genug-43', False))
        self.assertTrue(self.run_job(self.admin, 'userdb.sys_password_set', call='MD1ABC', password='')['ok'])
        self.assertEqual(self.admin.query('userdb.access', call='MD1ABC')['auth_password'], '')
        self.assertTrue(self.run_job(self.admin, 'userdb.telnet_access_set', call='MD1ABC', mode='call')['ok'])
        self.assertEqual(self.admin.query('userdb.access', call='MD1ABC')['telnet']['mode'], 'call')
        self.assertFalse(self.run_job(self.admin, 'userdb.telnet_access_set', call='MD1ABC', mode='open')['ok'])
        self.assertTrue(self.run_job(self.admin, 'userdb.telnet_password_clear', call='MD1ABC')['ok'])
        self.assertTrue(self.run_job(self.admin, 'userdb.sysweb_access_set', call='MD1ABC', role='viewer')['ok'])
        sysweb = self.admin.query('userdb.access', call='MD1ABC')['sysweb']
        self.assertEqual((sysweb['role'], sysweb['pw_set']), ('viewer', False))
        done = self.run_job(self.admin, 'userdb.sysweb_access_set', call='MD1ABC', role='boss')
        self.assertEqual((done['ok'], done['error']), (False, 'gui_err_role'))
        done = self.run_job(self.admin, 'userdb.sysweb_password_clear', call='MD9ZZZ')
        self.assertEqual((done['ok'], done['error']), (False, 'gui_err_call'))
        with self.assertRaises(QueryRefused):
            self.op.query('userdb.access', call='MD1ABC')

    def test_overview_rows_and_map(self):
        rows = self.op.query('userdb.overview', sort='call', reverse=True)
        self.assertEqual([r[0] for r in rows], sorted(self.db.db))
        self.assertEqual(next(r for r in rows if r[0] == 'MD1ABC')[1:], ['', 'BBS', '', '123', '', '', '', 'Ann'])
        with self.assertRaises(Exception):
            self.op.query('userdb.overview', sort='Name')
        self.db.get_entry('MD1ABC', add_new=False).LOC = 'JO31'
        got = self.op.query('userdb.map_points', limit=10)
        self.assertEqual((got['total'], [p[0] for p in got['points']]), (1, ['MD1ABC']))
        self.assertEqual(got['points'][0][3:], ['BBS', ['', '']])
        loc = self.op.query('userdb.location', call='MD1ABC')
        self.assertEqual((loc[2], loc[3]), ('JO31', 'BBS'))
        self.assertEqual(self.op.query('userdb.location', call='MD9ZZZ'), [0.0, 0.0, '', '', ['', '']])
        with self.assertRaises(Exception):
            self.op.query('userdb.map_points', limit=0)


if __name__ == '__main__':
    unittest.main()
