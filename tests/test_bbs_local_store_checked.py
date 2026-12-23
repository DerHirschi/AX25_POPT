"""CLEANUP>BBS-12: the local delivery checks what the DB says.

Before, add_local_msg_to_fwd_by_id / add_cli_msg_to_fwd_by_id ignored the result of storing a local mail or a
PN for forward and returned success: a local PN with a subject and an empty text (size 0, insert False) closed
the GUI as sent, and the mail was in no inbox. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main, bbs_fnc

MSG = dict(mid=11, bid_mid='', subject='S', sender='MD5USR', sender_bbs='MD2BBS', receiver='MD6USR',
           recipient_bbs='MD2BBS', message_type='P', msg=b'', header=b'', path='[]', flag='E')


class LocalStore(unittest.TestCase):

    def setUp(self):
        for p in (mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)

    def box(self, local=True, stored=False):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        box._new_own_bid = lambda _mid: '11_MD2BBS'
        box._db = mock.Mock()
        box._db.bbs_get_msg_fm_outTab_by_mid.return_value = dict(MSG)
        box._db.bbs_insert_msg_fm_fwd.return_value = stored
        box._db.bbs_insert_local_msg_to_fwd.return_value = stored
        box._check_cc_tab = mock.Mock()
        box._is_fwd_local = mock.Mock(return_value=local)
        box._check_redir_hbbs = lambda msg: msg
        box._get_fwd_bbs_pn = mock.Mock(return_value='MD3BBS')
        box._build_new_fwd_Q = mock.Mock()
        return box

    def test_local_not_stored_is_no_success(self):
        self.assertFalse(self.box(stored=False).add_local_msg_to_fwd_by_id(11))
        self.assertTrue(self.box(stored=True).add_local_msg_to_fwd_by_id(11))

    def test_pn_for_forward_not_stored_is_no_success(self):
        box = self.box(local=False, stored=False)
        self.assertFalse(box.add_local_msg_to_fwd_by_id(11))
        box._build_new_fwd_Q.assert_not_called()
        box = self.box(local=False, stored=True)
        self.assertTrue(box.add_local_msg_to_fwd_by_id(11))
        box._build_new_fwd_Q.assert_called_once()

    def test_fixed_partner_not_stored_is_no_success(self):
        self.assertFalse(self.box(local=False, stored=False).add_local_msg_to_fwd_by_id(11, fwd_bbs_call='MD3BBS'))
        self.assertTrue(self.box(local=False, stored=True).add_local_msg_to_fwd_by_id(11, fwd_bbs_call='MD3BBS'))

    def test_cli_local_not_stored(self):
        self.assertIsNone(self.box(stored=False).add_cli_msg_to_fwd_by_id(11))
        self.assertEqual(self.box(stored=True).add_cli_msg_to_fwd_by_id(11), ('11_MD2BBS', []))


class InMsgFwdCheck(LocalStore):
    """ SOLL: an incoming PN for forward whose out row is not made (mid 0/None) is no longer dropped silently """
    test_local_not_stored_is_no_success = test_pn_for_forward_not_stored_is_no_success = None
    test_fixed_partner_not_stored_is_no_success = test_cli_local_not_stored = None

    def run_task(self, mid):
        box = self.box(local=False)
        row = [7, '7_MD5BBS', 'MD5USR', 'MD5BBS.#AB.DEU.EU', 'MD6USR', 'MD3BBS.#AB.DEU.EU', 10, 'S', b'', b'x',
               '[]', '2026-12-22 10:00:00', '2026-12-22 09:00:00', '', '', 'P']
        box._db.bbs_get_msg_fwd_check.return_value = [row]
        box._db.bbs_insert_incoming_msg_to_fwd.return_value = mid
        box.send_sysop_msg = mock.Mock()
        with mock.patch.object(bbs_main, 'build_msg_header', side_effect=lambda msg, *a: msg):
            box._in_msg_fwd_check_task()
        return box

    def test_no_out_row(self):
        box = self.run_task(mid=0)
        box._db.bbs_insert_msg_to_fwd.assert_not_called()
        self.assertEqual(box.send_sysop_msg.call_args[0][0], 'FWD ERROR')
        bbs_main.BBS_LOG.error.assert_called()

    def test_out_row(self):
        box = self.run_task(mid=12)
        self.assertEqual(box._db.bbs_insert_msg_to_fwd.call_args[0][0]['mid'], 12)
        box.send_sysop_msg.assert_not_called()


class FwdQInsertFailed(InMsgFwdCheck):
    """ L8 (Lücken-Audit R42 T2): a PN or bulletin that does not get into the FWD-Q tells the sysop """
    test_no_out_row = test_out_row = None

    def run_typ(self, typ, mid=12, ok=()):
        box = self.box(local=False)
        row = [7, '7_MD5BBS', 'MD5USR', 'MD5BBS.#AB.DEU.EU', 'MD6USR', 'MD3BBS.#AB.DEU.EU', 10, 'S', b'', b'x',
               '[]', '2026-12-22 10:00:00', '2026-12-22 09:00:00', '', '', typ]
        box._db.bbs_get_msg_fwd_check.return_value = [row]
        box._db.bbs_insert_incoming_msg_to_fwd.return_value = mid
        box._db.bbs_insert_msg_to_fwd.side_effect = lambda m: m['fwd_bbs_call'] in ok
        box._get_fwd_bbs_bl = mock.Mock(return_value=['MD3BBS', 'MD4BBS'])
        box.send_sysop_msg = mock.Mock()
        with mock.patch.object(bbs_main, 'build_msg_header', side_effect=lambda msg, *a: msg):
            box._in_msg_fwd_check_task()
        return box

    def test_pn_not_in_fwd_q(self):
        box = self.run_typ('P')
        self.assertEqual(box.send_sysop_msg.call_args[0][0], 'FWD ERROR')
        self.assertIn('MD3BBS', box.send_sysop_msg.call_args[0][1])

    def test_bl_one_message_for_the_failed_partners(self):
        box = self.run_typ('B', ok=('MD3BBS',))
        box.send_sysop_msg.assert_called_once()
        text = box.send_sysop_msg.call_args[0][1]
        self.assertIn('MD4BBS', text)
        self.assertNotIn('MD3BBS', text)

    def test_bl_without_out_row(self):
        box = self.run_typ('B', mid=0)
        box._db.bbs_insert_msg_to_fwd.assert_not_called()
        self.assertEqual(box.send_sysop_msg.call_args[0][0], 'FWD ERROR')

    def test_all_queued_no_message(self):
        self.run_typ('P', ok=('MD3BBS',)).send_sysop_msg.assert_not_called()
        self.run_typ('B', ok=('MD3BBS', 'MD4BBS')).send_sysop_msg.assert_not_called()


if __name__ == '__main__':
    unittest.main()
