import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 69 S1b: planner history over a restart (schedule/plan_history_file.py; planner_cfg history_file, off by
default). H-xx in DEV-Scheduler/berichte.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

try:
    from test_schedule_golden import BerlinTZ, FakeCfg, Recorder, beacon, new_cfg
except ImportError:
    from tests.test_schedule_golden import BerlinTZ, FakeCfg, Recorder, beacon, new_cfg
from schedule import plan_history_file as H
from schedule import planner as P
from schedule import popt_sched_tasker as pst


def rec(ts, eid='beacon:1:MD1XXX>BEACON', result='ok', **kw):
    out = dict(ts=ts, eid=eid, kind='BEACON', title='Bake', target='BEACON', port_ids=(1,), trigger='schedule',
               result=result, reason='', duration_ms=1.5, late_s=0.2)
    out.update(kw)
    return out


class _Tmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'scheduler', H.HISTORY_NAME)


class RecordTest(unittest.TestCase):
    def test_h01_clean_record(self):
        self.assertEqual(H.clean_record(rec(100))['port_ids'], (1,))
        for bad in (None, 'x', rec(0), rec(-1), rec(True), rec('1'), rec(5, eid=''), rec(5, eid=7)):
            self.assertIsNone(H.clean_record(bad), bad)
        odd = H.clean_record(rec(5, port_ids=[1, 'x', True], duration_ms='9', title='T' * 500, reason=None))
        self.assertEqual((odd['port_ids'], odd['duration_ms'], len(odd['title']), odd['reason']), ((1,), 0.0, 200, ''))


class FileTest(_Tmp):
    def test_h02_off_writes_nothing(self):
        hf = H.HistoryFile(self.path)
        hf.add(rec(100))
        self.assertEqual(hf.flush(), 0)
        self.assertFalse(os.path.exists(self.path))

    def test_h03_roundtrip(self):
        hf = H.HistoryFile(self.path)
        hf.configure(True, 256)
        for t in (100, 101, 102):
            hf.add(rec(t, title='Bake MD1XXX ä'))
        hf.add('not a record')
        self.assertEqual(hf.flush(), 3)
        self.assertEqual(hf.flush(), 0)
        hf.add(rec(103, result='error', reason='conn_not_started'))
        hf.flush()
        got = H.HistoryFile(self.path).load(500)
        self.assertEqual([r['ts'] for r in got], [100.0, 101.0, 102.0, 103.0])
        self.assertEqual((got[0]['title'], got[3]['reason']), ('Bake MD1XXX ä', 'conn_not_started'))
        self.assertEqual([r['ts'] for r in H.HistoryFile(self.path).load(2)], [102.0, 103.0])

    def test_h04_rotation_keeps_two_files(self):
        hf = H.HistoryFile(self.path)
        hf.configure(True, 1)                       # 1 KB
        for t in range(1, 41):
            hf.add(rec(float(t)))
            hf.flush()
        self.assertTrue(os.path.exists(self.path + '.1'))
        self.assertLessEqual(os.path.getsize(self.path), 1024)
        self.assertLessEqual(os.path.getsize(self.path + '.1'), 1024)
        got = [r['ts'] for r in hf.load(500)]
        self.assertEqual(got, sorted(got))
        self.assertEqual(got[-1], 40.0)
        self.assertFalse(os.path.exists(self.path + '.2'))

    def test_h05_broken_lines_skipped(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(rec(1)) + '\n{broken\n\n' + json.dumps({'ts': 2}) + '\n' + json.dumps(rec(3)) + '\n')
        self.assertEqual([r['ts'] for r in H.HistoryFile(self.path).load(10)], [1.0, 3.0])

    def test_h11_torn_last_line_after_a_crash(self):
        """ hunt R42 'restart in the middle': PoPT killed while writing leaves half a line without a newline; the
        first record after the restart must not stick to it (before: it was lost with the torn line) """
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(rec(1)) + '\n' + json.dumps(rec(2))[:25])          # torn while writing
        hf = H.HistoryFile(self.path)
        hf.configure(True, 64)
        hf.add(rec(3))
        hf.add(rec(4))
        self.assertEqual(hf.flush(), 2)
        self.assertEqual([r['ts'] for r in H.HistoryFile(self.path).load(10)], [1.0, 3.0, 4.0])
        hf.add(rec(5))                                                               # counter-check: a whole file
        hf.flush()                                                                   # gets no empty lines
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(f.read().count('\n\n'), 0)

    def test_h06_write_error_logged(self):
        os.makedirs(self.path)                      # a directory where the file should be
        hf = H.HistoryFile(self.path)
        hf.configure(True, 256)
        hf.add(rec(1))
        with mock.patch.object(H, 'log_throttled') as log:
            self.assertEqual(hf.flush(), 0)
        log.assert_called_once()

    def test_h07_buffer_bounded_and_off_clears(self):
        hf = H.HistoryFile(self.path)
        hf.configure(True, 256)
        with mock.patch.object(H, 'BUFFER_MAX', 3):
            for t in range(1, 6):
                hf.add(rec(t))
        self.assertEqual([r['ts'] for r in hf._buf], [3.0, 4.0, 5.0])
        hf.configure(False, 256)
        self.assertEqual(hf._buf, [])


