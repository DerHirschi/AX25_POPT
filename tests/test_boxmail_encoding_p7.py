"""Box mail index in UTF-8 on every platform (Lücken-Audit R42 Teil 3, P7; KOORDINATION>GUI-2-7).

On Windows a text-mode write used the code page (cp1252): an umlaut in a subject made index.json unreadable as
UTF-8 after a restart and the list was lost (and overwritten by the next one). Now the index is written as UTF-8
bytes; an index an older PoPT wrote in cp1252 is read in that code page instead of being thrown away."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from cfg import cfg_fnc
from core.boxmail import store as st
from core.boxmail.formats import ListRow

TITLE = 'Grüße aus Köln – 73 €'


def _row(nr, title=TITLE):
    return ListRow(nr, 'PN', 1234, 'MD1USR', 'MD1BBS', 'MD2ABC', '22.12.26', title)


def _windows_fdopen(real):
    """ os.fdopen as on Windows with Python 3.8: text mode writes the code page cp1252 """
    def fdopen(fd, mode='r', *args, **kwargs):
        if 'b' not in mode:
            kwargs.setdefault('encoding', 'cp1252')
        return real(fd, mode, *args, **kwargs)
    return fdopen


class TestBoxMailIndexUtf8(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = os.path.join(self.dir, 'boxmail')
        self.index = os.path.join(self.root, 'MD1BBS', 'index.json')

    def _as_windows(self):
        """ Windows simulated: platform, no fcntl, text files in cp1252 """
        for patch in (mock.patch.object(sys, 'platform', 'win32'),
                      mock.patch.dict(sys.modules, {'fcntl': None}),
                      mock.patch.object(cfg_fnc.os, 'fdopen', _windows_fdopen(os.fdopen))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_umlaut_subject_survives_a_restart_on_windows(self):
        self._as_windows()
        store = st.BoxMailStore(self.root, clock=lambda: 1_700_000_000)
        self.assertEqual(store.merge_rows('MD1BBS', [_row(11), _row(12, 'plain')]), 2)
        with open(self.index, 'rb') as f:
            raw = f.read()
        self.assertEqual(json.loads(raw.decode('utf-8'))['rows']['11']['title'], TITLE)    # UTF-8 on disk
        again = st.BoxMailStore(self.root)
        self.assertEqual(sorted(again.rows('MD1BBS')), [11, 12])
        self.assertEqual(again.rows('MD1BBS')[11]['title'], TITLE)

    def test_counter_check_cp1252_index_is_no_utf8(self):
        """ Gegenprobe: an index as Windows wrote it in text mode before P7 (cp1252 bytes) is no UTF-8 - this is
        what lost the list. The bytes are made explicitly: since P9 write_file_atomic writes text as UTF-8 itself,
        and a Python in UTF-8 mode would not show it either (KOORDINATION>GUI-2-10) """
        raw = json.dumps({'t': TITLE}, ensure_ascii=False).encode('cp1252')
        self.assertRaises(UnicodeDecodeError, raw.decode, 'utf-8')
        self.assertEqual(json.loads(st._read_text_bytes(raw))['t'], TITLE)       # read back by the fallback

    def test_old_cp1252_index_is_read_not_thrown_away(self):
        os.makedirs(os.path.dirname(self.index))
        data = {'version': st.INDEX_VERSION,
                'rows': {'11': {'flag': 'PN', 'size': 1234, 'to': 'MD1USR', 'at': 'MD1BBS', 'frm': 'MD2ABC',
                                'date': '22.12.26', 'title': TITLE, 'seen': 1, 'stored': False,
                                'complete': False}}}
        with open(self.index, 'wb') as f:
            f.write(json.dumps(data, ensure_ascii=False).encode('cp1252'))
        store = st.BoxMailStore(self.root, clock=lambda: 1_700_000_000)
        with self.assertLogs(st.logger, 'WARNING'):
            rows = store.rows('MD1BBS')
        self.assertEqual(rows[11]['title'], TITLE)
        store.merge_rows('MD1BBS', [_row(12, 'Änderung')])        # the next write: both rows, in UTF-8
        with open(self.index, 'rb') as f:
            stored = json.loads(f.read().decode('utf-8'))['rows']
        self.assertEqual((stored['11']['title'], stored['12']['title']), (TITLE, 'Änderung'))


if __name__ == '__main__':
    unittest.main()
