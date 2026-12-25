""" Box mail list against hostile input (security hunt r42, SECURITY>GUI-20): any connected station can send a
'list'. No quadratic regex, no endless buffer, short stored fields without control characters, private files,
a limited number of box folders, and only boxes we connected to (no Tk). """
import json
import os
import shutil
import stat
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.boxmail import formats as fm
from core.boxmail import store as st
from core.boxmail.observer import BoxMailObserver, MAX_REST
from core.boxmail import hub          # R62b: the hub moved from gui/boxmail/hook into the core

POPT = fm.FORMATS['popt']
RULE = "===== ==== ====== ====== ====== ====== ====/==== ======"


def fast(test, fnc, *args, limit=0.2):
    t0 = time.perf_counter()
    result = fnc(*args)
    test.assertLess(time.perf_counter() - t0, limit)
    return result


class TestNoSlowPatterns(unittest.TestCase):
    def test_many_at_signs(self):
        """ was 2.4 s for 8000 '@' in the Tk thread """
        self.assertIsNone(fast(self, POPT.parse_row, '1 B 1 ' + '@' * 8000))
        self.assertIsNone(fast(self, POPT.parse_row, '1 B 1 ' + '@' * 240))       # under the length limit
        self.assertIsNone(fast(self, fm.parse_loose, '1 B 1 ' + '@ ' * 4000))

    def test_end_marker_with_many_hashes(self):
        self.assertIsNone(fast(self, POPT.read_end, '--- ' + '#1 ' * 8000))
        self.assertIsNone(fast(self, POPT.read_end, '--- ' + '#1 ' * 80))
        self.assertEqual(POPT.read_end('--- Ende #12 von MD1BBS BID:12_MD1BBS ---'), 12)

    def test_normal_row_still_read(self):
        row = POPT.parse_row('12    PN   1530   MD1USR@MD1BBS MD2ABC 1221/2315 Test personal')
        self.assertEqual((row.nr, row.to, row.at, row.frm, row.title), (12, 'MD1USR', 'MD1BBS', 'MD2ABC',
                                                                         'Test personal'))


class TestFields(unittest.TestCase):
    def test_title_cut_and_control_characters_removed(self):
        row = POPT.parse_row('12    PN   1530   MD1USR@MD1BBS MD2ABC 1221/2315 ' + 'A‮B\x1b[2J' + 'x' * 200)
        self.assertEqual(row.title[:6], 'AB[2Jx')
        self.assertEqual(len(row.title), fm.MAX_TITLE)

    def test_loose_fields_cut(self):
        row = fm.parse_loose('5 MD1USR @MD1BBS 21.12. ' + 'Titel‮ ' * 30)
        self.assertLessEqual(len(row.title), fm.MAX_TITLE)
        self.assertLessEqual(len(row.raw), fm.MAX_RAW)
        self.assertNotIn('‮', row.raw)


