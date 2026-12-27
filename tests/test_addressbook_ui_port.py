""" R62b (KOORDINATION>USERDB-80): the address book of the message center through the facade addressbook.*.
Queries operator, commands admin, all local only (never NET_QUERIES / NET_COMMANDS, a network session is refused);
rows carry ROW_KEYS only; too long values, control characters and invalid calls are refused with nothing changed;
each write leaves one audit line with the base call and what changed - never the note, name or route text.
The pure module UserDB.addressbook_fields keeps the old names of UserDB.addressbook (same objects). Calls invented. """
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports, as the Testwache tests)
import UserDB.addressbook_ui_port  # noqa: F401  registers the addressbook.* area
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, QueryRefused
from core.ui_port.client import NetSession
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

NOTE = 'Geheime-Notiz-4711'
QUERY_NAMES = {'addressbook.list': 'operator', 'addressbook.suggest': 'operator', 'addressbook.address_of': 'operator'}
COMMAND_NAMES = {'addressbook.save': 'admin', 'addressbook.remove': 'admin', 'addressbook.add_sender': 'admin'}


def _udb():
    from UserDB.UserDBmain import UserDB
    from UserDB import addressbook as ab
    db = UserDB()
    ab.save(db, 'MD1ABC', name='Ann', route='MD2BBS.#XX.DEU.EU', note='Club', fav=True)
    ab.save(db, 'MD3CCC', name='Cleo')
    db.get_entry('MD3XYZ', add_new=True)
    db.set_PRmail_address('MD3XYZ@MD9BBS.#XX.DEU.EU')
    return db


class TestPureModule(unittest.TestCase):
    def test_old_names_same_objects(self):
        from UserDB import addressbook as ab, addressbook_fields as f
        for name in ('ROW_KEYS', 'SUGGEST_MAX', 'SYSOP_SRC', 'split_address'):
            with self.subTest(name):
                self.assertIs(getattr(ab, name), getattr(f, name))
        self.assertIs(ab._base, f.base_call)
        self.assertEqual(f.base_call('md1abc-7'), 'MD1ABC')
        self.assertEqual(f.split_address('md1abc @ md2bbs'), ('MD1ABC', 'MD2BBS'))

    def test_pure_by_the_proof(self):
        from tests.test_import_allowed_pure import violations
        from tests import test_ui_port_arch_s2 as s2
        self.assertEqual(violations('UserDB.addressbook_fields'), [])
        self.assertIn('UserDB.addressbook_fields', s2.IMPORT_PURE)
        self.assertNotIn('UserDB.addressbook', s2.IMPORT_ALLOWED)       # the GUI must not import the writer


class TestContract(TmpDataDirMixin, AreaContract, unittest.TestCase):
    MODULE = 'UserDB.addressbook_ui_port'
    AREA = 'addressbook'
    SAMPLE_ARGS = {'call': 'MD1ABC', 'query': 'MD', 'prefix': 'MD', 'limit': 10, 'from_address': 'MD5NEW@MD2BBS'}

    def make_core(self):
        core = fake_core()
        db = _udb()
        for call in ('MD1ABC', 'MD3XYZ'):           # flat BBS address: the leak scan reads '.#XX' as a host part
            db.get_entry(call, add_new=False).PRmail = f'{call}@MD2BBS'
        core.get_userDB = lambda: db
        return core


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, kind, fields):
        self.got.append((kind, fields))


