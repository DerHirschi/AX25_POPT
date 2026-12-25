"""Fern-S2 order 7: the window side of the User-DB facade (gui/UserDB/userdb_access.py, overview_model.facade_rows) -
the plain entry copy (what changed, passwords never in it), reads and writes through a UiClient on a fake core
with a real User-DB in a temp dir, callbacks with the job_done, nothing answered without a core. Tk-free; calls
invented (MD<n>xxx), addresses RFC 5737."""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir


def _data(**kw):
    data = {'call_str': 'MD1ABC', 'Name': 'Ann', 'AXIP': ['192.0.2.7', 10093], 'sys_pw_set': True,
            'bbs_pw_set': False, 'bbs_pw_type': 'OFF', 'LOC': ''}
    data.update(kw)
    return data


class EntryViewTest(unittest.TestCase):
    def test_plain_copy_passwords_only_as_kept(self):
        from gui.UserDB.userdb_access import EntryView, PW_KEPT
        view = EntryView(_data())
        self.assertEqual((view.sys_pw, view.bbs_pw, view.AXIP), (PW_KEPT, '', ('192.0.2.7', 10093)))
        self.assertFalse(hasattr(view, 'sys_pw_set'))
        self.assertEqual(view.changed(), {})                    # a stored password is never sent back

    def test_changed_and_sent(self):
        from gui.UserDB.userdb_access import EntryView, PW_KEPT
        view = EntryView(_data())
        view.Name, view.AXIP, view.sys_pw = 'Bob', ('192.0.2.9', 10094), 'Neu-Passwort-1'
        fields = view.changed()
        self.assertEqual(fields, {'Name': 'Bob', 'AXIP': ['192.0.2.9', 10094], 'sys_pw': 'Neu-Passwort-1'})
        view.sent(fields)
        self.assertEqual((view.sys_pw, view.changed()), (PW_KEPT, {}))   # the new password left the copy
        view.sys_pw = ''                                                  # cleared: sent as ''
        self.assertEqual(view.changed(), {'sys_pw': ''})
        view.sent({'sys_pw': ''})
        self.assertEqual((view.sys_pw, view.changed()), ('', {}))

    def test_only_writable_fields(self):
        from gui.UserDB.userdb_access import EntryView
        view = EntryView(_data(Distance=12.5))
        view.Distance, view.auth_password = 99.0, 'x'           # computed / never written by the window
        self.assertEqual(view.changed(), {})


class FacadeRowsTest(unittest.TestCase):
    def test_filter_on_call_name_qth_locator(self):
        from gui.UserDB.overview_model import facade_rows
        rows = [['MD1ABC', 'BBS', 'MD3OPS', 'JO31AB', 'DL', 'Bonn', '12.0', '', 'Ann'],
                ['MD2XYZ', 'NODE', '', 'JN58CD', 'OE', 'Wien', '-', '', 'Otto']]
        self.assertEqual(len(facade_rows(rows, '')), 2)
        self.assertEqual(len(facade_rows(rows, '')[0]), 8)                   # the name is not shown
        for text, call in (('md2', 'MD2XYZ'), ('ann', 'MD1ABC'), ('wien', 'MD2XYZ'), ('jo31', 'MD1ABC')):
            with self.subTest(text):
                self.assertEqual([r[0] for r in facade_rows(rows, text)], [call])
        self.assertEqual(facade_rows(rows, 'MD3OPS'), [])                    # sysop column is not searched


class UserDbAccessTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        from gui.UserDB.userdb_access import UserDbAccess
        from userdb_facade_bench import attach_facade
        self.db = UserDB()
        ent = self.db.get_entry('MD1ABC', add_new=True)
        ent.Name, ent.TYP, ent.sys_pw, ent.Sysop_Call = 'Ann', 'BBS', 'Geheim-Wort-7', 'MD3OPS'
        self.db.get_entry('MD3OPS', add_new=True).TYP = 'SYSOP'
        self.owner = SimpleNamespace()
        core = attach_facade(self.owner, self.db)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        self.udb = UserDbAccess(self.owner)

    def test_reads(self):
        self.assertTrue({'MD1ABC', 'MD3OPS'} <= set(self.udb.keys()))
        self.assertEqual(self.udb.get_keys_by_typ('SYSOP'), ['MD3OPS'])
        view = self.udb.get_entry('MD1ABC')
        self.assertEqual((view.Name, view.TYP), ('Ann', 'BBS'))
        self.assertNotIn('Geheim-Wort-7', repr(vars(view)))
        self.assertIsNone(self.udb.get_entry('MD9ZZZ'))
        self.assertNotIn('MD9ZZZ', self.db.db)                                # reading never makes an entry
        self.assertFalse(self.udb.save_blocked())
        self.assertIn('inherited', self.udb.access('MD1ABC'))

    def test_flush_sends_only_changes_and_answers(self):
        view = self.udb.get_entry('MD1ABC')
        answers = []
        self.assertEqual(self.udb.flush(view, lambda ok, err: answers.append((ok, err))), 0)    # nothing changed
        view.Name = 'Bob'
        self.assertTrue(self.udb.flush(view, lambda ok, err: answers.append((ok, err))))
        self.assertEqual(answers, [(True, ''), (True, '')])
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).Name, 'Bob')
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).sys_pw, 'Geheim-Wort-7')   # kept

    def test_command_error_reaches_the_callback(self):
        answers = []
        self.udb.call('prp_password_set', lambda ok, err: answers.append((ok, err)), call='MD1ABC', password='kurz')
        self.assertEqual(len(answers), 1)
        self.assertFalse(answers[0][0])
        self.assertTrue(answers[0][1])
        self.udb.call('entry_delete', lambda ok, err: answers.append((ok, err)), calls=['MD1ABC'])
        self.assertEqual(answers[-1], (True, ''))
        self.assertNotIn('MD1ABC', self.db.db)

    def test_without_core_nothing_answered(self):
        from gui.UserDB.userdb_access import UserDbAccess
        udb = UserDbAccess(SimpleNamespace())
        self.assertEqual((udb.keys(), udb.get_entry('MD1ABC'), udb.access('MD1ABC'), udb.save_blocked()),
                         ([], None, {}, False))
        self.assertEqual(udb.map_points(10), ([], 0))
        self.assertEqual(udb.location('MD1ABC')[:3], [0.0, 0.0, ''])


if __name__ == '__main__':
    unittest.main()
