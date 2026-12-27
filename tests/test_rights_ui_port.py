""" UserDB/rights_ui_port.py: rights levels on the S2 facade (Fern-S2, KOORDINATION>RECHTE-35) """
import time
import unittest
from types import SimpleNamespace

import UserDB.rights_ui_port  # noqa: F401  (registers rights.*; the core loads it at start)
from core.ui_port import COMMANDS, QUERIES, LocalClient
from core.ui_port.commands import CommandRefused, dispatch
from core.ui_port.areas import AREA_MODULES
from test_ui_port_s2_facade import Rec, cid, fake_core, tasker_round
from ui_port_area_check import AreaContract

NAMES = ('rights.level_calls', 'rights.report', 'rights.level_rename', 'rights.level_clear')
LEVELS = {'basic': {'no_login': ['all'], 'with_login': []}, 'op': {'no_login': [], 'with_login': ['all']}}


class FakeUdb:
    """ the User-DB methods the module calls; entries with a rights level """
    def __init__(self):
        self.db = {'MD1AAA': SimpleNamespace(rights='basic', blocked=False),
                   'MD2BBB': SimpleNamespace(rights='op', blocked=False),
                   'MD3CCC': SimpleNamespace(rights=None, blocked=False),
                   'MD4DDD': SimpleNamespace(rights='basic', blocked=True)}
        self.saved = 0

    def get_entry(self, call_str, add_new=True, with_ssid=False):     # rights.function_right (real check)
        return self.db.get(str(call_str).upper().split('-')[0])

    def get_calls_by_right_level(self, level):
        return sorted(c for c, e in self.db.items() if e.rights == level)

    def rename_right_level(self, old_level_name, new_level_name):
        changed = self.get_calls_by_right_level(old_level_name)
        for call in changed:
            self.db[call].rights = new_level_name
        return changed

    def clear_right_level(self, level_name):
        changed = self.get_calls_by_right_level(level_name)
        for call in changed:
            self.db[call].rights = None
        return changed

    def save_data(self):            # save_soon(): a stand-in without save_data_soon saves at once
        self.saved += 1


def make_core(udb=None):
    core = fake_core()
    core.get_userDB = lambda: udb
    return core


class TestRightsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'UserDB.rights_ui_port'
    AREA = 'rights'
    SAMPLE_ARGS = {'level': 'basic', 'levels': LEVELS, 'glb_rights': {'default_level': 'basic'},
                   'old': 'basic', 'new': 'user', 'call': 'MD1AAA', 'name': 'gpio_read'}

    def make_core(self):
        return make_core(FakeUdb())


class TestRightsUiPort(unittest.TestCase):
    def setUp(self):
        self.udb = FakeUdb()
        self.core = make_core(self.udb)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        tasker_round(self.core)
        self.client = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, name, **args):
        """ the rights.level_* commands are slow: they run in the job thread """
        self.client.call(name, **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done']
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    def test_registered_admin_local_only(self):
        self.assertIn('UserDB.rights_ui_port', AREA_MODULES)
        for name in NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertIsNotNone(entry, name)
            self.assertEqual(entry.role, 'admin', name)
            self.assertTrue(entry.local_only, name)

    def test_operator_and_net_refused(self):
        for origin, role in (('local', 'operator'), ('net', 'operator')):
            with self.subTest(origin=origin, role=role):
                with self.assertRaises(CommandRefused):
                    dispatch(self.core, origin, role, 'rights.level_clear', {'level': 'basic'},
                             client=cid(self.core, origin, role))
        self.assertEqual(self.udb.db['MD1AAA'].rights, 'basic')

    def test_level_calls(self):
        self.assertEqual(self.client.query('rights.level_calls', level='basic'), ['MD1AAA', 'MD4DDD'])
        self.assertEqual(self.client.query('rights.level_calls', level='nobody'), [])

    def test_report(self):
        report = self.client.query('rights.report', levels=LEVELS, glb_rights={'default_level': 'op'})
        self.assertEqual(report, {'no_login': [['MD1AAA', 'basic']], 'with_login': [['MD2BBB', 'op']],
                                  'default': ['op', 1]})

    def test_rename_saves(self):
        self.assertTrue(self.run_job('rights.level_rename', old='basic', new='user')['ok'])
        self.assertEqual(self.udb.get_calls_by_right_level('user'), ['MD1AAA', 'MD4DDD'])
        self.assertEqual(self.udb.saved, 1)

    def test_clear_saves(self):
        self.assertTrue(self.run_job('rights.level_clear', level='op')['ok'])
        self.assertIsNone(self.udb.db['MD2BBB'].rights)
        self.assertEqual(self.udb.saved, 1)

    def test_bad_level_name(self):
        for bad in ('', '   ', 'x' * 65, 'a\nb'):
            with self.subTest(bad=bad):
                self.rec.got.clear()
                self.assertFalse(self.run_job('rights.level_clear', level=bad)['ok'])
        self.assertEqual(self.udb.saved, 0)

    def test_no_userdb(self):
        self.core.get_userDB = lambda: None
        self.assertEqual(self.run_job('rights.level_clear', level='op')['error'], 'no User-DB')


if __name__ == '__main__':
    unittest.main()
