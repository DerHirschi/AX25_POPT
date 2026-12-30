"""
A7 H-3 night run (doc/protokolle/bbs_housekeeping.md 1-2, 8) against a fake of the DB interface of DEV-DB
(DB>BBS-31/33/34): stages, dry run counts the same and changes nothing, portions/limit/stop, DL clock, the archive
before the purge and no purge without it. Invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta
from unittest import mock

from bbs import bbs_hk_run as hkrun

NOW = datetime(2026, 12, 29, 3, 0)


def ts(days):
    return (NOW - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')


def row(msgid, days, **kw):
    r = dict(msgid=msgid, bid=f'B{msgid}MD1BBS', typ='P', flag='F', new=0, rx_time=ts(days), time=ts(days),
             to_call='MD3XYZ', from_call='MD1ABC', to_bbs='MD2BBS.#TST.DEU.EU', from_bbs='MD1BBS.#TST.DEU.EU',
             subject='s', header='', open_q=False, marked=False, q_rows=0, hk_ts=None, trash_ts=None)
    r.update(kw)
    return r


class FakeDB:
    def __init__(self, rows):
        self.rows = {r['msgid']: dict(r) for r in rows}
        self.calls = []

    def bbs_hk_candidates(self, after_msgid=0, limit=200, skip_flags=('E',)):
        self.calls.append(('candidates', after_msgid))
        return [dict(self.rows[k]) for k in sorted(self.rows) if k > after_msgid and
                self.rows[k]['flag'] not in skip_flags][:limit]

    def bbs_hk_expire(self, msgids, now=None):
        self.calls.append(('expire', list(msgids)))
        for k in msgids:
            self.rows[k].update(flag='X', hk_ts=now.strftime('%Y-%m-%d %H:%M:%S'))
        return list(msgids)

    def bbs_hk_seen(self, msgids, now=None):
        self.calls.append(('seen', list(msgids)))
        for k in msgids:
            self.rows[k]['hk_ts'] = now.strftime('%Y-%m-%d %H:%M:%S')
        return list(msgids)

    def bbs_hk_archive_rows(self, msgids):
        if len(msgids) > 50:
            raise ValueError('at most 50')                  # as DB>BBS-32
        self.calls.append(('archive_rows', list(msgids)))
        return [dict(self.rows[k], msg=b'text') for k in msgids]

    def bbs_hk_purge(self, msgids):
        self.calls.append(('purge', list(msgids)))
        return [(k, self.rows.pop(k)['bid']) for k in msgids]


def local(r):
    return r['to_bbs'].startswith('MD2BBS')


class TestArchiveChunks(unittest.TestCase):

    def test_120_finals_read_in_chunks_of_50(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        db = FakeDB([row(n, 1, flag='X', hk_ts=ts(20)) for n in range(1, 121)])
        rep = hkrun.run(db, {'hk_dry_run': False}, NOW, local, os.path.join(base, 'a'))
        self.assertEqual([len(c[1]) for c in db.calls if c[0] == 'archive_rows'], [50, 50, 20])
        self.assertEqual((rep['archived'], rep['purged']), (120, 120))

    def test_missing_rows_no_purge(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        db = FakeDB([row(n, 1, flag='X', hk_ts=ts(20)) for n in range(1, 4)])
        db.bbs_hk_archive_rows = lambda ids: []
        rep = hkrun.run(db, {'hk_dry_run': False}, NOW, local, os.path.join(base, 'a'))
        self.assertEqual((rep['kept_no_archive'], rep['purged']), (3, 0))


class TestRun(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.arch = os.path.join(self.dir, 'archive')

    def rows(self):
        return [row(1, 10), row(2, 95),                                        # PN read: young / old
                row(3, 40, to_bbs='MD9BBS', q_rows=2),                         # forwarded, done -> X
                row(4, 400, to_bbs='MD9BBS', q_rows=1, open_q=True),            # open queue: never
                row(5, 70, typ='B', to_call='ALL', to_bbs='TST'),              # bulletin -> X
                row(6, 999, marked=True), row(7, 999, flag='H'),
                row(8, 1, flag='X', hk_ts=ts(15)), row(9, 1, flag='X', hk_ts=ts(3)),
                row(10, 1, flag='DL', trash_ts=ts(20)), row(11, 1, flag='DL')]  # DL without clock -> seen

    def test_dry_run_counts_and_changes_nothing(self):
        db = FakeDB(self.rows())
        rep = hkrun.run(db, {}, NOW, local, self.arch)
        self.assertEqual((rep['dry_run'], rep['done'], rep['expired'], rep['final'], rep['seen']),
                         (True, True, 3, 2, 1))
        self.assertEqual([c[0] for c in db.calls], ['candidates'])
        self.assertFalse(os.path.exists(self.arch))

    def test_real_run_same_numbers(self):
        dry = hkrun.run(FakeDB(self.rows()), {}, NOW, local, self.arch)
        db = FakeDB(self.rows())
        rep = hkrun.run(db, {'hk_dry_run': False}, NOW, local, self.arch)
        for k in ('expired', 'final', 'seen'):
            self.assertEqual(rep[k], dry[k], k)
        self.assertEqual((rep['archived'], rep['purged']), (2, 2))
        self.assertEqual(sorted(db.rows), [1, 2, 3, 4, 5, 6, 7, 9, 11])
        self.assertEqual({k for k in db.rows if db.rows[k]['flag'] == 'X'}, {2, 3, 5, 9})
        self.assertIsNotNone(db.rows[11]['hk_ts'])
        order = [c[0] for c in db.calls]
        self.assertLess(order.index('archive_rows'), order.index('purge'))
        with zipfile.ZipFile(os.path.join(self.arch, 'bbs_2026-12-29.zip')) as z:
            self.assertIn(b'$B8MD1BBS', z.read('bbs_2026-12-29.txt'))
        # CORE>BBS-31 (P164): a second run without new finals writes nothing into the archive
        path = os.path.join(self.arch, 'bbs_2026-12-29.zip')
        before = (os.path.getsize(path), os.stat(path).st_mtime_ns, sorted(os.listdir(self.arch)))
        again = hkrun.run(db, {'hk_dry_run': False}, NOW, local, self.arch)
        self.assertEqual(again['archived'], 0)
        self.assertEqual((os.path.getsize(path), os.stat(path).st_mtime_ns, sorted(os.listdir(self.arch))), before)

    def test_no_archive_no_purge(self):
        db = FakeDB(self.rows())
        with mock.patch.object(hkrun.bbs_hk_archive, 'append_night', return_value=None):
            rep = hkrun.run(db, {'hk_dry_run': False}, NOW, local, self.arch)
        self.assertEqual((rep['kept_no_archive'], rep['purged']), (2, 0))
        self.assertIn(8, db.rows)
        self.assertNotIn('purge', [c[0] for c in db.calls])

    def test_archive_off_purges(self):
        db = FakeDB(self.rows())
        rep = hkrun.run(db, {'hk_dry_run': False, 'hk_archive': False}, NOW, local, self.arch)
        self.assertEqual((rep['archived'], rep['purged']), (0, 2))
        self.assertNotIn('archive_rows', [c[0] for c in db.calls])

    def test_portions_limit_and_stop(self):
        rows = [row(n, 95) for n in range(1, 36)]
        db = FakeDB(rows)
        paced = []
        rep = hkrun.run(db, {'hk_portion': 10, 'hk_max_portions': 3}, NOW, local, self.arch,
                        pace=lambda: paced.append(1))
        self.assertEqual((rep['portions'], rep['done'], rep['expired']), (3, False, 30))
        self.assertEqual([c[1] for c in db.calls], [0, 10, 20])
        self.assertEqual(len(paced), 3)
        rep = hkrun.run(FakeDB(rows), {'hk_portion': 10}, NOW, local, self.arch)
        self.assertEqual((rep['portions'], rep['done'], rep['expired']), (4, True, 35))
        rep = hkrun.run(FakeDB(rows), {'hk_portion': 10}, NOW, local, self.arch, should_stop=lambda: True)
        self.assertEqual((rep['portions'], rep['stopped'], rep['expired']), (0, True, 0))

    def test_off_and_db_error(self):
        db = FakeDB(self.rows())
        self.assertTrue(hkrun.run(db, {'hk_on': False}, NOW, local, self.arch)['done'])
        self.assertEqual(db.calls, [])
        db.bbs_hk_expire = mock.Mock(side_effect=RuntimeError('rolled back'))
        rep = hkrun.run(db, {'hk_dry_run': False}, NOW, local, self.arch)
        self.assertEqual((rep['error'], rep['done']), ('RuntimeError', False))

    def test_db_off(self):
        class Off(FakeDB):
            def bbs_hk_candidates(self, **kw):
                return []
        rep = hkrun.run(Off([]), {'hk_dry_run': False}, NOW, local, self.arch)
        self.assertEqual((rep['done'], rep['expired'], rep['portions']), (True, 0, 1))


if __name__ == '__main__':
    unittest.main()


class TestPossible(unittest.TestCase):
    def test_needs_every_method(self):
        from bbs import bbs_hk_run
        self.assertFalse(bbs_hk_run.possible(None))
        self.assertFalse(bbs_hk_run.possible(object()))
        self.assertTrue(bbs_hk_run.possible(FakeDB([])))
        db = FakeDB([])
        db.bbs_hk_purge = None
        self.assertFalse(bbs_hk_run.possible(db))
