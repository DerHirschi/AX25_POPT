"""
CLEANUP>CORE-11: a broken box mail index.json became an empty list and was overwritten at the next write, the old
entries lost. Now it is set aside as index.json.bad-<time> with a WARNING; if that fails the box is not written.
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core.boxmail import store as st
from core.boxmail.formats import ListRow
from tests.log_assert import assert_no_logs

ROW = ListRow(7, 'B', 100, 'ALL', 'DEU', 'MD2ABC', '1222/1800', 'Hello')


class TestBrokenIndex(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = os.path.join(self.tmp, 'MD1BBS')
        os.makedirs(os.path.join(self.box, 'msg'))
        self.index = os.path.join(self.box, 'index.json')
        self.store = st.BoxMailStore(self.tmp, clock=lambda: 1766426400.0)

    def write_index(self, text):
        with open(self.index, 'w', encoding='utf-8') as f:
            f.write(text)

    def bad_files(self):
        return sorted(n for n in os.listdir(self.box) if n.startswith('index.json.bad-'))

    def test_missing_index_is_quiet(self):
        os.rmdir(os.path.join(self.box, 'msg'))
        with assert_no_logs(self, st.logger, 'WARNING'):
            self.assertEqual(self.store.rows('MD1BBS'), {})

    def test_broken_json_set_aside_and_kept(self):
        self.write_index('{"version": 1, "rows": {"1": {"title": "old"')       # cut off
        with self.assertLogs(st.logger, 'WARNING') as cm:
            self.assertEqual(self.store.rows('MD1BBS'), {})
        self.assertIn('set aside as index.json.bad-', cm.output[0])
        bad = self.bad_files()
        self.assertEqual(len(bad), 1)
        with open(os.path.join(self.box, bad[0]), encoding='utf-8') as f:
            self.assertIn('"old"', f.read())                                    # old entries kept
        self.store.merge_rows('MD1BBS', [ROW])                                 # next write: new index
        with open(self.index, encoding='utf-8') as f:
            self.assertIn('7', json.load(f)['rows'])
        self.assertEqual(self.bad_files(), bad)

    def test_wrong_shape_and_bad_encoding(self):
        for raw in ('[1, 2]', b'\xff\xfe\x00garbage'):
            with self.subTest(raw=raw):
                st_ = st.BoxMailStore(self.tmp, clock=lambda: 1766426400.0 + len(raw))
                if isinstance(raw, bytes):
                    with open(self.index, 'wb') as f:
                        f.write(raw)
                else:
                    self.write_index(raw)
                with self.assertLogs(st.logger, 'WARNING'):
                    self.assertEqual(st_.rows('MD1BBS'), {})
                self.assertFalse(os.path.exists(self.index))

    def test_not_movable_box_is_not_written(self):
        self.write_index('not json')
        with mock.patch.object(st.os, 'replace', side_effect=PermissionError('ro')):
            with self.assertLogs(st.logger, 'WARNING') as cm:
                self.assertEqual(self.store.rows('MD1BBS'), {})
        self.assertIn('not written until it is fixed', cm.output[0])
        self.store.merge_rows('MD1BBS', [ROW])
        with open(self.index, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'not json')                              # untouched
        self.assertEqual(self.bad_files(), [])

    def test_good_index_unchanged(self):
        self.store.merge_rows('MD1BBS', [ROW])
        fresh = st.BoxMailStore(self.tmp)
        with assert_no_logs(self, st.logger, 'WARNING'):
            self.assertEqual(fresh.rows('MD1BBS')[7]['title'], 'Hello')


if __name__ == '__main__':
    unittest.main()
