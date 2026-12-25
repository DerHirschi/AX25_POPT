"""Local system PN from any thread (BBS.queue_system_pn, notify target PR-Mail, DEV-Plan-Headless R31).
Queued in the caller's thread, written by main_cron, stored on this box only (no forward, no redirect to the
home BBS of the call), bounded queue. Invented calls only (MD1BBS, MD3USR)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import threading
import unittest
from unittest import mock

from bbs.bbs_main import BBS


def make_bbs():
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'BBS-Test: '
    bbs._sys_pn_q = []
    bbs._sys_pn_lock = threading.Lock()
    bbs._pms_cfg = {'user': 'MD1BBS'}
    bbs._own_bbs_address = 'MD1BBS.#TEST.DEU.EU'
    bbs.new_msg = mock.MagicMock(side_effect=lambda m: 40 + len(bbs.new_msg.call_args_list))
    bbs._db = mock.MagicMock()
    bbs._db.bbs_get_msg_fm_outTab_by_mid.side_effect = lambda mid: ('row', mid)
    bbs.add_local_msg_to_fwd_by_id = mock.MagicMock()
    bbs._check_redir_hbbs = mock.MagicMock()
    bbs.send_user_pn = mock.MagicMock()
    return bbs


class TestSystemPn(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        def header(row, addr, *_bid):
            return {'mid': row[1], 'addr': addr, 'bid_mid': f'{row[1]}_MD1BBS'}     # the real one always sets a BID
        p = mock.patch('bbs.bbs_main.build_msg_header', side_effect=header)
        self.header = p.start()
        self.addCleanup(p.stop)

    def test_queued_in_the_thread_written_by_cron(self):
        bbs = make_bbs()
        results = []
        t = threading.Thread(target=lambda: results.append(bbs.queue_system_pn('md3usr-7', 'PoPT: Port 1 down', 'a\nb')))
        t.start()
        t.join()
        self.assertEqual(results, [True])
        bbs.new_msg.assert_not_called()                                  # nothing written in the caller's thread
        bbs._sys_pn_task()
        msg = bbs.new_msg.call_args[0][0]
        self.assertEqual((msg['message_type'], msg['receiver'], msg['recipient_bbs']), ('P', 'MD3USR', ''))
        self.assertEqual((msg['sender'], msg['subject']), ('MD1BBS', 'PoPT: Port 1 down'))
        from test_bbs_submit import footered
        footered(self, msg['msg'], b'a\rb', auto=True)          # PRIO 90: a system PN, kind auto
        bbs._db.bbs_insert_msg_fm_fwd.assert_called_once_with(msg_struc={'mid': 41, 'addr': 'MD1BBS.#TEST.DEU.EU',
                                                                                   'bid_mid': '41_MD1BBS'})
        self.assertEqual(bbs._sys_pn_q, [])

    def test_local_only_no_forward_no_redirect(self):
        bbs = make_bbs()
        bbs.queue_system_pn('MD3USR', 'PoPT: x', 'y')
        bbs._sys_pn_task()
        bbs.add_local_msg_to_fwd_by_id.assert_not_called()
        bbs._check_redir_hbbs.assert_not_called()
        bbs.send_user_pn.assert_not_called()
        bbs._db.bbs_insert_local_msg_to_fwd.assert_not_called()
        bbs._db.bbs_insert_msg_to_fwd.assert_not_called()

    def test_queue_is_bounded(self):
        bbs = make_bbs()
        ok = [bbs.queue_system_pn('MD3USR', f'PoPT: {n}', 'x') for n in range(BBS.SYS_PN_Q_MAX + 5)]
        self.assertEqual(ok.count(True), BBS.SYS_PN_Q_MAX)
        self.assertEqual(ok[-5:], [False] * 5)
        bbs._sys_pn_task()
        self.assertEqual(bbs._db.bbs_insert_msg_fm_fwd.call_count, BBS.SYS_PN_Q_MAX)
        self.assertTrue(bbs.queue_system_pn('MD3USR', 'PoPT: again', 'x'), 'room again after the cron')

    def test_invalid_call_is_refused(self):
        bbs = make_bbs()
        for call in ('', None, 'MD3 USR', 'MD3USR\r/EX', 'MD3USR@MD1BBS', 'X' * 10):
            self.assertFalse(bbs.queue_system_pn(call, 'PoPT: x', 'y'), call)
        self.assertEqual(bbs._sys_pn_q, [])

    def test_subject_cut_to_79(self):
        bbs = make_bbs()
        bbs.queue_system_pn('MD3USR', 'S' * 120, 'y')
        bbs._sys_pn_task()
        self.assertEqual(len(bbs.new_msg.call_args[0][0]['subject']), 79)

    def test_write_error_does_not_stop_the_rest(self):
        bbs = make_bbs()
        bbs._db.bbs_insert_msg_fm_fwd.side_effect = [RuntimeError('db locked'), None]
        bbs.queue_system_pn('MD3USR', 'PoPT: 1', 'x')
        bbs.queue_system_pn('MD3USR', 'PoPT: 2', 'x')
        logging.disable(logging.NOTSET)
        with self.assertLogs('BBS', 'ERROR') as logs:
            bbs._sys_pn_task()                                         # never raises into main_cron
        self.assertIn('db locked', logs.output[0])
        self.assertEqual(bbs._db.bbs_insert_msg_fm_fwd.call_count, 2)

    def test_never_raises_and_old_objects(self):
        bbs = BBS.__new__(BBS)
        bbs._logTag = ''
        bbs._sys_pn_task()                                              # no queue attribute: nothing happens
        self.assertFalse(bbs.queue_system_pn('MD3USR', 'PoPT: x', 'y'))  # no lock: False, no exception


if __name__ == '__main__':
    unittest.main()
