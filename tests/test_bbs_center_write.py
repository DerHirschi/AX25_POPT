"""PRIO 86 (GUI>BBS-53/54): write facade of the message center, bbs/bbs_center_write.BbsCenterWrite (re-exported
by bbs_center_facade). Fake BBS/DB; invented calls (MD<n>xxx)."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

from bbs import bbs_center_facade as cf
from bbs import bbs_center_write as cw
from tests.log_assert import assert_no_logs

OWN = ['MD1HST']


class FakeDB:
    def __init__(self):
        self.marks = {}
        self.new = {}
        self.out_flags = {}
        self.ins = {11: ('P', '11_MD2BBS'), 12: ('B', '12_MD2BBS')}

    def bbs_mark_set(self, bid, mark, on=True):
        assert mark.startswith('MC:'), mark
        if not on:
            self.marks.get(bid, set()).discard(mark)
            return True
        if bid not in {b for _t, b in self.ins.values()}:
            return False
        self.marks.setdefault(bid, set()).add(mark)
        return True

    def bbs_set_in_msg_new(self, bid, new):
        self.new[bid] = bool(new)
        return True

    def bbs_set_out_flag_by_MID(self, mid, flag):
        if flag not in ('E', 'VL'):
            return False
        self.out_flags[mid] = flag
        return True

    def bbs_web_in_get(self, msg_id, typ, to_call=None, exclude_flags=()):
        got = self.ins.get(msg_id)
        if not got or got[0] != typ:
            return None
        return (msg_id, got[1], 'MD2ABC', 'MD2BBS', 'MD1HST', 'MD1BBS', b's', 1, 't', 'r', 1, b'h', b'm')


def make(sv=None):
    db = FakeDB()
    sv = sv or {}
    hold, trash = MagicMock(), MagicMock()
    hold.apply.side_effect = lambda bids, action, by, via: list(bids)
    trash.apply.side_effect = lambda bids, action, by, via: list(bids)
    bbs = NS(get_db=lambda: db, get_hold=lambda: hold, get_mail_trash=lambda: trash,
             get_pms_cfg=lambda: {'user': 'MD1BBS', 'regio': '#HH.DEU.EU'},
             get_sv_msg_fm_BID=lambda mid: sv.get(mid, {}),
             new_msg=MagicMock(return_value=77), update_msg=MagicMock(return_value=True),
             del_sv_by_MID=MagicMock(), del_out_by_BID_list=MagicMock(), del_fwd_q_by_FWD_ID=MagicMock(),
             fwd_now=MagicMock(return_value=True),
             get_trash_msg_fm_BID=lambda mid, tag='IN': {'bid': f'{mid}_MD2BBS'} if tag == 'IN' else {})
    return cf.BbsCenterWrite(lambda: bbs, own_calls=lambda: list(OWN)), bbs, db, hold, trash


ROW = dict(from_call='MD1HST', to_call='md5xy', to_bbs='md5bbs.#by', typ='P', subject='Treffen', msg='a\nb')


class TestMarks(unittest.TestCase):
    def test_marks_only_with_prefix(self):
        face, _bbs, db, _h, _t = make()
        self.assertEqual(face.set_flag('11_MD2BBS', 'i', True), (True, ''))
        self.assertEqual(face.set_flag('11_MD2BBS', 'A', True), (True, ''))
        self.assertEqual(db.marks['11_MD2BBS'], {'MC:I', 'MC:A'})
        self.assertEqual(face.set_flag('11_MD2BBS', 'I', False), (True, ''))
        self.assertEqual(db.marks['11_MD2BBS'], {'MC:A'})
        for bad in ('PF_HEARD:MD7', 'R', ''):
            self.assertFalse(face.set_flag('11_MD2BBS', bad, True)[0], bad)
        self.assertEqual(face.set_flag('99_X', 'I', True), (False, 'mail not found'))

    def test_new_both_ways(self):
        face, _bbs, db, _h, _t = make()
        self.assertEqual(face.set_new('11_MD2BBS', True), (True, ''))
        self.assertTrue(db.new['11_MD2BBS'])
        face.set_new('11_MD2BBS', False)
        self.assertFalse(db.new['11_MD2BBS'])


class TestSave(unittest.TestCase):
    def test_draft_new(self):
        face, bbs, db, _h, _t = make()
        self.assertEqual(face.save_draft(ROW), (True, 77))
        struc = bbs.new_msg.call_args.args[0]
        self.assertEqual((struc['sender'], struc['sender_bbs'], struc['receiver'], struc['recipient_bbs']),
                         ('MD1HST', 'MD1BBS.#HH.DEU.EU', 'MD5XY', 'MD5BBS.#BY'))
        self.assertEqual(struc['msg'], b'a\rb')
        self.assertEqual(db.out_flags[77], 'E')

    def test_template_gets_vl(self):
        face, _bbs, db, _h, _t = make()
        self.assertEqual(face.save_template(ROW), (True, 77))
        self.assertEqual(db.out_flags[77], 'VL')

    def test_overwrite_only_own_draft_or_template(self):
        sv = {5: {'mid': 5, 'flag': 'VL', 'from_call': 'MD1HST-2'}, 6: {'mid': 6, 'flag': 'F', 'from_call': 'MD1HST'},
              7: {'mid': 7, 'flag': 'E', 'from_call': 'MD9OTH'}}
        face, bbs, _db, _h, _t = make(sv)
        self.assertEqual(face.save_draft(dict(ROW, mid=5)), (True, 5))
        self.assertEqual(bbs.update_msg.call_args.args[0]['mid'], 5)
        for mid in (6, 7, 8):
            self.assertEqual(face.save_draft(dict(ROW, mid=mid)), (False, 'not an own draft or template'), mid)
        bbs.new_msg.assert_not_called()

    def test_sender_must_be_own(self):
        face, bbs, _db, _h, _t = make()
        self.assertEqual(face.save_draft(dict(ROW, from_call='MD9OTH')), (False, 'sender is no own call'))
        self.assertFalse(face.save_draft(dict(ROW, typ='X'))[0])
        self.assertFalse(face.save_draft(dict(ROW, to_call=''))[0])
        bbs.new_msg.assert_not_called()


class TestDelete(unittest.TestCase):
    def test_incoming_to_the_trash(self):
        face, _bbs, _db, _h, trash = make()
        self.assertEqual(face.delete('pms_in', [11, 12, 99]), (True, ''))
        bids, action, by, via = trash.apply.call_args.args
        self.assertEqual((bids, action, by, via), (['11_MD2BBS', '12_MD2BBS'], 'trash', 'MD1HST', 'GUI'))

    def test_own_mails_and_drafts(self):
        sv = {1: {'mid': 1, 'flag': 'E', 'from_call': 'MD1HST', 'bid': ''},
              2: {'mid': 2, 'flag': 'S+', 'from_call': 'MD1HST', 'bid': '2_MD1BBS'},
              3: {'mid': 3, 'flag': 'S+', 'from_call': 'MD9OTH', 'bid': '3_MD1BBS'}}
        face, bbs, _db, _h, _t = make(sv)
        self.assertEqual(face.delete('drafts', [1, 2]), (True, ''))
        bbs.del_sv_by_MID.assert_called_once_with(1)            # 2 is no draft
        self.assertEqual(face.delete('sent', [1, 2, 3]), (True, ''))
        bbs.del_out_by_BID_list.assert_called_once_with(['2_MD1BBS'])    # 1 is a draft, 3 foreign
        self.assertEqual(face.delete('sent', [3]), (False, 'no own mail'))

    def test_hold_discard_and_limits(self):
        face, _bbs, _db, hold, _t = make()
        self.assertEqual(face.delete('hold', ['H1']), (True, ''))
        self.assertEqual(hold.apply.call_args.args[1:], ('discard', 'MD1HST', 'GUI'))
        self.assertEqual(face.delete('pms_in', list(range(1, 52))), (False, 'at most 50 mails at once'))
        self.assertEqual(face.delete('fwd_q', [1]), (False, 'not in this folder'))
        self.assertEqual(face.delete('trash', [1]), (False, 'not in this folder'))

    def test_restore(self):
        face, _bbs, _db, _h, trash = make()
        self.assertEqual(face.restore([(7, 'IN')]), (True, ''))
        self.assertEqual(trash.apply.call_args.args[:2], (['7_MD2BBS'], 'untrash'))
        self.assertEqual(face.restore([(7, 'OUT')]), (False, 'own mails cannot be restored'))

    def test_restore_expired_a7(self):
        face, bbs, _db, _h, trash = make()
        flags = {7: 'DL', 8: 'X'}
        bbs.get_trash_msg_fm_BID = lambda mid, tag='IN': {'bid': f'{mid}_MD2BBS', 'flag': flags[mid]}
        bbs.housekeeping_restore = MagicMock(return_value=[8])
        self.assertEqual(face.restore([(7, 'IN'), (8, 'IN')]), (True, ''))
        self.assertEqual(bbs.housekeeping_restore.call_args.args[0], [8])       # X: never through the trash log
        self.assertEqual(trash.apply.call_args.args[:2], (['7_MD2BBS'], 'untrash'))
        trash.apply.reset_mock()
        bbs.housekeeping_restore.return_value = []
        self.assertEqual(face.restore([(8, 'IN')]), (False, 'nothing restored (not put there by the trash)'))
        trash.apply.assert_not_called()


class TestHoldQueueForward(unittest.TestCase):
    def test_release_dequeue_send_now(self):
        face, bbs, _db, hold, _t = make()
        self.assertEqual(face.release(['H1', 'H1']), (True, ''))
        self.assertEqual(hold.apply.call_args.args[:2], (['H1'], 'release'))
        self.assertEqual(face.dequeue(['B1-MD2BBS']), (True, ''))
        bbs.del_fwd_q_by_FWD_ID.assert_called_once_with(['B1-MD2BBS'])
        self.assertEqual(face.send_now('md2bbs'), (True, ''))
        bbs.fwd_now.assert_called_once_with('MD2BBS')
        bbs.fwd_now.return_value = False
        self.assertEqual(face.send_now('MD2BBS'), (False, 'no forward started'))
        self.assertFalse(hasattr(face, 'hold'))          # BBSHold has no hand hold: the button stays grey


class TestFailClosed(unittest.TestCase):
    def test_no_bbs(self):
        face = cf.BbsCenterWrite(lambda: None, own_calls=lambda: OWN)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(face.set_new('B', True), (False, 'set_new failed'))

    def test_no_logs_on_success(self):
        face, *_ = make()
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            face.set_flag('11_MD2BBS', 'I', True)

    def test_same_class(self):
        self.assertIs(cf.BbsCenterWrite, cw.BbsCenterWrite)


if __name__ == '__main__':
    unittest.main()
