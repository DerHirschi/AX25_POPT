"""
S2 facade, area sched (schedule/sched_ui_port.py): snapshot sched.next for the status bar of the main window
(GUI>KOORDINATION-294 Q12). Fake core and planner, no Tk. Inventions only (MD<n>xxx).
"""
import threading
import unittest
from types import SimpleNamespace

import schedule.sched_ui_port  # noqa: F401  (registers its names)
from core.ui_port import QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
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

    paused = None
    refuse = ''

    def is_paused_all(self):
        return self.paused is not None

    def pause_all(self, by='gui'):
        self.paused = by
        return True, ''

    def resume_all(self, by='gui'):
        if self.refuse:
            return False, self.refuse
        self.paused = None
        return True, ''

    def upcoming(self, n=20, **_kw):
        return list(self.entries[:n])

    # the planner window (R63): sched.plan, sched.history, sched.trigger/suspend/resume
    gen = 7
    hist = ()
    calls = None
    answer = (True, '')

    def cfg(self):
        return {'gui_refresh_s': 2, 'history_max': 500}

    def generation(self):
        return self.gen

    def history(self, limit=100):
        return list(self.hist)[:limit]

    def entry(self, eid):
        return next((dict(e) for e in self.entries if e['eid'] == eid), None)

    def _did(self, *call):
        self.calls = (self.calls or []) + [call]
        return self.answer

    def trigger_now(self, eid, by='gui', origin=None):
        return self._did('trigger', eid, by)

    def suspend(self, eid, until=None, by='gui'):
        return self._did('suspend', eid, until, by)

    def resume(self, eid, by='gui'):
        return self._did('resume', eid, by)


def _core(planner):
    core = fake_core()
    core.get_scheduled_tasker = lambda: SimpleNamespace(get_planner=lambda: planner)
    return core


class TestSchedUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'schedule.sched_ui_port'
    AREA = 'sched'
    SAMPLE_ARGS = {'on': True, 'limit': 10, 'eid': 'b1', 'until': 0.0, 'options': {'log_skips': True}}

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
            NetSession(core, 'operator').query('sched.next')



class TestPauseAll(unittest.TestCase):
    """ CORE-103 (GUI>KOORDINATION-332): the planner switch of the side frame as a command, paused in sched.next """

    def setUp(self):
        self.planner = FakePlanner([_entry('b1')])
        self.core = _core(self.planner)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def _call(self, on, role='operator'):
        client = LocalClient(self.core, role=role)
        self.addCleanup(client.close)
        rec = []
        sub = client.subscribe(lambda kind, f: rec.append(f), kinds={'job_done'})
        job = client.call('sched.pause_all', on=on)
        tasker_round(self.core)
        sub.drain()
        return next(f for f in rec if f.get('id') == job)

    def _next(self):
        tasker_round(self.core)
        return LocalClient(self.core, role='operator').query('sched.next')

    def test_pause_and_resume_by_gui(self):
        self.assertFalse(self._next()['paused'])
        self.assertTrue(self._call(True)['ok'])
        self.assertEqual(self.planner.paused, 'gui')
        self.assertTrue(self._next()['paused'])                # marked dirty: the next round shows it
        self.assertTrue(self._call(False)['ok'])
        self.assertFalse(self._next()['paused'])

    def test_paused_also_when_not_ticking(self):
        self.planner.paused, self.planner.ticking = 'gui', False
        got = self._next()
        self.assertEqual((got['running'], got['paused']), (False, True))

    def test_refusal_is_job_failed(self):
        self.planner.paused, self.planner.refuse = 'gui', 'remote may not resume'
        done = self._call(False)
        self.assertFalse(done['ok'])
        self.assertIn('sched_pause_refused: remote may not resume', done['error'])

    def test_without_planner(self):
        self.core.get_scheduled_tasker = lambda: None
        done = self._call(True)
        self.assertFalse(done['ok'])
        self.assertIn('sched_no_planner', done['error'])

    def test_role_and_network(self):
        with self.assertRaises(CommandRefused):
            LocalClient(self.core, role='viewer').call('sched.pause_all', on=True)
        session = NetSession(self.core, role='operator')     # a network admin: net_admin.py (S4 core_only)
        self.addCleanup(session.close)
        with self.assertRaises(CommandRefused):
            session.call('sched.pause_all', on=True)
        self.assertIsNone(self.planner.paused)


if __name__ == '__main__':
    unittest.main()
