"""
S2 facade, area sched (schedule/sched_ui_port.py): snapshot sched.next for the status bar of the main window
(GUI>KOORDINATION-294 Q12). Fake core and planner, no Tk. Inventions only (MD<n>xxx).
"""
import threading
import unittest
from types import SimpleNamespace

import schedule.sched_ui_port  # noqa: F401  (registers its names)
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from schedule.planner import MODE_RUN
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract


def _entry(eid, kind='beacon', title='Beacon MD1XXX', due=2000.0, mode=MODE_RUN, suspended=None, system=False):
    return {'eid': eid, 'kind': kind, 'title': title, 'next_due': due, 'mode': mode, 'suspended_until': suspended,
            'in_s': 60.0, 'enabled': True, 'system': system}


class FakePlanner:
    def __init__(self, entries, ticking=True):
        self.entries = entries
        self.ticking = ticking

    def is_ticking(self):
        return self.ticking

    def upcoming(self, n=20, **_kw):
        return list(self.entries[:n])


def _core(planner):
    core = fake_core()
    core.get_scheduled_tasker = lambda: SimpleNamespace(get_planner=lambda: planner)
    return core


class TestSchedUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'schedule.sched_ui_port'
    AREA = 'sched'

    def make_core(self):
        return _core(FakePlanner([_entry('b1')]))


class TestNext(unittest.TestCase):
    def _next(self, planner, role='admin'):
        core = _core(planner)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        return LocalClient(core, role=role).query('sched.next')

    def test_next_run(self):
        got = self._next(FakePlanner([_entry('x0', mode='off'), _entry('x1', suspended=5.0),
                                      _entry('b1', due=2000.5), _entry('b2', due=3000.0)]))
        self.assertEqual((got['available'], got['running'], got['eid'], got['kind'], got['title'], got['next_due']),
                         (True, True, 'b1', 'beacon', 'Beacon MD1XXX', 2000.5))

    def test_nothing_planned(self):
        got = self._next(FakePlanner([_entry('x0', due=None)]))
        self.assertEqual((got['running'], got['eid'], got['next_due']), (True, None, None))

    def test_not_ticking(self):
        got = self._next(FakePlanner([_entry('b1')], ticking=False))
        self.assertEqual((got['available'], got['running'], got['eid']), (True, False, None))

    def test_no_planner(self):
        got = self._next(None)
        self.assertEqual((got['available'], got['running']), (False, False))
        core = fake_core()                                  # no tasker at all
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        self.assertFalse(LocalClient(core).query('sched.next')['available'])

    def test_roles(self):
        self.assertEqual(QUERIES['sched.next'].role, 'operator')
        self.assertTrue(QUERIES['sched.next'].local_only)
        self.assertEqual(self._next(FakePlanner([_entry('b1')]), role='operator')['eid'], 'b1')
        core = _core(FakePlanner([_entry('b1')]))
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='viewer').query('sched.next')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'admin').query('sched.next')


if __name__ == '__main__':
    unittest.main()
