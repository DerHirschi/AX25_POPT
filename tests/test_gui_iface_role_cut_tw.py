"""
Counter check of the P176 role hunt (KOORDINATION>TESTWACHE-199): the hunt was blind when the remote connection
broke (22x Lost counted as refused/denied, viewer green). Now a lost connection is the verdict 'lost' and
RoleCase.test_connection_held is red; a query over 5 s is reported (test_no_hang).
- TestVerdicts: the verdicts from records alone (no display, fast)
- TestCutMidRun: a real pair (viewer, a sixth of the catalog, ~1 min) whose remote connection is cut after 30
  records (GC_IFACE_CUT_AFTER): the queries after it must be 'lost' and test_connection_held must fail.
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gui_compare import roles  # noqa: E402
from gui_compare.roles import RoleCase, classify, slow  # noqa: E402
from tests.display_ok import display_ok  # noqa: E402

CAT = {'a.one': {'role': 'viewer'}, 'a.two': {'role': 'viewer'}, 'a.adm': {'role': 'admin'},
       'a.hang': {'role': 'viewer'}, 'a.ref': {'role': 'viewer'}}
LOCAL = {k + ' then': {'ok': True, 's': 0.1} for k in CAT}
LOST_TEXT = 'not sent: a.two: no connection to the core (Lost: no connection to the core)'


def _held(found):
    case = SimpleNamespace(found=found, ROLE='viewer')
    case.assertEqual = unittest.TestCase('run').assertEqual
    return RoleCase.test_connection_held(case)


class TestVerdicts(unittest.TestCase):
    def test_lost_and_hang_are_their_own_verdicts(self):
        remote = {'a.one then': {'ok': True, 's': 0.2},
                  'a.two then': {'ok': False, 'error': LOST_TEXT, 's': 0.0},
                  'a.adm then': {'ok': False, 'error': LOST_TEXT, 's': 0.0},        # was 'denied': blind
                  'a.hang then': {'ok': False, 'error': 'no answer within 20 s', 's': 20.0},
                  'a.ref then': {'ok': False, 'error': 'QueryRefused: not offered', 's': 0.1}}
        found = classify(CAT, LOCAL, remote, 'viewer')
        self.assertEqual({'a.one': 'ok', 'a.two': 'lost', 'a.adm': 'lost', 'a.hang': 'hang', 'a.ref': 'refused'},
                         {n: f[0] for n, f in found.items()})
        with self.assertRaises(AssertionError):
            _held(found)
        self.assertIsNone(_held({'a.one': ('ok', 'viewer', False, '')}))

    def test_slow_over_five_seconds(self):
        remote = {'a.one then': {'ok': True, 's': 5.01}, 'a.two then': {'ok': True, 's': 4.99},
                  'a.one query': {'ok': True, 's': 9.0}}
        self.assertEqual([('a.one', 5.01, 0.1)], slow(LOCAL, remote))
        self.assertEqual(5.0, roles.HANG_S)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestCutMidRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gui_compare.roles import _load
        from gui_compare.run import run_pair
        import json
        import shutil
        with mock.patch.dict(os.environ, {'GC_IFACE_CUT_AFTER': '30'}):
            cls.base, cls.out, cls.rc_station, cls.rc_remote = run_pair([], mode='iface', role='viewer', ways='then',
                                                                        part='1-6')
        cls._rm = (shutil.rmtree, cls.base)
        with open(os.path.join(cls.out, 'catalog.json'), encoding='utf-8') as fh:
            cat = json.load(fh)
        cls.found = classify(cat, _load(cls.out, 'local'), _load(cls.out, 'remote'), 'viewer')
        with open(os.path.join(cls.out, 'remote.log'), encoding='utf-8', errors='replace') as fh:
            cls.remote_log = fh.read()

    @classmethod
    def tearDownClass(cls):
        rm, base = cls._rm
        rm(base, True)

    def test_cut_happened(self):
        self.assertIn('GC176 cut: remote connection cut after 30 records', self.remote_log, self.remote_log[-2000:])

    def test_hunt_turns_red(self):
        verdicts = [f[0] for f in self.found.values()]
        self.assertGreater(verdicts.count('lost'), 5, verdicts)
        self.assertGreater(verdicts.count('ok') + verdicts.count('denied') + verdicts.count('refused'), 5, verdicts)
        with self.assertRaises(AssertionError):
            _held(self.found)



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStationEndsEarly(unittest.TestCase):
    """ KOORDINATION>TESTWACHE-200: the old fixed end of the station (GC_WAIT_S, 300 s before) - here 5 s after the
        local end, with the whole catalog way 'then' on the remote side still running: the remote side loses the
        core and the hunt turns red ('lost'), the station prints its early end """
    @classmethod
    def setUpClass(cls):
        from gui_compare.roles import _load
        from gui_compare.run import run_pair
        import json
        import shutil
        with mock.patch.dict(os.environ, {'GC_WAIT_S': '5'}):
            cls.base, cls.out, cls.rc_station, cls.rc_remote = run_pair([], mode='iface', role='viewer', ways='then',
                                                                        part='1-3')
        cls._rm = (shutil.rmtree, cls.base)
        with open(os.path.join(cls.out, 'catalog.json'), encoding='utf-8') as fh:
            cat = json.load(fh)
        cls.found = classify(cat, _load(cls.out, 'local'), _load(cls.out, 'remote'), 'viewer')
        with open(os.path.join(cls.out, 'station.log'), encoding='utf-8', errors='replace') as fh:
            cls.station_log = fh.read()

    @classmethod
    def tearDownClass(cls):
        rm, base = cls._rm
        rm(base, True)

    def test_station_says_it_ended_early(self):
        self.assertIn('GC176 station: remote side not done 5 s after the local end', self.station_log,
                      self.station_log[-2000:])

    def test_hunt_turns_red(self):
        verdicts = [f[0] for f in self.found.values()]
        self.assertGreater(verdicts.count('lost'), 5, verdicts)
        with self.assertRaises(AssertionError):
            _held(self.found)


if __name__ == '__main__':
    unittest.main()