class PlannerLoadTest(unittest.TestCase):
    def test_h08_load_before_this_run(self):
        t = [1000.0]
        pl = P.Planner(clock=lambda: t[0])
        pl.set_cfg(dict(history_max=50))
        pl.load_history([rec(float(i)) for i in range(1, 61)])
        hist = pl.history(100)
        self.assertEqual(len(hist), 50)
        self.assertEqual({h['ts'] for h in hist}, {float(i) for i in range(11, 61)})


class TaskerHistoryFileTest(BerlinTZ, _Tmp):
    START = (2026, 12, 22, 10, 0, 0)

    def setUp(self):
        _Tmp.setUp(self)

    def recorder(self, cfg):
        with mock.patch.object(pst, 'HistoryFile', lambda: H.HistoryFile(self.path)):
            rec_ = Recorder(cfg, self.ts(*self.START))
        self.addCleanup(rec_.stop)
        return rec_

    def cfg(self, **planner):
        cfg = FakeCfg(beacons=[beacon('BEACON', new_cfg(intervall=10))])
        cfg.get_planner_cfg = lambda: dict(P.getNew_planner_cfg(), **planner)
        return cfg

    def test_h09_over_a_restart(self):
        first = self.recorder(self.cfg(history_file=True))
        first.run(1300)                             # two beacon runs (10 min)
        self.assertGreaterEqual(first.tasker.save_history(), 2)
        before = [(h['ts'], h['eid']) for h in first.tasker.get_planner().history(50)]
        second = self.recorder(self.cfg(history_file=True))
        after = [(h['ts'], h['eid']) for h in second.tasker.get_planner().history(50)]
        self.assertEqual(sorted(after), sorted(before))

    def test_h10_default_off_no_file(self):
        rec_ = self.recorder(self.cfg())
        rec_.run(700)
        self.assertEqual(rec_.tasker.save_history(), 0)
        self.assertFalse(os.path.exists(self.path))

    def test_h11_skips_only_with_log_skips(self):
        cfg = self.cfg(history_file=True, log_skips=False)
        cfg.beacon_switch = False                   # every run skipped (beacon switch off)
        rec_ = self.recorder(cfg)
        rec_.run(700)
        rec_.tasker.save_history()
        self.assertFalse(os.path.exists(self.path) and H.HistoryFile(self.path).load(50))
        cfg = self.cfg(history_file=True, log_skips=True)          # counter-check: the skips are there
        cfg.beacon_switch = False
        rec_ = self.recorder(cfg)
        rec_.run(700)
        rec_.tasker.save_history()
        self.assertEqual({r['reason'] for r in H.HistoryFile(self.path).load(50)}, {'beacon_switch_off'})


if __name__ == '__main__':
    unittest.main()
