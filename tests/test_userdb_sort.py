""" UserDB.get_sort_entr (User-DB overview): no entry lost, last_conn as stored text sorts by date. """
import json
import unittest
from datetime import datetime

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from cfg.logger_config import logger
from tests.log_assert import assert_no_logs


def _entry(call, **kw):
    ent = {'call_str': call, 'Call': call, 'SSID': 0, 'Connects': 1}     # last_conn needs a connect (U2 repair)
    ent.update(kw)
    return ent


class UserDBSortTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        data = {
            'MD1AAA': _entry('MD1AAA', Distance=-1, last_conn='02.01.26 10:00:00', QTH='B'),
            'MD1BBB': _entry('MD1BBB', Distance=-1, last_conn='31.12.25 23:59:59', QTH='B'),
            'MD1CCC': _entry('MD1CCC', Distance=120.5, last_conn=None, QTH='A'),
            'MD1DDD': _entry('MD1DDD', Distance=-1, last_conn='15.06.26 08:00:00', QTH='B'),
            'MD1EEE': _entry('MD1EEE', Distance=7, last_conn='kaputt', QTH='C'),
        }
        with open('data/UserDB.json', 'w') as file:
            json.dump(data, file)
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.all = set(self.db.db)

    def test_equal_distance_keeps_every_entry(self):
        for rev in (False, True):
            out = self.db.get_sort_entr('dist', rev)
            self.assertEqual(self.all, set(out))
        asc = list(self.db.get_sort_entr('dist', True))
        self.assertEqual(['MD1AAA', 'MD1BBB', 'MD1DDD', 'ALL', 'MD1EEE', 'MD1CCC'], asc)

    def test_last_conn_text_sorts_by_date(self):
        asc = list(self.db.get_sort_entr('last_conn', True))
        self.assertEqual(['MD1BBB', 'MD1AAA', 'MD1DDD'], [k for k in asc if k in ('MD1AAA', 'MD1BBB', 'MD1DDD')])
        self.assertEqual({'ALL', 'MD1CCC', 'MD1EEE'}, set(asc[:3]))     # never connected / unreadable first
        self.assertEqual(asc, list(reversed(list(self.db.get_sort_entr('last_conn', False)))))

    def test_datetime_last_conn(self):
        self.db.db['MD1CCC'].last_conn = datetime(2026, 7, 1, 12, 0, 0)
        self.assertEqual('MD1CCC', list(self.db.get_sort_entr('last_conn', True))[-1])

    def test_every_flag_keeps_all_and_logs_nothing(self):
        for flag in ('call', 'sysop', 'typ', 'loc', 'qth', 'dist', 'land', 'last_conn'):
            with assert_no_logs(self, logger, level='WARNING'):
                out = self.db.get_sort_entr(flag, False)
            self.assertEqual(self.all, set(out), flag)

    def test_text_ties_ordered_by_call(self):
        asc = [k for k in self.db.get_sort_entr('qth', True) if k.startswith('MD1')]
        self.assertEqual(['MD1CCC', 'MD1AAA', 'MD1BBB', 'MD1DDD', 'MD1EEE'], asc)

    def test_bad_distance_does_not_break(self):
        self.db.db['MD1CCC'].Distance = 'x'
        self.assertEqual(self.all, set(self.db.get_sort_entr('dist', True)))


class UserDBDeleteDuringSaveTest(TmpDataDirMixin, unittest.TestCase):
    def test_delete_from_gui_during_save(self):
        """ del_entry() takes the lock like get_entry(): a delete during the snapshot waits for it """
        import threading
        from UserDB.UserDBmain import UserDB, Client
        db = UserDB()
        started = []

        class _Trigger(Client):
            @property
            def Name(self):
                if not started:
                    worker = threading.Thread(target=db.del_entry, args=('MD3ABC',))
                    started.append(worker)
                    worker.start()
                    worker.join(0.3)        # with the lock it waits until the snapshot is done
                return 'x'

        for n in range(5):
            db.db[f'MD{n}ABC'] = Client()
        db.db['MD1TRG'] = _Trigger()
        with self.assertLogs(logger, level='INFO') as logs:
            db.save_data()
        started[0].join(2)
        self.assertFalse([r for r in logs.records if r.levelname == 'ERROR'], logs.output)
        with open('data/UserDB.json', encoding='utf-8') as file:
            saved = json.load(file)
        self.assertIn('MD1TRG', saved)
        self.assertIn('MD3ABC', saved)          # snapshot taken before the delete
        self.assertNotIn('MD3ABC', db.db)


