"""
BBS-295 (b) (user, KOORDINATION>BBS-HOLD-FREIGABE / BBS-602, 31.12.): hold by hand - a mail with an open forward
into Hold. DB step bbs_hold_by_hand (one transaction: SW check, delete of the open rows, H, reason, log), the BBS
part bbs_hold_hand (memory queues first, a running session refuses, put back on a refusal), the race with a
forward run that starts in between, the facade command bbs.hold_by_hand (admin, remote admin yes, operator no),
the hold log rows and texts. Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db
from test_db_bbs_hold import flags, mail

from bbs import bbs_hold, bbs_hold_hand as hh

PARTNERS = ('MD2BBS', 'MD3BBS', 'MD4BBS', 'MD5BBS', 'MD6BBS')


def queue(db, bid, partner, flag='F'):
    db.db.conn.execute(
        "INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, to_bbs_call, "
        "fwd_bbs_call, subject, size, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f'{bid}-{partner}', bid, 1, 'MD1ABC', 'MD1BBS.#TST.DEU.EU', 'MD1BBS', 'MD3XYZ', 'MD3BBS.#TST.DEU.EU',
         'MD3BBS', partner, b'test', 12, 'P', flag))


def q_rows(db, bid=None):
    rows = db.db.conn.execute("SELECT BID, fwd_bbs_call, flag FROM pms_fwd_q ORDER BY FWDID").fetchall()
    return [(p, f) for b, p, f in rows if bid is None or b == bid]


class TestDbStep(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')

    def test_open_rows_go_sent_rows_stay(self):
        mail(self.db, 'A00001MD1BBS', flag='S+')
        for partner, flag in zip(PARTNERS, ('F', 'S=', '$', 'S+', 'S-')):
            queue(self.db, 'A00001MD1BBS', partner, flag)
        state, gone = self.db.bbs_hold_by_hand('A00001MD1BBS', 'md1abc', 'GUI', now=1.8e9)
        self.assertEqual(state, 'ok')
        self.assertEqual(gone, [('MD2BBS', 'F'), ('MD3BBS', 'S='), ('MD4BBS', '$')])
        self.assertEqual(q_rows(self.db), [('MD5BBS', 'S+'), ('MD6BBS', 'S-')])        # sent: untouched
        self.assertEqual(flags(self.db), {'A00001MD1BBS': 'H'})
        self.assertEqual(self.db.bbs_hold_list()[0][9], 'by_hand')
        log = [(r[3], r[4], r[5], r[6]) for r in reversed(self.db.bbs_hold_log_list())]
        self.assertEqual(log, [('hold', 'by_hand', 'MD1ABC', 'GUI'), ('unqueue', 'MD2BBS:F', 'MD1ABC', 'GUI'),
                               ('unqueue', 'MD3BBS:S=', 'MD1ABC', 'GUI'), ('unqueue', 'MD4BBS:$', 'MD1ABC', 'GUI')])
        self.assertTrue(lock_is_free(self.db))

    def test_running_offer_refuses_all(self):
        mail(self.db, 'A00001MD1BBS', flag='S+')
        queue(self.db, 'A00001MD1BBS', 'MD2BBS', 'F')
        queue(self.db, 'A00001MD1BBS', 'MD3BBS', 'SW')
        self.assertEqual(self.db.bbs_hold_by_hand('A00001MD1BBS', 'MD1ABC', 'GUI'), ('running', []))
        self.assertEqual(q_rows(self.db), [('MD2BBS', 'F'), ('MD3BBS', 'SW')])          # no partial hold
        self.assertEqual(flags(self.db), {'A00001MD1BBS': 'S+'})
        self.assertEqual(self.db.bbs_hold_log_list(), [])

    def test_refusals(self):
        mail(self.db, 'A00001MD1BBS', flag='S+')
        queue(self.db, 'A00001MD1BBS', 'MD2BBS', 'S+')                     # sent only
        self.assertEqual(self.db.bbs_hold_by_hand('A00001MD1BBS', 'MD1ABC', 'GUI'), ('no_open', []))
        queue(self.db, 'A00002MD1BBS', 'MD2BBS', 'F')                      # no incoming copy
        self.assertEqual(self.db.bbs_hold_by_hand('A00002MD1BBS', 'MD1ABC', 'GUI'), ('not_in_box', []))
        mail(self.db, 'A00003MD1BBS', flag='H')
        queue(self.db, 'A00003MD1BBS', 'MD2BBS', 'F')
        self.assertEqual(self.db.bbs_hold_by_hand('A00003MD1BBS', 'MD1ABC', 'GUI'), ('H', []))
        self.assertEqual(self.db.bbs_hold_by_hand('', 'MD1ABC', 'GUI'), (None, []))
        with self.assertRaises(ValueError):
            self.db.bbs_hold_by_hand('A00001MD1BBS', 'MD1ABC', 'TELNET')
        self.assertEqual(len(q_rows(self.db)), 3)                          # nothing deleted
        self.assertEqual([r[3:5] for r in self.db.bbs_hold_log_list()], [('hold', 'SIZE')])    # the held mail's

    def test_x10_and_release_queues_again(self):
        bids = [f'B{i:05d}MD1BBS' for i in range(10)]
        for bid in bids:
            mail(self.db, bid, flag='S+')
            queue(self.db, bid, 'MD2BBS', 'F')
            queue(self.db, bid, 'MD3BBS', 'S+')
        for bid in bids:
            self.assertEqual(self.db.bbs_hold_by_hand(bid, 'MD1ABC', 'GUI')[0], 'ok')
        self.assertEqual(q_rows(self.db), [('MD3BBS', 'S+')] * 10)
        self.assertEqual(self.db.bbs_hold_counts()[0], 10)
        self.assertEqual(self.db.bbs_hold_apply(bids, 'release', 'MD1ABC', 'GUI'), bids)
        self.assertEqual(set(flags(self.db).values()), {'$'})              # routed again by the next run
        for bid in bids:                                                    # the removed FWDID is free again,
            self.assertFalse(self.db.bbs_check_fwdID_exists(f'{bid}-MD2BBS'))    # the sent one keeps its partner out
            self.assertTrue(self.db.bbs_check_fwdID_exists(f'{bid}-MD3BBS'))

    def test_counter_check_dl_would_keep_the_partner_out(self):
        """ why delete: with 'DL' the FWDID stays and bbs_insert_msg_to_fwd refuses it after the release """
        mail(self.db, 'A00001MD1BBS', flag='S+')
        queue(self.db, 'A00001MD1BBS', 'MD2BBS', 'F')
        self.db.bbs_del_fwdQ_by_FWDID(['A00001MD1BBS-MD2BBS'])             # the old 'dequeue': flag DL
        self.assertTrue(self.db.bbs_check_fwdID_exists('A00001MD1BBS-MD2BBS'))

    def test_a_forward_run_starting_in_between_waits_for_the_transaction(self):
        """ KOORDINATION>BBS-602: an offer that marks SW while the step runs - it waits for the lock, then finds
            no row: nothing is offered, nothing half held """
        mail(self.db, 'A00001MD1BBS', flag='S+')
        queue(self.db, 'A00001MD1BBS', 'MD2BBS', 'F')
        seen = {}
        real_run = self.db._run

        def run(query, data=None, commit=False):
            res = real_run(query, data, commit)
            if query.startswith('SELECT FWDID, fwd_bbs_call, flag FROM pms_fwd_q') and 'thread' not in seen:
                other = seen['thread'] = threading.Thread(
                    target=lambda: seen.setdefault('ack', self.db.bbs_ack_fwdQ_by_FWD_ID('A00001MD1BBS-MD2BBS', 'SW')))
                other.start()
                other.join(0.3)
                seen['waited'] = other.is_alive()           # blocked on the transaction's lock
            return res
        with mock.patch.object(self.db, '_run', run):
            self.assertEqual(self.db.bbs_hold_by_hand('A00001MD1BBS', 'MD1ABC', 'GUI')[0], 'ok')
        seen['thread'].join(10)
        self.assertTrue(seen['waited'])
        self.assertFalse(seen['ack'])                       # the run's SW found no row: it has nothing to offer
        self.assertEqual(q_rows(self.db), [])
        self.assertEqual(flags(self.db), {'A00001MD1BBS': 'H'})

    def test_sw_set_before_the_step_refuses(self):
        mail(self.db, 'A00001MD1BBS', flag='S+')
        queue(self.db, 'A00001MD1BBS', 'MD2BBS', 'F')
        self.db.bbs_ack_fwdQ_by_FWD_ID('A00001MD1BBS-MD2BBS', 'SW')
        self.assertEqual(self.db.bbs_hold_by_hand('A00001MD1BBS', 'MD1ABC', 'GUI'), ('running', []))
        self.assertEqual(q_rows(self.db), [('MD2BBS', 'SW')])


class FakeBBS:
    """ the parts of BBS bbs_hold_hand uses: _fwd_BBS_q, _get_fwd_conns, get_db, note_event """

    def __init__(self, entries, db_answer=('ok', [('MD2BBS', 'F')]), conns=()):
        self._fwd_BBS_q = {p: {'bbs_fwd_q': {}, 'bbs_fwd_next_q': []} for p in PARTNERS}
        for partner, bid, flag in entries:
            self._fwd_BBS_q[partner]['bbs_fwd_q'][bid] = {'flag': flag, 'typ': 'P'}
            if flag == '$':
                self._fwd_BBS_q[partner]['bbs_fwd_next_q'].append(bid)
        self.conns = set(conns)
        self.db = SimpleNamespace(bbs_hold_by_hand=mock.Mock(return_value=db_answer))
        self.events = []

    def _get_fwd_conns(self, call=''):
        return ['session'] if call in self.conns else []

    def get_db(self):
        return self.db

    def note_event(self, *a):
        self.events.append(a)

    def in_memory(self, bid):
        return sorted(p for p, q in self._fwd_BBS_q.items() if bid in q['bbs_fwd_q'])


class TestBbsPart(unittest.TestCase):
    def test_free_entries_leave_memory_first(self):
        bbs = FakeBBS([('MD2BBS', 'A1', 'F'), ('MD3BBS', 'A1', 'S='), ('MD2BBS', 'A2', 'F')])
        during = []
        bbs.db.bbs_hold_by_hand.side_effect = lambda bid, by, via: (during.append(bbs.in_memory(bid)),
                                                                    ('ok', [('MD2BBS', 'F')]))[1]
        self.assertEqual(hh.hold_one(bbs, 'A1', 'MD1ABC', 'GUI'), hh.OK)
        self.assertEqual(during, [[]])                       # a session starting during the DB step finds nothing
        self.assertEqual(bbs.in_memory('A1'), [])
        self.assertEqual(bbs.in_memory('A2'), ['MD2BBS'])    # another mail stays
        bbs.db.bbs_hold_by_hand.assert_called_once_with('A1', 'MD1ABC', 'GUI')
        self.assertEqual(bbs.events[0][0], 'hold')

    def test_next_queue_or_session_refuses_and_puts_back(self):
        for entries, conns in (([('MD2BBS', 'A1', '$')], ()),         # in a next queue: a session has it
                               ([('MD2BBS', 'A1', 'SW')], ()),
                               ([('MD2BBS', 'A1', 'F')], ('MD2BBS',))):    # a session with its partner runs
            bbs = FakeBBS(entries + [('MD3BBS', 'A1', 'F')], conns=conns)
            with self.subTest(entries=entries, conns=conns):
                self.assertEqual(hh.hold_one(bbs, 'A1', 'MD1ABC', 'GUI'), hh.REFUSE_RUNNING)
                self.assertEqual(bbs.in_memory('A1'), ['MD2BBS', 'MD3BBS'])
                bbs.db.bbs_hold_by_hand.assert_not_called()
                if entries[0][2] == '$':
                    self.assertEqual(bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_next_q'], ['A1'])

    def test_session_starting_between_take_and_db(self):
        bbs = FakeBBS([('MD2BBS', 'A1', 'F')])
        answers = iter(([], ['session']))
        bbs._get_fwd_conns = lambda call='': next(answers, ['session'])
        self.assertEqual(hh.hold_one(bbs, 'A1', 'MD1ABC', 'GUI'), hh.REFUSE_RUNNING)
        self.assertEqual(bbs.in_memory('A1'), ['MD2BBS'])
        bbs.db.bbs_hold_by_hand.assert_not_called()

    def test_db_refusal_or_error_puts_back(self):
        for answer, key in ((('running', []), hh.REFUSE_RUNNING), (('no_open', []), hh.REFUSE_NO_OPEN),
                            (('not_in_box', []), hh.REFUSE_NOT_IN_BOX), (('H', []), hh.REFUSE_HELD),
                            (('F', []), hh.REFUSE_STATE), ((None, []), hh.REFUSE_FAILED), (RuntimeError('x'), None)):
            bbs = FakeBBS([('MD2BBS', 'A1', 'F')])
            if isinstance(answer, Exception):
                bbs.db.bbs_hold_by_hand.side_effect, key = answer, hh.REFUSE_FAILED
            else:
                bbs.db.bbs_hold_by_hand.return_value = answer
            with self.subTest(answer=answer), mock.patch.object(hh, 'log_throttled') as logged:
                self.assertEqual(hh.hold_one(bbs, 'A1', 'MD1ABC', 'GUI'), key)
                self.assertEqual(logged.called, isinstance(answer, Exception))
                self.assertEqual(bbs.in_memory('A1'), ['MD2BBS'])
                self.assertEqual(bbs.events, [])

    def test_counter_check_db_first_would_lose_the_race(self):
        """ the old order (DB, then memory) leaves the entry where a starting session takes it """
        bbs = FakeBBS([('MD2BBS', 'A1', 'F')])
        during = []
        bbs.db.bbs_hold_by_hand.side_effect = lambda bid, by, via: (during.append(bbs.in_memory(bid)),
                                                                    ('ok', []))[1]
        with mock.patch.object(hh, '_take', lambda b, bid, partners: ({}, False)):
            hh.hold_one(bbs, 'A1', 'MD1ABC', 'GUI')
        self.assertEqual(during, [['MD2BBS']])               # visible to a session during the DB step

    def test_x10_and_doubles(self):
        bbs = FakeBBS([('MD2BBS', f'A{i}', 'F') for i in range(10)])
        got = hh.hold(bbs, [f'A{i}' for i in range(10)] + ['A0', '', None], 'MD1ABC', 'GUI')
        self.assertEqual(list(got), [f'A{i}' for i in range(10)])
        self.assertEqual(set(got.values()), {hh.OK})
        self.assertEqual(bbs.db.bbs_hold_by_hand.call_count, 10)
        self.assertEqual(sum(len(q['bbs_fwd_q']) for q in bbs._fwd_BBS_q.values()), 0)

    def test_no_db_step(self):
        bbs = FakeBBS([('MD2BBS', 'A1', 'F')])
        bbs.db = SimpleNamespace()
        self.assertEqual(hh.hold_one(bbs, 'A1'), hh.REFUSE_FAILED)
        self.assertEqual(bbs.in_memory('A1'), ['MD2BBS'])


class TestTextsAndLog(unittest.TestCase):
    def test_reason_and_log_rows(self):
        self.assertEqual(bbs_hold.reason_parts('by_hand'), ('by_hand', ''))
        self.assertIn('routes it again', bbs_hold.reason_words('by_hand'))
        hold = bbs_hold.BBSHold(SimpleNamespace(bbs_hold_list=None, bbs_hold_log_list=lambda n: [
            (1.0, 'A1', 5, 'unqueue', 'MD2BBS:F', 'MD1ABC', 'GUI'), (1.0, 'A1', 5, 'hold', 'by_hand', 'MD1ABC', 'GUI')]))
        rows = hold.log()
        self.assertEqual((rows[0]['reason'], rows[0]['reason_arg']), ('', 'MD2BBS:F'))
        self.assertEqual(rows[1]['reason'], 'by_hand')

    def test_texts_in_11_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('bbs_hold_r_by_hand', 'bbs_hold_l_by_hand', 'bw_act_unqueue', 'mc_rm_hold_running',
                    'mc_rm_hold_no_fwd') + tuple(k for k in hh.KEYS if k != hh.OK):
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            with self.subTest(key=key):
                self.assertTrue(all(t and t != key for t in texts))
                self.assertEqual(len(set(texts[:2])), 2)
        self.assertIn('erneut', get_strTab('bbs_hbh_running', 0))
        self.assertIn('neu geleitet', get_strTab('bbs_hold_l_by_hand', 0))

    def test_window_and_center_show_the_reason(self):
        from gui.bbs_gui.bbs_window import model as bm
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_help
        self.assertEqual(bm.hold_reason({'reason_key': 'by_hand'}, lambda k: k), 'bbs_hold_r_by_hand')
        row = bm.hold_row({'action': 'unqueue', 'reason_text': 'MD2BBS:F', 'bid': 'A1'}, 0, lambda k: k)
        self.assertEqual(row[1][2:4], ('bw_act_unqueue', 'MD2BBS:F'))
        texts = {'bbs_hold_l_by_hand': 'BY HAND', 'bbs_hold_l_release': 'release: {}', 'mc_a_release': 'Release'}
        self.assertEqual(reason_help(texts.get, 'by_hand'), 'BY HAND\nrelease: Release')


class TestFacade(unittest.TestCase):
    def test_command_admin_and_remote(self):
        import bbs.bbs_ui_port_center  # noqa: F401
        from core.ui_port import net_admin
        from core.ui_port.commands import COMMANDS
        entry = COMMANDS['bbs.hold_by_hand']
        self.assertEqual((entry.role, entry.local_only), ('admin', True))
        self.assertIn('bbs.hold_by_hand', net_admin.SELF_CHECKED)
        self.assertEqual(net_admin.refusal(entry, 'net', 'admin', {'bids': ['A1']}), '')       # N172
        self.assertTrue(net_admin.refusal(entry, 'net', 'operator', {'bids': ['A1']}))
        self.assertTrue(net_admin.refusal(entry, 'net', 'viewer', {'bids': ['A1']}))

    def test_writer(self):
        from bbs.bbs_center_write import BbsCenterWrite
        bbs = FakeBBS([('MD2BBS', 'A1', 'F'), ('MD2BBS', 'A2', 'F')])
        writer = BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC'])
        self.assertEqual(writer.hold(['A1']), (True, ''))
        bbs.db.bbs_hold_by_hand.return_value = ('running', [])
        self.assertEqual(writer.hold(['A2']), (False, hh.REFUSE_RUNNING))
        self.assertEqual(writer.hold([]), (False, hh.REFUSE_NO_OPEN))
        self.assertEqual(bbs.db.bbs_hold_by_hand.call_args[0][1:], ('MD1ABC', 'GUI'))


if __name__ == '__main__':
    unittest.main()
