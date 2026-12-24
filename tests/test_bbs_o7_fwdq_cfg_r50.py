"""O7 (R50, TestBBS 118, KOORDINATION>BBS-88): 'Build FWD-Q> No BBS FWD-Q-CFG for <partner>' although the partner is
entered - its queue entry was missing (entered while the reinit waited, start). With 09d8d0e22 the sysop got a
wrong PN 'mails for removed partner'. Now a missing queue entry of an entered partner is created and the mail is
queued as usual; 'removed' only when no partner entry fits the call. Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from tests import test_bbs_gone_partner_r50 as gp


def full_task(fwd_id, bid, call):
    row = [''] * 16
    row[0], row[1], row[3], row[6], row[7], row[8], row[9] = fwd_id, bid, 'MD1HST', 'MD5XY', 'MD5BBS', 'MD5BBS', call
    row[10], row[12], row[13], row[14] = '10', 'P', 'F', '0'
    return tuple(row)


class TestEnteredPartner(unittest.TestCase):
    def run_build(self, b):
        with mock.patch.object(bbs_main, 'BBS_LOG') as log:
            b._build_new_fwd_Q_task()
        return log

    def box(self, entered):
        b = gp.box([])
        b._pms_cfg = {'bin_mode': False, 'user': 'MD1BBS'}
        b._fwd_cfg = {'MD9PBX': {'dest_call': 'MD9PBX', 'port_id': 0}} if entered else {}
        b._db.pms_get_active_fwd_q.return_value = [full_task('1_MD1BBS-MD9PBX', '1_MD1BBS', 'MD9PBX')]
        b._db.bbs_get_outMsg_by_BID.return_value = [('1_MD1BBS', 'Sub', b'Header\r', b'text\r')]
        return b

    def test_missing_queue_entry_created_no_error_no_pn(self):
        b = self.box(entered=True)
        log = self.run_build(b)
        log.error.assert_not_called()
        log.warning.assert_not_called()
        b.send_sysop_msg.assert_not_called()
        self.assertIn('1_MD1BBS', b._fwd_BBS_q['MD9PBX']['bbs_fwd_q'])          # the mail is queued

    def test_removed_partner_still_noted(self):
        b = self.box(entered=False)
        self.run_build(b)
        self.assertEqual(b.send_sysop_msg.call_args[1]['topic'], 'MAILS FOR REMOVED PARTNER MD9PBX')

    def test_other_key_of_an_entered_partner_is_no_removed_partner(self):
        b = self.box(entered=True)
        b._fwd_cfg = {'MD9PBX': {'dest_call': 'MD9PBX-1', 'port_id': 0}}
        b._db.pms_get_active_fwd_q.return_value = [full_task('1_MD1BBS-MD9PBX-1', '1_MD1BBS', 'MD9PBX-1')]
        log = self.run_build(b)
        b.send_sysop_msg.assert_not_called()
        log.error.assert_not_called()


if __name__ == '__main__':
    unittest.main()