class TestObserverRest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = st.BoxMailStore(os.path.join(self.dir, 'MD1USR', 'boxmail'))
        self.obs = BoxMailObserver(lambda own: self.store)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_text_without_line_end_is_bounded(self):
        """ was ~3 s CPU per MB, rising quadratically, and unbounded memory """
        t0 = time.perf_counter()
        for _ in range(500):
            self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', 'x' * 2000)
        self.assertLess(time.perf_counter() - t0, 2.0)
        self.assertLessEqual(len(self.obs._chans[1].rest), MAX_REST)

    def test_long_line_ends_a_list(self):
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', RULE + '\r' + '12    PN   1530   MD1USR@MD1BBS MD2ABC 1221/2315 T\r')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', 'y' * (MAX_REST + 1))
        self.assertEqual(sorted(self.store.rows('MD1BBS')), [12])

    def test_long_line_in_a_mail_is_kept(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 7\r')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', 'z' * (MAX_REST + 10))
        self.assertEqual(self.obs._chans[1].read_lines, ['z' * (MAX_REST + 10)])


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.root = os.path.join(self.dir, 'MD1USR', 'boxmail')
        self.store = st.BoxMailStore(self.root)
        self.umask = os.umask(0o002)

    def tearDown(self):
        os.umask(self.umask)
        shutil.rmtree(self.dir, ignore_errors=True)

    def mode(self, *parts):
        return stat.S_IMODE(os.stat(os.path.join(self.root, *parts)).st_mode)

    @unittest.skipIf(os.name == 'nt', 'POSIX modes')
    def test_private_files(self):
        """ P mails were 0664 / 0775 with umask 002 (like B-0481) """
        self.store.save_msg('MD1BBS', 3, 'private text', True)
        self.assertEqual(self.mode(), 0o700)
        self.assertEqual(self.mode('MD1BBS'), 0o700)
        self.assertEqual(self.mode('MD1BBS', 'msg'), 0o700)
        self.assertEqual(self.mode('MD1BBS', 'msg', '3.txt'), 0o600)
        self.assertEqual(self.mode('MD1BBS', 'index.json'), 0o600)

    def test_box_folders_limited(self):
        row = [fm.ListRow(1, 'B', 1, 'ALL', 'EU', 'MD1A', '0101/0000', 't')]
        with mock.patch.object(st, 'MAX_BOXES', 3):
            for i, box in enumerate(('MD1BXA', 'MD1BXB', 'MD1BXC', 'MD1BXD')):
                self.store.merge_rows(box, row)
                os.utime(os.path.join(self.root, box, 'index.json'), (1000 + i, 1000 + i))
        self.assertEqual(self.store.boxes(), ['MD1BXB', 'MD1BXC', 'MD1BXD'])

    def test_boxes_with_stored_mails_are_never_deleted(self):
        """ SECURITY>GUI-21 S1: all boxes keep mails -> a new box gets no folder, nothing is deleted """
        row = [fm.ListRow(1, 'B', 1, 'ALL', 'EU', 'MD1A', '0101/0000', 't')]
        boxes = ['MD1BX' + c for c in 'ABC']
        with mock.patch.object(st, 'MAX_BOXES', 3), self.assertLogs(st.logger, 'WARNING'):
            for box in boxes:
                self.assertTrue(self.store.save_msg(box, 1, 'mail', True))
            self.store.merge_rows('MD1BAD', row)
            self.assertFalse(self.store.save_msg('MD1BAD', 2, 'x', True))
        self.assertEqual(self.store.boxes(), boxes)
        for box in boxes:
            self.assertEqual(self.store.read_msg(box, 1), 'mail')
        self.assertIn(1, self.store.rows('MD1BAD'))             # the list only in memory

    def test_unstored_box_is_known_until_there_is_room(self):
        """ gap audit R42 L30: the view asks the store; before, only a throttled WARNING said it """
        row = [fm.ListRow(1, 'B', 1, 'ALL', 'EU', 'MD1A', '0101/0000', 't')]
        with mock.patch.object(st, 'MAX_BOXES', 2), self.assertLogs(st.logger, 'WARNING'):
            for box in ('MD1BXA', 'MD1BXB'):
                self.store.save_msg(box, 1, 'mail', True)
            self.store.merge_rows('MD1BAD', row)
            self.assertTrue(self.store.is_unstored('md1bad'))
            self.assertFalse(self.store.is_unstored('MD1BXA'))
            self.store.delete_msg('MD1BXB', 1)                  # room again: the next write stores it
            self.store.merge_rows('MD1BAD', row)
            self.assertFalse(self.store.is_unstored('MD1BAD'))
        self.assertIn('MD1BAD', self.store.boxes())

    def test_a_box_without_mails_makes_room(self):
        row = [fm.ListRow(1, 'B', 1, 'ALL', 'EU', 'MD1A', '0101/0000', 't')]
        with mock.patch.object(st, 'MAX_BOXES', 3):
            self.store.save_msg('MD1BXA', 1, 'mail', True)
            self.store.merge_rows('MD1BXB', row)
            self.store.save_msg('MD1BXC', 1, 'mail', True)
            self.store.merge_rows('MD1BXD', row)
        self.assertEqual(self.store.boxes(), ['MD1BXA', 'MD1BXC', 'MD1BXD'])

    def test_index_with_superscript_digit(self):
        """ '²'.isdigit() is True, int('²') raises: the whole index was lost """
        os.makedirs(os.path.join(self.root, 'MD1BBS'))
        with open(os.path.join(self.root, 'MD1BBS', 'index.json'), 'w', encoding='utf-8') as f:
            json.dump({'version': 1, 'rows': {'²': {}, '4': {'title': 'ok'}}}, f)
        self.assertEqual(list(self.store.rows('MD1BBS')), [4])


class TestOnlyOutgoing(unittest.TestCase):
    def test_incoming_connection_is_no_box(self):
        seen = []
        incoming = NS(my_call_str='MD1USR', to_call_str='MD1BAD', ch_index=1, user_db_ent=None, is_incoming_conn=True)
        real = hub.BoxMailHub(enabled=lambda: True)
        real.observer = NS(feed_rx=lambda *a: seen.append(a), feed_tx=lambda *a: seen.append(a), changes=0,
                           last_box=('', ''))
        real.feed(incoming, 'RX', b'list\r')
        real._drain()
        self.assertEqual(seen, [])
        outgoing = NS(my_call_str='MD1USR', to_call_str='MD1BBS', ch_index=1, user_db_ent=None,
                      is_incoming_conn=False)
        real.feed(outgoing, 'RX', b'list\r')
        real._drain()
        self.assertEqual(len(seen), 1)

    def test_unknown_direction_is_not_observed(self):
        """ SECURITY>GUI-21 NIT: an error reading the flag means 'not observed' (fail closed) """
        def broken():
            raise RuntimeError('gone')
        self.assertTrue(hub._incoming(NS(is_incoming_conn=broken)))
        self.assertFalse(hub._incoming(NS()))                  # no flag at all: an outgoing link as before


if __name__ == '__main__':
    unittest.main()