class FacadeTest(TmpDataDirMixin, unittest.TestCase):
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
        self.sec = mock.Mock()
        patcher = mock.patch('core.security.get_security', return_value=self.sec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_job(self, name, /, **args):
        job = self.admin.call(name, **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail(f'{name}: no job_done')

    def rows(self):
        from UserDB import addressbook as ab
        return ab.rows(self.db)


class TestRegistration(unittest.TestCase):
    def test_roles_local_only_not_on_the_net(self):
        from tests.test_ui_port_s2_security import NET_COMMANDS, NET_QUERIES
        self.assertEqual({n: QUERIES[n].role for n in QUERY_NAMES}, QUERY_NAMES)
        self.assertEqual({n: COMMANDS[n].role for n in COMMAND_NAMES}, COMMAND_NAMES)
        for name in QUERY_NAMES:
            self.assertTrue(QUERIES[name].local_only, name)
            self.assertFalse(QUERIES[name].slow, name)
        for name in COMMAND_NAMES:
            self.assertTrue(COMMANDS[name].local_only, name)
        self.assertFalse(set(QUERY_NAMES) & NET_QUERIES)
        self.assertFalse(set(COMMAND_NAMES) & NET_COMMANDS)

    def test_area_registered(self):
        from core.ui_port import areas
        self.assertIn('UserDB.addressbook_ui_port', areas.AREA_MODULES)


class TestNetworkRefused(FacadeTest):
    def test_net_session_refused_for_all_six(self):
        net = NetSession(self.core, 'operator')
        for name in QUERY_NAMES:
            with self.subTest(name), self.assertRaises((QueryRefused, CommandRefused)):
                net.query(name, call='MD1ABC') if name.endswith('address_of') else net.query(name)
        for name, args in (('addressbook.save', {'call': 'MD5NEW'}), ('addressbook.remove', {'call': 'MD1ABC'}),
                           ('addressbook.add_sender', {'from_address': 'MD5NEW@MD2BBS'})):
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name, **args)
        self.assertEqual([r['call'] for r in self.rows()], ['MD1ABC', 'MD3CCC'])
        # R73 (SECURITY KANN 2): a refused network command leaves its 'net_command_refused' line - nothing else,
        # and no address book data in it (only the command's name and the reason)
        calls = self.sec.audit.call_args_list
        self.assertEqual([c.args[:2] for c in calls], [('gui', 'net_command_refused')] * 3)
        for c in calls:
            self.assertNotIn('MD5NEW', repr(c))


class TestQueries(FacadeTest):
    def test_list_rows_only_row_keys(self):
        from UserDB.addressbook_fields import ROW_KEYS
        got = self.op.query('addressbook.list')
        self.assertEqual([r['call'] for r in got], ['MD1ABC', 'MD3CCC'])
        self.assertTrue(all(tuple(r) == ROW_KEYS for r in got))
        self.assertEqual(got[0], dict(call='MD1ABC', name='Ann', route='MD2BBS.#XX.DEU.EU',
                                      prmail='MD1ABC@MD2BBS.#XX.DEU.EU', note='', fav=True, in_book=True))
        self.assertEqual([r['call'] for r in self.op.query('addressbook.list', fav_only=True)], ['MD1ABC'])
        self.assertEqual([r['call'] for r in self.op.query('addressbook.list', query='leo')], ['MD3CCC'])
        self.assertEqual(len(self.op.query('addressbook.list', limit=1)), 1)
        self.assertEqual(len(self.op.query('addressbook.list', limit=10 ** 6)), 2)     # capped at LIST_MAX
        self.assertEqual(self.op.query('addressbook.list', limit=-5), [])

    def test_note_only_for_admin(self):
        """ SECURITY>USERDB-25 KANN 2: the sysop's note goes to an admin, an operator gets '' (list and suggest) """
        for name, args in (('addressbook.list', {}), ('addressbook.suggest', {'prefix': 'MD1'})):
            with self.subTest(name):
                self.assertEqual([r['note'] for r in self.admin.query(name, **args) if r['call'] == 'MD1ABC'],
                                 ['Club'])
                self.assertEqual([r['note'] for r in self.op.query(name, **args) if r['call'] == 'MD1ABC'], [''])
                self.assertNotIn('Club', repr(self.op.query(name, **args)))
                viewer = LocalClient(self.core, role='viewer')
                with self.assertRaises(QueryRefused):
                    viewer.query(name, **args)

    def test_list_bad_query_empty(self):
        for q in ('x' * 13, 'MD\x01', 'MD\x7f'):
            with self.subTest(q):
                self.assertEqual(self.op.query('addressbook.list', query=q), [])

    def test_suggest_and_address_of(self):
        self.assertEqual([r['call'] for r in self.op.query('addressbook.suggest', prefix='MD3')], ['MD3CCC', 'MD3XYZ'])
        self.assertEqual(self.op.query('addressbook.suggest', prefix='MD\x01'), [])
        self.assertEqual(self.op.query('addressbook.suggest', prefix='MDÄ'), [])
        self.assertEqual(self.op.query('addressbook.address_of', call='md1abc-7'), 'MD1ABC @ MD2BBS.#XX.DEU.EU')
        self.assertEqual(self.op.query('addressbook.address_of', call='MD3CCC'), 'MD3CCC')
        for bad in ('', 'MD1ÄB', 'x' * 13, 'MD1\x00'):
            with self.subTest(bad):
                self.assertEqual(self.op.query('addressbook.address_of', call=bad), '')

    def test_reading_makes_no_entry(self):
        self.op.query('addressbook.address_of', call='MD9ZZZ')
        self.op.query('addressbook.suggest', prefix='MD9ZZZ')
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))


