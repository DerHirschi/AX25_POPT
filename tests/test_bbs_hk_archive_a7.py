"""
A7 H-4 archive (doc/protokolle/bbs_housekeeping.md 4, SECURITY>BBS-127 MUSS 2): monthly ZIP with one member per
night in the import format, dir 0700, file 0600, atomic, read back by the import, space check, prune. Invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from collections import namedtuple
from datetime import datetime
from unittest import mock

from bbs import bbs_hk_archive as arch
from bbs.bbs_mail_import import _parse

DAY = datetime(2026, 12, 29, 3, 0)


def pn(bid, msg=b'hello\r\nworld\r\n', **kw):
    m = dict(typ='P', to_call='MD3XYZ', to_bbs='MD3BBS.#TST.DEU.EU', from_call='MD1ABC', from_bbs='MD1BBS.#TST.DEU.EU',
             bid=bid, subject='test ' + bid, header=b'R:261228/0100Z @:MD1BBS.#TST.DEU.EU\r\n', msg=msg)
    m.update(kw)
    return m


class TestArchive(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dir = os.path.join(self.base, 'archive')

    def _member(self, path, day='2026-12-29'):
        with zipfile.ZipFile(path) as z:
            return z.read(f'bbs_{day}.txt')

    def test_modes_and_round_trip_through_the_import(self):
        path = arch.append_night(self.dir, [pn('A1MD1BBS'), pn('A2MD1BBS', typ='B', to_call='ALL', to_bbs='TST')],
                                 DAY, 24)
        self.assertEqual(path, os.path.join(self.dir, 'bbs_2026-12.zip'))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        mails, err = _parse(self._member(path))
        self.assertEqual(err, '')
        self.assertEqual([(m['message_type'], m['bid'], m['receiver'], m['subject']) for m in mails],
                         [('P', 'A1MD1BBS', 'MD3XYZ', 'test A1MD1BBS'), ('B', 'A2MD1BBS', 'ALL', 'test A2MD1BBS')])
        self.assertIn(b'hello', mails[0]['msg'])
        self.assertEqual(os.listdir(self.dir), ['bbs_2026-12.zip'])          # no temp file left

    def test_ex_line_and_empty_text(self):
        path = arch.append_night(self.dir, [pn('A3MD1BBS', msg=b'x\r\n/ex\r\ny'), pn('A4MD1BBS', msg=b'')], DAY, 24)
        mails, err = _parse(self._member(path))
        self.assertEqual((err, len(mails)), ('', 2))
        self.assertIn(b'y', mails[0]['msg'])

    def test_second_night_and_second_run(self):
        arch.append_night(self.dir, [pn('A1MD1BBS')], DAY, 24)
        arch.append_night(self.dir, [pn('A2MD1BBS')], DAY.replace(day=30), 24)
        path = arch.append_night(self.dir, [pn('A3MD1BBS')], DAY.replace(day=30), 24)
        with zipfile.ZipFile(path) as z:
            self.assertEqual(sorted(z.namelist()), ['bbs_2026-12-29.txt', 'bbs_2026-12-30.txt'])
        mails, _err = _parse(self._member(path, '2026-12-30'))
        self.assertEqual([m['bid'] for m in mails], ['A2MD1BBS', 'A3MD1BBS'])

    def test_no_space_writes_nothing(self):
        Usage = namedtuple('Usage', 'total used free')
        with mock.patch.object(arch.shutil, 'disk_usage', return_value=Usage(10, 10, 10)):
            self.assertIsNone(arch.append_night(self.dir, [pn('A1MD1BBS')], DAY, 24))
        self.assertEqual(os.listdir(self.dir), [])

    def test_nothing_to_do_and_symlink(self):
        self.assertIsNone(arch.append_night(self.dir, [], DAY, 24))
        if os.name == 'posix':
            os.makedirs(self.dir, exist_ok=True)
            target = os.path.join(self.base, 'elsewhere.zip')
            open(target, 'wb').close()
            os.symlink(target, arch.archive_path(self.dir, DAY))
            self.assertIsNone(arch.append_night(self.dir, [pn('A1MD1BBS')], DAY, 24))
            self.assertEqual(os.path.getsize(target), 0)

    def test_prune_keeps_the_newest(self):
        for month in range(1, 6):
            arch.append_night(self.dir, [pn(f'A{month}MD1BBS')], datetime(2026, month, 1), 3)
        self.assertEqual(sorted(os.listdir(self.dir)), ['bbs_2026-03.zip', 'bbs_2026-04.zip', 'bbs_2026-05.zip'])


if __name__ == '__main__':
    unittest.main()