class CleanUserFieldTest(unittest.TestCase):
    """ clean_user_field(): text a station sets for its own fields (CLI NAME/QTH/..., #NAM#) """

    def test_control_characters_and_length(self):
        from UserDB.UserDBmain import clean_user_field, SELF_SET_MAX
        self.assertEqual('M [2Jax', clean_user_field('Name', 'M\x1b[2Jax'))
        self.assertEqual('A B', clean_user_field('QTH', 'A\x07\x00B'))
        self.assertEqual(SELF_SET_MAX['Name'], len(clean_user_field('Name', 'x' * 500)))
        self.assertEqual(40, len(clean_user_field('Unknown', 'y' * 500)))
        self.assertEqual('Ärger-Öse', clean_user_field('QTH', 'Ärger-Öse'))
        self.assertEqual('', clean_user_field('Name', None))
        self.assertEqual('', clean_user_field('Name', b'bytes'))
        self.assertEqual({'Name', 'QTH', 'LOC', 'ZIP', 'Land', 'PRmail', 'HTTP', 'Email'}, set(SELF_SET_MAX))


class LocatorTenCharsTest(TmpDataDirMixin, unittest.TestCase):
    """ S11 (userdb_sync spec 2.3): Maidenhead locators with 4/6/8/10 characters are taken """

    def test_sync_check_value_takes_ten(self):
        from UserDB import userdb_meta
        self.assertEqual('JO40AB12CD', userdb_meta.check_value('loc', 'jo40ab12cd'))
        self.assertEqual('JO40AB12', userdb_meta.check_value('loc', 'JO40AB12'))
        self.assertIsNone(userdb_meta.check_value('loc', 'JO40AB12CD34'))     # too long: refused, never cut
        self.assertIsNone(userdb_meta.check_value('loc', 'JO40AB12C'))

    def test_public_info_and_self_set_keep_ten(self):
        from UserDB.UserDBmain import UserDB, clean_user_field
        with open('data/UserDB.json', 'w') as file:
            json.dump({'MD1ABC': _entry('MD1ABC', LOC='JO40AB12CD')}, file)
        self.assertEqual('JO40AB12CD', UserDB().public_info('MD1ABC')['loc'])
        self.assertEqual('JO40AB12CD', clean_user_field('LOC', 'JO40AB12CD'))


class BrokenEntriesOnLoadTest(TmpDataDirMixin, unittest.TestCase):
    """ KOORDINATION>USERDB-22 a/b: broken entries are dropped (no NOCALL), old pickle message says rename """

    def test_broken_entries_dropped_with_one_warning(self):
        from UserDB.UserDBmain import UserDB
        data = {'MD1AAA': None, 'MD1BBB': 'x', 'MD1CCC': [1, 2], 'MD1DDD': 5, 'MD1EEE': True,
                'MD1OK': _entry('MD1OK', Name='Ok')}
        with open('data/UserDB.json', 'w') as file:
            json.dump(data, file)
        with self.assertLogs(logger, level='WARNING') as logs:
            db = UserDB()
        warn = [r.getMessage() for r in logs.records if 'broken entr' in r.getMessage()]
        self.assertEqual(1, len(warn), logs.output)
        for key in ('MD1AAA', 'MD1BBB', 'MD1CCC', 'MD1DDD', 'MD1EEE'):
            self.assertIn(key, warn[0])
            self.assertNotIn(key, db.db)
        self.assertEqual(['ALL', 'MD1OK'], sorted(db.db))
        self.assertNotIn('NOCALL', [e.call_str for e in db.db.values()])

    def test_good_file_logs_no_warning(self):
        from UserDB.UserDBmain import UserDB
        with open('data/UserDB.json', 'w') as file:
            json.dump({'MD1OK': _entry('MD1OK')}, file)
        import os
        os.chmod('data/UserDB.json', 0o600)     # else the file mode warning (B-0481) comes first
        with assert_no_logs(self, logger, level='WARNING'):
            UserDB()

    def test_old_pickle_of_unknown_module_says_rename(self):
        from UserDB.UserDBmain import UserDB
        with open('data/UserDB.popt', 'wb') as file:
            file.write(b'cmd_no_such_module_popt\nClient\n.')      # pickle GLOBAL of a module that is gone
        with self.assertLogs(logger, level='ERROR') as logs, self.assertRaises(ImportError):
            UserDB()
        self.assertTrue(any('umbenennen' in r.getMessage() and 'nicht löschen' in r.getMessage()
                            for r in logs.records), logs.output)


if __name__ == '__main__':
    unittest.main()
