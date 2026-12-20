import cli  # noqa: F401  (import order: avoids circular imports)
"""
R18 P4-M1 (decision KOORDINATION>PRP-27): a 'File' beacon reads only from data/beacon/ (text_filename
relative to it). '..', absolute paths and symlinks out are refused (log). Older local configs: a path
into the data folder is still read with one warning per start, except the names FILE_DOWNLOAD never
hands out (user DB, configs, keys).
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from schedule.tasks import BeaconTask as bt


def _write(path, text):
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


class BeaconFileTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        bt._warned.clear()
        _write(os.path.join('data', 'beacon', 'bake.txt'), 'Hallo Bake')
        _write(os.path.join('data', 'alt.txt'), 'Alte Bake')
        _write(os.path.join('data', 'UserDB.json'), '{"geheim": 1}')
        _write('aussen.txt', 'draussen')

    def _text(self, name):
        task = bt.BeaconTask(SimpleNamespace(), {'typ': 'File', 'text_filename': name})
        task._set_text_fm_file()
        return task._text

    def test_relative_to_beacon_dir(self):
        self.assertEqual(self._text('bake.txt'), 'Hallo Bake')
        self.assertEqual(self._text(os.path.abspath('data/beacon/bake.txt')), 'Hallo Bake')
        self.assertEqual(bt._warned, set())

    def test_dot_dot_and_outside_refused(self):
        with self.assertLogs(bt.logger, 'ERROR'):
            self.assertEqual(self._text('../UserDB.json'), '')
        for name in ('../../aussen.txt', os.path.abspath('aussen.txt'), '/etc/passwd',
                     'data/../aussen.txt'):
            self.assertEqual(self._text(name), '', name)

    def test_symlink_out_refused(self):
        os.symlink(os.path.abspath('aussen.txt'), os.path.join('data', 'beacon', 'link.txt'))
        self.assertEqual(self._text('link.txt'), '')
        os.symlink(os.path.abspath('data/UserDB.json'), os.path.join('data', 'beacon', 'db.txt'))
        self.assertEqual(self._text('db.txt'), '')

    def test_old_path_in_data_read_with_one_warning(self):
        with self.assertLogs(bt.logger, 'WARNING') as logs:
            self.assertEqual(self._text(os.path.abspath('data/alt.txt')), 'Alte Bake')
            self.assertEqual(self._text('data/alt.txt'), 'Alte Bake')      # relative to the program folder
        with mock.patch.object(bt.logger, 'warning') as warn:
            self._text(os.path.abspath('data/alt.txt'))                      # once per start
            warn.assert_not_called()
        self.assertTrue(any('move the file' in line for line in logs.output))

    def test_old_path_to_denied_names_refused(self):
        for name in (os.path.abspath('data/UserDB.json'), 'data/UserDB.json'):
            self.assertEqual(self._text(name), '', name)

    def test_beacon_dir_created(self):
        os.remove(os.path.join('data', 'beacon', 'bake.txt'))
        os.rmdir(os.path.join('data', 'beacon'))
        bt.BeaconTask(SimpleNamespace(), {'typ': 'File', 'text_filename': ''})
        self.assertTrue(os.path.isdir(os.path.join('data', 'beacon')))

    def test_resolve(self):
        path, problem = bt.resolve_beacon_file('neu.txt')                    # not there yet: no error
        self.assertIsNone(problem)
        self.assertTrue(path.endswith(os.path.join('data', 'beacon', 'neu.txt')))
        self.assertEqual(bt.resolve_beacon_file(''), (None, None))


if __name__ == '__main__':
    unittest.main()
