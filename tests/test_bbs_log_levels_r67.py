""" R67 log levels (KOORDINATION go): a user's input is no ERROR (A1 refused text, A2 PN without route), a bulletin no
    BL partner takes (A3) gives one throttled WARNING per SB and the sysop PN once per distributor and day, over a
    restart. Invented calls only. """
import cli  # noqa: F401  (import order)
import logging
import os
import shutil
import tempfile
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from bbs import bbs_bl_no_route as nr
from cfg import log_helpers
from tests.log_assert import assert_no_logs
from tests.test_bbs_guest_send import _box, _write, _cmd


def _fresh_throttle(test):
    patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60))
    patcher.start()
    test.addCleanup(patcher.stop)


class TestA1RefusedText(unittest.TestCase):
    def _send(self, key):
        c, bbs, _sent = _box(guest=False, passed=True)
        bbs.submit_prepared.return_value = dict(ok=False, mid=None, bid='', fwd_bbs=[], queued=False,
                                                text_key=key, args=(), size=0, no_route=False)
        _cmd(c, '_cmd_box_sp', 'MD4ABC')
        with self.assertLogs(level='DEBUG') as cm:
            logging.getLogger('BBS').info('mark')
            _write(c)
        return [r for r in cm.records if '_s8' in r.getMessage()]

    def test_user_input_one_warning(self):
        lines = self._send('bbs_err_no_subject')
        self.assertEqual([r.levelno for r in lines], [logging.WARNING], [r.getMessage() for r in lines])

    def test_box_fault_one_error(self):
        lines = self._send('bbs_err_store')
        self.assertEqual([r.levelno for r in lines], [logging.ERROR])

    def test_no_route_bulletin_no_line_here(self):
        c, bbs, _sent = _box(guest=False, passed=True)
        bbs.submit_prepared.return_value = dict(ok=False, mid=9, bid='', fwd_bbs=[], queued=False,
                                                text_key='bbs_err_fwd', args=(), size=0, no_route=True)
        _cmd(c, '_cmd_box_sp', 'MD4ABC')
        with assert_no_logs(self, 'BBS', logging.WARNING):
            _write(c)


class TestA2PnNoRoute(unittest.TestCase):
    def test_warning_not_error(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._own_bbs_address = 'MD1BBS.#TST.DEU.EU'
        b._check_cc_tab = mock.Mock()
        b._is_fwd_local = mock.Mock(return_value=False)
        b._get_fwd_bbs_pn = mock.Mock(return_value='')
        b.send_sysop_msg = mock.Mock()
        raw = (7, 'A7MD3BBS', 'MD3USR', 'MD3BBS.#TST.DEU.EU', 'MD5USR', 'MD9XXX.#TST.DEU.EU', 4, 'Betreff', b'',
               b'text', '', '2026-12-26 10:00:00', '2026-12-26 10:00:00', 0, 'E', 'P')
        with mock.patch('bbs.bbs_main.build_msg_header', side_effect=lambda m, a: m):
            with self.assertLogs('BBS', logging.WARNING) as cm:
                b._fwd_check_one(raw, 'T: ')
        # assertLogs takes the handlers: the levels are checked on its records, not with an outer assert_no_logs
        self.assertEqual([r.levelno for r in cm.records if 'No BBS to FWD - PN' in r.getMessage()], [logging.WARNING])
        self.assertFalse([r for r in cm.records if r.levelno >= logging.ERROR], cm.output)
        b.send_sysop_msg.assert_called_once()


class TestA3BulletinNoPartner(unittest.TestCase):
    def setUp(self):
        _fresh_throttle(self)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def box(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b.send_sysop_msg = mock.Mock()
        b._bl_no_route_notes = nr.NoRouteNotes(self.tmp)
        return b

    def sb(self, b, mid, dist='EU', topic='ALL'):
        b._bl_no_route('T: ', mid, {'recipient_bbs': dist, 'receiver': topic})

    def test_two_sb_same_day_one_pn_one_warning(self):
        b = self.box()
        with self.assertLogs('BBS', logging.WARNING) as cm:
            self.sb(b, 1)
            self.sb(b, 2)
        self.assertFalse([r for r in cm.records if r.levelno >= logging.ERROR], cm.output)
        self.assertEqual(b.send_sysop_msg.call_count, 1)
        self.assertEqual(len(cm.output), 1, cm.output)       # throttled per distributor
        self.assertTrue(b._was_bl_no_route(1) and b._was_bl_no_route(2))
        self.sb(b, 3, dist='DL')                              # another distributor: its own PN
        self.assertEqual(b.send_sysop_msg.call_count, 2)

    def test_remembered_over_a_restart_and_next_day_again(self):
        self.sb(self.box(), 1)
        b2 = self.box()                                       # new run: notes read from the file
        self.sb(b2, 2)
        b2.send_sysop_msg.assert_not_called()
        notes = nr.NoRouteNotes(self.tmp)
        self.assertTrue(notes.first_today('EU', now=4102444800))     # another day
        self.assertTrue(os.path.exists(os.path.join(self.tmp, nr.NOTES_FILE)))

    def test_broken_file_starts_empty(self):
        with open(os.path.join(self.tmp, nr.NOTES_FILE), 'w') as f:
            f.write('{kaputt')
        with self.assertLogs('BBS', logging.WARNING):
            self.assertTrue(nr.NoRouteNotes(self.tmp).first_today('EU'))

    def test_limit(self):
        notes = nr.NoRouteNotes(self.tmp)
        with mock.patch.object(nr, 'NOTES_MAX', 3):
            for i in range(5):
                notes.first_today(f'D{i}', now=1798000000 + i * 86400)
        self.assertEqual(sorted(k for k in notes._days if k != '#count'), ['D2', 'D3', 'D4'])   # H1: day count

    def test_distributor_key(self):
        self.assertEqual(nr.distributor({'recipient_bbs': 'eu', 'receiver': 'ALL'}), 'EU')
        self.assertEqual(nr.distributor({'recipient_bbs': '', 'receiver': 'wx'}), 'WX')

    def test_submit_gives_no_error_and_the_old_answer(self):
        b = self.box()
        b._submit_res = BBS._submit_res
        b.new_own_msg = mock.Mock(return_value=9)
        b.add_cli_msg_to_fwd_by_id = lambda mid: (self.sb(b, mid), None)[1]
        with mock.patch('bbs.bbs_main.submit.check_text', return_value=('S', b'x', '', ())):
            with assert_no_logs(self, 'BBS', logging.ERROR):
                res = b.submit_prepared({'subject': 'S', 'msg': b'x', 'message_type': 'B'})
        self.assertEqual((res['ok'], res['text_key'], res['no_route']), (False, 'bbs_err_fwd', True))


if __name__ == '__main__':
    unittest.main()
