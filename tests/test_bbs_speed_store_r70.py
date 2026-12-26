"""R70 PRIO 58 rest L2 (spec bbs_forward.md 3.18): speeds and down times of the forward partners over a restart.

- export / import through bbs_speed_store: the PN distribution picks the same partner after a restart;
- the down time counts from the first error before the restart, not from the start;
- a damaged, too big, foreign or missing file: empty start; entries older than KEEP_DAYS and bad values go;
  at most PARTNERS_MAX partners;
- the BBS cron writes only when something changed and at most every SAVE_S; close() writes; a BBS built without
  __init__ never writes. Temp folders only, no DB, no Tk. Inventions only (MD<n>xxx).
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401
from bbs import bbs_speed_store as store
from bbs import bbs_status
from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus

NOW = 1_800_000_000.0


def measured(st, call, bps, n=3, t0=NOW - 3600):
    for i in range(n):
        start = t0 + i * 100
        st.session_end(call, start, now=start + 30, rx=bps * 30, tx=0)    # over SPEED_MIN_BYTES


def restart(st, folder, now=NOW):
    assert store.save(folder, st.export_speeds())
    fresh = BBSStatus()
    fresh.import_speeds(store.load(folder), now=now)
    return fresh


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(store, 'BBS_LOG')
        self.log = p.start()
        self.addCleanup(p.stop)

    def write(self, text):
        with open(os.path.join(self.dir, store.FILE_NAME), 'w', encoding='utf-8') as fh:
            fh.write(text)


class OverARestart(Base):
    def test_speed_and_runs_kept(self):
        st = BBSStatus()
        measured(st, 'MD2BBS', 900)
        measured(st, 'MD3BBS', 300)
        st.session_end('MD3BBS', NOW - 50, now=NOW - 40)            # too short: a run, no value
        fresh = restart(st, self.dir)
        self.assertEqual(fresh.speed('MD2BBS'), st.speed('MD2BBS'))
        self.assertEqual(fresh.speed('MD3BBS'), st.speed('MD3BBS'))
        self.assertEqual(fresh.last_good('MD2BBS'), st.last_good('MD2BBS'))

    def test_pick_balanced_the_same_after_a_restart(self):
        st = BBSStatus()
        measured(st, 'MD3BBS', 900)
        measured(st, 'MD2BBS', 300)
        bbs = BBS.__new__(BBS)
        bbs._pms_cfg = {}
        bbs._status = restart(st, self.dir)
        self.assertEqual(bbs._pick_balanced(['MD2BBS', 'MD3BBS'], quiet=True), 'MD3BBS')

    def test_down_time_counts_from_the_first_error(self):
        st = BBSStatus()
        st.note_error('MD2BBS', 'no connect', now=NOW - 7 * 3600)
        fresh = restart(st, self.dir)
        self.assertEqual(fresh.fail_since('MD2BBS'), NOW - 7 * 3600)
        self.assertTrue(fresh.is_down('MD2BBS', 6, now=NOW))

    def test_measured_since_the_start_wins(self):
        st = BBSStatus()
        measured(st, 'MD2BBS', 900)
        store.save(self.dir, st.export_speeds())
        fresh = BBSStatus()
        measured(fresh, 'MD2BBS', 100)
        fresh.import_speeds(store.load(self.dir), now=NOW)
        self.assertEqual(fresh.speed('MD2BBS')['bps'], 100)


class Bounds(Base):
    def test_missing_damaged_too_big_foreign(self):
        self.assertEqual(store.load(self.dir), {})
        for text in ('{not json', '[]', json.dumps({'v': 2, 'partners': {}}), json.dumps({'v': 1, 'partners': []})):
            with self.subTest(text):
                self.write(text)
                self.assertEqual(store.load(self.dir), {})
        self.write(' ' * (store.FILE_MAX + 1))
        self.assertEqual(store.load(self.dir), {})
        self.assertTrue(self.log.warning.called)

    def test_bad_values_and_old_entries_go(self):
        partners = {
            'MD2BBS': {'rates': [500, 'x', -1, float('nan'), True], 'runs': [1, 0, 2, True], 'fail_since': 'x',
                       'last_good': NOW + 9999, 'ts': NOW - 60},
            'MD3BBS': {'rates': [700], 'runs': [1], 'ts': NOW - (store.KEEP_DAYS + 1) * 86400},
            'MD4BBS': 'no entry', 'MD5BBS': {'rates': [700], 'ts': 'x'},
        }
        st = BBSStatus()
        self.assertEqual(st.import_speeds(partners, now=NOW), 1)
        self.assertEqual(st.speed('MD2BBS'), {'bps': 500, 'measured': 1, 'runs': 2, 'aborts': 1})
        self.assertIsNone(st.fail_since('MD2BBS'))
        self.assertIsNone(st.last_good('MD2BBS'))
        self.assertEqual(st.speed('MD3BBS')['measured'], 0)

    def test_at_most_partners_max_and_values_per_partner(self):
        st = BBSStatus()
        with mock.patch.object(store, 'PARTNERS_MAX', 3):
            for n in range(5):
                measured(st, f'MD{n}BBS', 100 + n, n=bbs_status.SPEED_SESSIONS + 5, t0=NOW - 9000 + n * 3000)
            data = st.export_speeds()
        self.assertEqual(sorted(data), ['MD2BBS', 'MD3BBS', 'MD4BBS'])       # touched last
        self.assertEqual(len(data['MD4BBS']['rates']), bbs_status.SPEED_SESSIONS)
        big = {f'MD{n}X': dict(data['MD4BBS'], ts=NOW - n) for n in range(store.PARTNERS_MAX + 20)}
        fresh = BBSStatus()
        self.assertEqual(fresh.import_speeds(big, now=NOW), store.PARTNERS_MAX)
        self.assertEqual(fresh.speed('MD0X')['measured'], bbs_status.SPEED_SESSIONS)     # the newest are kept
        self.assertEqual(fresh.speed(f'MD{store.PARTNERS_MAX + 5}X')['measured'], 0)

    def test_file_over_the_limit_not_written(self):
        with mock.patch.object(store, 'FILE_MAX', 50):
            self.assertFalse(store.save(self.dir, {'MD2BBS': {'rates': [1.0] * 20, 'ts': NOW}}))
        self.assertFalse(os.path.exists(os.path.join(self.dir, store.FILE_NAME)))


class Cron(Base):
    def bbs(self, on=True):
        bbs = BBS.__new__(BBS)
        bbs._status = BBSStatus()
        if on:
            bbs._speed_store_on = True
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.dir)
        p.start()
        self.addCleanup(p.stop)
        return bbs

    def test_writes_only_when_changed_and_not_too_often(self):
        bbs = self.bbs()
        bbs._speed_saved = 0
        self.assertFalse(bbs._speed_store_flush())                  # nothing measured
        measured(bbs._status, 'MD2BBS', 400)
        self.assertTrue(bbs._speed_store_flush())
        measured(bbs._status, 'MD2BBS', 500)
        self.assertFalse(bbs._speed_store_flush())                  # within SAVE_S
        self.assertTrue(bbs._speed_store_flush(True))               # the stop
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS'])

    def test_a_bbs_without_init_never_writes(self):
        bbs = self.bbs(on=False)
        measured(bbs._status, 'MD2BBS', 400)
        self.assertFalse(bbs._speed_store_flush(True))
        self.assertFalse(os.path.exists(os.path.join(self.dir, store.FILE_NAME)))

    def test_load_at_the_start(self):
        st = BBSStatus()
        measured(st, 'MD2BBS', 400, t0=NOW - 600)
        store.save(self.dir, st.export_speeds())
        bbs = self.bbs()
        bbs._logTag = ''
        with mock.patch('time.time', return_value=NOW):
            bbs._speed_load()
        self.assertEqual(bbs._status.speed('MD2BBS')['bps'], 400)

    def test_not_written_is_tried_again(self):
        bbs = self.bbs()
        bbs._speed_saved = 0
        measured(bbs._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', return_value=False):
            self.assertFalse(bbs._speed_store_flush(True))
        self.assertTrue(bbs._speed_store_flush(True))


if __name__ == '__main__':
    unittest.main()