class TestCommands(FacadeTest):
    def test_operator_may_not_write(self):
        for name, args in (('addressbook.save', {'call': 'MD5NEW'}), ('addressbook.remove', {'call': 'MD1ABC'}),
                           ('addressbook.add_sender', {'from_address': 'MD5NEW@MD2BBS'})):
            with self.subTest(name), self.assertRaises(CommandRefused):
                self.op.call(name, **args)
        self.sec.audit.assert_not_called()

    def test_save_new_edit_and_audit_without_text(self):
        done = self.run_job('addressbook.save', call='md5new-3', name='Neu', route='md2bbs', note=NOTE, fav=True)
        self.assertTrue(done['ok'], done)
        row = [r for r in self.rows() if r['call'] == 'MD5NEW'][0]
        self.assertEqual((row['name'], row['route'], row['note'], row['fav']), ('Neu', 'MD2BBS', NOTE, True))
        self.sec.audit.assert_called_once_with('userdb', 'ab_save', call='MD5NEW', by='ui', changed='name,route,note,fav',
                                               route_old='-', route_new='MD2BBS')
        self.assertNotIn(NOTE, repr(self.sec.audit.call_args_list))
        self.assertNotIn('Neu', repr(self.sec.audit.call_args_list))
        self.sec.reset_mock()
        self.assertTrue(self.run_job('addressbook.save', call='MD5NEW', fav=False)['ok'])
        self.sec.audit.assert_called_once_with('userdb', 'ab_save', call='MD5NEW', by='ui', changed='fav')
        self.sec.reset_mock()
        self.assertTrue(self.run_job('addressbook.save', call='MD5NEW', route='MD2BBS', note='x')['ok'])     # same route
        self.sec.audit.assert_called_once_with('userdb', 'ab_save', call='MD5NEW', by='ui', changed='route,note')

    def test_save_route_change_audited_old_and_new(self):
        """ SECURITY>USERDB-25 KANN 1: a changed home BBS (it steers the forward) with old and new; never the note """
        done = self.run_job('addressbook.save', call='MD1ABC', route='MD7NEU.#YY.DEU.EU', note=NOTE, name='Neu-Name')
        self.assertTrue(done['ok'], done)
        self.sec.audit.assert_called_once_with('userdb', 'ab_save', call='MD1ABC', by='ui', changed='name,route,note',
                                               route_old='MD2BBS.#XX.DEU.EU', route_new='MD7NEU.#YY.DEU.EU')
        self.assertNotIn(NOTE, repr(self.sec.audit.call_args_list))
        self.assertNotIn('Neu-Name', repr(self.sec.audit.call_args_list))
        self.sec.reset_mock()
        self.assertTrue(self.run_job('addressbook.save', call='MD1ABC', route='')['ok'])                    # cleared
        self.sec.audit.assert_called_once_with('userdb', 'ab_save', call='MD1ABC', by='ui', changed='route',
                                               route_old='MD7NEU.#YY.DEU.EU', route_new='-')

    def test_save_refused_nothing_changes(self):
        before = self.rows()
        cases = ((dict(call=''), 'ab_err_call'), (dict(call='MD1ÄB'), 'ab_err_call'), (dict(call='x' * 300), 'ab_err_call'),
                 (dict(call='TOOLONG7'), 'ab_err_call'),
                 (dict(call='MD1ABC', name='x' * 201), 'ab_err_long'), (dict(call='MD1ABC', note='a\x00b'), 'ab_err_long'),
                 (dict(call='MD1ABC', route='MD2BBS\n'), 'ab_err_long'), (dict(call='MD1ABC', route='MD2BÄS'), 'ab_err_long'),
                 (dict(call='MD1ABC', note='n' * 201), 'ab_err_long'))
        for args, key in cases:
            with self.subTest(args=repr(args)[:60]):
                done = self.run_job('addressbook.save', **args)
                self.assertEqual((done['ok'], done['error']), (False, key))
        self.assertEqual(self.rows(), before)
        self.sec.audit.assert_not_called()

    def test_wrong_types_refused(self):
        for args in (dict(call=7), dict(call='MD1ABC', fav='yes'), dict(call='MD1ABC', other=1)):
            with self.subTest(args=args), self.assertRaises(CommandRefused):
                self.admin.call('addressbook.save', **args)

    def test_remove(self):
        self.assertTrue(self.run_job('addressbook.remove', call='md1abc-7')['ok'])
        self.assertEqual([r['call'] for r in self.rows()], ['MD3CCC'])
        self.assertIsNotNone(self.db.get_entry('MD1ABC', add_new=False))              # the entry stays
        self.sec.audit.assert_called_once_with('userdb', 'ab_remove', call='MD1ABC', by='ui')
        for bad in ('MD9ZZZ', '', 'MD1\x01'):
            with self.subTest(bad):
                self.assertEqual(self.run_job('addressbook.remove', call=bad)['error'], 'ab_err_call')
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))

    def test_add_sender(self):
        from UserDB import addressbook as ab
        self.assertTrue(self.run_job('addressbook.add_sender', from_address='md5new@md2bbs.#xx.deu.eu')['ok'])
        self.assertEqual(ab.route_of(self.db, 'MD5NEW'), 'MD2BBS.#XX.DEU.EU')
        self.sec.audit.assert_called_once_with('userdb', 'ab_add_sender', call='MD5NEW', by='ui', route_set=True,
                                               route_old='-', route_new='MD2BBS.#XX.DEU.EU')
        self.sec.reset_mock()
        self.assertTrue(self.run_job('addressbook.add_sender', from_address='MD1ABC@MD7OTH')['ok'])
        self.assertEqual(ab.route_of(self.db, 'MD1ABC'), 'MD2BBS.#XX.DEU.EU')         # a known route stays
        self.sec.audit.assert_called_once_with('userdb', 'ab_add_sender', call='MD1ABC', by='ui', route_set=False)
        for bad, key in (('', 'ab_err_call'), ('@MD2BBS', 'ab_err_call'), ('MD5X@' + 'B' * 300, 'ab_err_long'),
                         ('MD5X@MD2\x01', 'ab_err_long'), ('MD5Ä@MD2BBS', 'ab_err_long')):
            with self.subTest(bad=bad[:20]):
                self.assertEqual(self.run_job('addressbook.add_sender', from_address=bad)['error'], key)

    def test_audit_failure_does_not_stop_the_change(self):
        self.sec.audit.side_effect = RuntimeError('store down')
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertTrue(self.run_job('addressbook.remove', call='MD3CCC')['ok'])
        self.assertEqual([r['call'] for r in self.rows()], ['MD1ABC'])
        self.assertTrue(any('audit of an address book change failed' in line for line in cm.output))


if __name__ == '__main__':
    unittest.main()
