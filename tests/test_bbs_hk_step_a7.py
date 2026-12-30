"""
A7 night step (doc/protokolle/bbs_housekeeping.md 1): waits for a forward session (at most 30 min, else skipped),
data/bbs and its archive made only below an existing data folder, the state file for bbs.hk_status, the result
line, the sysop PN only for the dry run report (first night, then weekly) and errors. Fake DB, invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from bbs import bbs_hk_step as step
from tests.test_bbs_hk_run_a7 import FakeDB, row, ts

NOW = datetime(2026, 12, 29, 3, 0)


class TestNight(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.data = os.path.join(self.base, 'data')
        os.mkdir(self.data)
        self.notes = []

    def night(self, db, cfg=None, now=NOW, **kw):
        return step.night(db, cfg or {}, self.data, 'MD2BBS', now, notify=lambda t, m: self.notes.append((t, m)),
                          sleep=lambda s: None, **kw)

    def test_dry_run_report_first_night_then_weekly(self):
        db = FakeDB([row(1, 95), row(2, 1)])
        rep = self.night(db)
        self.assertEqual((rep['dry_run'], rep['expired']), (True, 1))
        self.assertEqual(len(self.notes), 1)
        self.assertIn('dry run: 1 expired', self.notes[0][1])
        self.night(db, now=NOW + timedelta(days=1))
        self.assertEqual(len(self.notes), 1)
        self.night(db, now=NOW + timedelta(days=7))
        self.assertEqual(len(self.notes), 2)
        state = step.load_state(os.path.join(self.data, 'bbs'))
        self.assertEqual((state['dry_run'], state['last_result']['expired']), (True, 1))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, 'bbs')).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, 'bbs', step.STATE_FILE)).st_mode), 0o600)

    def test_real_run_no_mail_but_archive_below_data(self):
        db = FakeDB([row(1, 1, flag='X', hk_ts=ts(20)), row(2, 95)])
        rep = self.night(db, {'hk_dry_run': False})
        self.assertEqual((rep['purged'], rep['expired'], self.notes), (1, 1, []))
        self.assertTrue(os.listdir(os.path.join(self.data, 'bbs', 'archive')))

    def test_error_mail(self):
        db = FakeDB([row(2, 95)])
        db.bbs_hk_expire = mock.Mock(side_effect=RuntimeError('x'))
        self.night(db, {'hk_dry_run': False})
        self.assertEqual(len(self.notes), 1)
        self.assertIn('error RuntimeError', self.notes[0][1])

    def test_forward_session_wait_and_skip(self):
        busy = iter([True, True, False])
        rep = self.night(FakeDB([row(2, 95)]), fwd_busy=lambda: next(busy))
        self.assertEqual(rep['expired'], 1)
        rep = self.night(FakeDB([row(2, 95)]), fwd_busy=lambda: True)
        self.assertTrue(rep['skipped'])
        self.assertEqual(step.result_line(rep), 'BBS housekeeping: skipped (forward session running)')

    def test_no_data_folder_nothing_written(self):
        shutil.rmtree(self.data)
        db = FakeDB([row(1, 1, flag='X', hk_ts=ts(20))])
        rep = step.night(db, {'hk_dry_run': False}, self.data, 'MD2BBS', NOW, sleep=lambda s: None)
        self.assertEqual((rep['kept_no_archive'], rep['purged']), (1, 0))
        self.assertFalse(os.path.exists(self.data))

    def test_off(self):
        db = FakeDB([row(2, 95)])
        self.assertTrue(self.night(db, {'hk_on': False})['off'])
        self.assertEqual(db.calls, [])

    def test_is_local(self):
        loc = step.is_local_of('MD2BBS-1')
        self.assertTrue(loc({'to_bbs': 'MD2BBS.#TST.DEU.EU'}))
        self.assertTrue(loc({'to_bbs': ''}))
        self.assertFalse(loc({'to_bbs': 'MD9BBS'}))

    def test_state_file_garbage(self):
        folder = step.bbs_dir(self.data)
        with open(os.path.join(folder, step.STATE_FILE), 'w') as f:
            f.write('[1,2')
        self.assertEqual(step.load_state(folder), {})
        with open(os.path.join(folder, step.STATE_FILE), 'w') as f:
            f.write('{"evil": 1, "dry_run": true}')
        self.assertEqual(step.load_state(folder), {'dry_run': True})


if __name__ == '__main__':
    unittest.main()


class FakeHold:
    def __init__(self, rows):
        self.rows, self.applied = rows, []

    def list(self, limit=200):
        return list(self.rows)

    def apply(self, bids, action, by_call, via):
        self.applied.append((list(bids), action, by_call, via))
        return list(bids)


class TestHoldtime(unittest.TestCase):
    T = NOW.timestamp()

    def rows(self):
        return [dict(bid='A1MD1BBS', reason='rule', rx_ts=self.T - 7 * 3600),
                dict(bid='A2MD1BBS', reason='noroute', rx_ts=self.T - 3600),
                dict(bid='A3MD1BBS', reason='no_crc', rx_ts=self.T - 99 * 3600),
                dict(bid='A4MD1BBS', reason='passive_pn', rx_ts=self.T - 99 * 3600)]   # SECURITY>BBS-129 SOLL 1

    def test_off_dry_real(self):
        hold = FakeHold(self.rows())
        self.assertEqual(step.holdtime(hold, {'hk_hold_hours': 0}, NOW, True), 0)
        self.assertEqual(step.holdtime(hold, {'hk_hold_hours': 6}, NOW, False), 1)
        self.assertEqual(hold.applied, [])
        self.assertEqual(step.holdtime(hold, {'hk_hold_hours': 6}, NOW, True), 1)
        self.assertEqual(hold.applied, [(['A1MD1BBS'], 'release', 'system', 'HOLDTIME')])

    def test_in_the_night(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        os.mkdir(os.path.join(base, 'data'))
        hold = FakeHold(self.rows())
        rep = step.night(FakeDB([]), {'hk_dry_run': False, 'hk_hold_hours': 1}, os.path.join(base, 'data'), 'MD2BBS',
                         NOW, sleep=lambda s: None, hold=hold)
        self.assertEqual(rep['released'], 2)
        self.assertIn('2 released', step.result_line(rep))


class TestRestore(unittest.TestCase):
    def test_bbs_restore(self):
        from types import SimpleNamespace
        from bbs.bbs_main import BBS
        calls = []
        fake = SimpleNamespace(_db=SimpleNamespace(bbs_hk_restore=lambda ids: calls.append(ids) or ids[:1]),
                               _logTag='T: ')
        self.assertEqual(BBS.housekeeping_restore(fake, [5, 5, True, '6', 7], 'MD1HST'), [5])
        self.assertEqual(calls, [[5, 7]])
        self.assertEqual(BBS.housekeeping_restore(SimpleNamespace(_db=None, _logTag=''), [5]), [])
