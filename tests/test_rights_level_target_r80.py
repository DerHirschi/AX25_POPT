""" R80 (KOORDINATION>RECHTE-57, CORE>RECHTE-7, SECURITY>CORE-173): rights.level_rename checks its target level,
and the two pure predicates of the core's step-up (net_admin.STEP_UP_IF): level_grants_more (rename) and
level_clear_grants_more (clear). Both fail closed. Calls are invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import UserDB.rights_manager as rm
from test_rights_ui_port import TestRightsUiPort

LEVELS = {
    'minimal': {'no_login': ['QUIT'], 'with_login': []},
    'small': {'no_login': ['QUIT', 'HELP'], 'with_login': []},
    'small2': {'no_login': ['HELP', 'QUIT'], 'with_login': []},
    'big': {'no_login': ['QUIT', 'HELP', 'MH'], 'with_login': ['C']},
    'logged': {'no_login': ['QUIT', 'HELP'], 'with_login': ['MH']},
    'admin': {'no_login': ['QUIT', 'HELP'], 'with_login': []},          # PRP_ADMIN_LEVEL: the PRP admin
    'telnet_guest': {'no_login': ['QUIT', 'HELP'], 'with_login': []},
}
GLB = {'default_level': 'small2'}


def entry(rights, call=''):
    return SimpleNamespace(rights=rights, call_str=call, blocked=False)


class Db:
    def __init__(self, **entries):
        self.db = {call.replace('_', '-'): e for call, e in entries.items()}
        for call, e in self.db.items():
            e.call_str = call


class TestRenameTarget(unittest.TestCase):

    def check(self, old, new, levels=LEVELS):
        return rm.level_rename_target_error(old, new, levels)

    def test_allowed(self):
        self.assertEqual(self.check('small', 'big'), '')            # a level of the table
        self.assertEqual(self.check('small', 'pals'), '')           # the level itself gets a new name
        self.assertEqual(self.check('gone', 'big'), '')             # stale entries onto a real level

    def test_refused(self):
        self.assertNotEqual(self.check('small', 'small'), '')
        self.assertNotEqual(self.check('gone', 'pals'), '')         # neither is a level
        self.assertNotEqual(self.check('small', 'telnet_guest'), '')  # the fixed telnet guest level
        self.assertNotEqual(self.check('telnet_guest', 'pals'), '')
        self.assertNotEqual(self.check('small', 'odd', dict(LEVELS, odd=['QUIT'])), '')     # no table
        self.assertNotEqual(self.check('small', 'big', []), '')          # no rights table

    def test_reads_the_current_table(self):
        with mock.patch.object(rm, '_cfg', return_value=SimpleNamespace(right_level_tab=LEVELS)):
            self.assertEqual(rm.level_rename_target_error('small', 'big'), '')
            self.assertNotEqual(rm.level_rename_target_error('gone', 'other'), '')


class TestRenameCommand(TestRightsUiPort):
    """ the facade command refuses a bad target and changes nothing - the check is in the command, the same for
    the local window and a net admin (N172) """

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(rm, '_cfg', return_value=SimpleNamespace(
            right_level_tab={'basic': {'no_login': ['all'], 'with_login': []},
                             'op': {'no_login': [], 'with_login': ['all']},
                             'telnet_guest': {'no_login': ['QUIT'], 'with_login': []}}))
        patch.start()
        self.addCleanup(patch.stop)

    def test_bad_target_refused_nothing_changed(self):
        for old, new in (('nobody', 'other'), ('basic', 'telnet_guest'), ('basic', 'basic')):
            with self.subTest(old=old, new=new):
                self.rec.got.clear()
                self.assertFalse(self.run_job('rights.level_rename', old=old, new=new)['ok'])
                self.assertEqual(self.udb.get_calls_by_right_level('basic'), ['MD1AAA', 'MD4DDD'])
                self.assertEqual(self.udb.saved, 0)

    def test_good_targets(self):
        self.assertTrue(self.run_job('rights.level_rename', old='basic', new='op')['ok'])
        self.assertEqual(self.udb.get_calls_by_right_level('op'), ['MD1AAA', 'MD2BBB', 'MD4DDD'])


class TestLevelGrantsMore(unittest.TestCase):

    def more(self, old, new, levels=LEVELS):
        return rm.level_grants_more(old, new, levels)

    def test_more(self):
        self.assertTrue(self.more('small', 'big'))
        self.assertTrue(self.more('small', 'logged'))       # a right after the login
        self.assertTrue(self.more('small', 'admin'))        # the PRP admin comes with the level name

    def test_not_more(self):
        self.assertFalse(self.more('small', 'small2'))      # the same rights
        self.assertFalse(self.more('big', 'small'))
        self.assertFalse(self.more('admin', 'small'))

    def test_fail_closed(self):
        self.assertTrue(self.more('small', 'pals'))         # unknown new (the window's rename)
        self.assertTrue(self.more('gone', 'small'))         # unknown old
        self.assertTrue(self.more('small', 'big', []))
        self.assertTrue(self.more(None, 'small'))
        with mock.patch.object(rm, 'rights_opened', side_effect=RuntimeError('x')):
            self.assertTrue(self.more('big', 'small'))

    def test_no_side_effect(self):
        import copy
        levels = copy.deepcopy(LEVELS)
        self.more('small', 'big', levels)
        self.assertEqual(levels, LEVELS)


class TestLevelClearGrantsMore(unittest.TestCase):

    def more(self, level, db, glb=GLB, levels=LEVELS):
        return rm.level_clear_grants_more(level, db, levels, glb)

    def test_no_entry_nothing_changes(self):
        self.assertFalse(self.more('big', Db(MD1AAA=entry('small'))))

    def test_default_level(self):
        db = Db(MD1AAA=entry('big'))
        self.assertFalse(self.more('big', db))                              # default small2 gives less
        self.assertTrue(self.more('small', Db(MD1AAA=entry('small')), {'default_level': 'big'}))
        self.assertFalse(self.more('small', Db(MD1AAA=entry('small'))))     # small2: the same rights
        self.assertTrue(self.more('small', Db(MD1AAA=entry('small')), {}))  # missing: 'basic', not in the table

    def test_ssid_takes_the_base_call(self):
        db = Db(MD1AAA=entry('big'), MD1AAA_7=entry('small'))
        self.assertTrue(self.more('small', db))                             # MD1AAA-7 would get 'big'
        db = Db(MD1AAA=entry('small'), MD1AAA_7=entry('small'))
        self.assertFalse(self.more('small', db))                            # both cleared: default small2
        db = Db(MD1AAA=entry('small'), MD1AAA_7=entry('small'))
        self.assertTrue(self.more('small', db, {'default_level': 'big'}))
        db = Db(MD1AAA=entry({'no_login': ['MH'], 'with_login': []}), MD1AAA_7=entry('small'))
        self.assertTrue(self.more('small', db))                             # custom rights of the base

    def test_fail_closed(self):
        self.assertTrue(self.more('gone', Db(MD1AAA=entry('gone'))))         # the level is no longer there
        self.assertTrue(self.more('small', Db(MD1AAA=entry('small')), {'default_level': 'small'}))
        self.assertTrue(self.more('small', SimpleNamespace(db=None)))
        self.assertTrue(self.more(None, Db()))
        self.assertTrue(self.more('small', Db(MD1AAA=entry('small')), levels=[]))
        with mock.patch.object(rm, '_opened', side_effect=RuntimeError('x')):
            self.assertTrue(self.more('big', Db(MD1AAA=entry('big'))))

    def test_reads_db_and_config(self):
        cfg = SimpleNamespace(right_level_tab=LEVELS, global_rights={'default_level': 'big'})
        with mock.patch.object(rm, '_cfg', return_value=cfg), \
                mock.patch.object(rm, '_default_db', return_value=Db(MD1AAA=entry('small'))):
            self.assertTrue(rm.level_clear_grants_more('small'))
            self.assertFalse(rm.level_clear_grants_more('big'))


class TestNewLevelStationsHave(unittest.TestCase):
    """ rename to a new name first, then the table: the new level is an opening if its stations get more than a
    missing level gives them today ('minimal') """

    def test_new_level_with_stations(self):
        db = Db(MD1AAA=entry('pals'))
        value = dict(LEVELS, pals=LEVELS['big'])
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'right_level_tab', 'value': value}, db,
                                           global_rights=GLB, levels=LEVELS), 'level_more')
        value = dict(LEVELS, pals=LEVELS['minimal'])
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'right_level_tab', 'value': value}, db,
                                           global_rights=GLB, levels=LEVELS), '')

    def test_new_level_without_stations(self):
        db = Db(MD1AAA=entry('small'))
        value = dict(LEVELS, pals=LEVELS['big'])
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'right_level_tab', 'value': value}, db,
                                           global_rights=GLB, levels=LEVELS), '')


del TestRightsUiPort        # run once, in its own module

if __name__ == '__main__':
    unittest.main()
