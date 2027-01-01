"""
R83 user finding (KOORDINATION, bbs_forward.md 3.4.1): one bulletin offered to three FBB partners every run (about
every 6 min) for days - hundreds of times - and never sent: the partner answered '=' (later) or nothing, PoPT
marked it 'SW' again each time, with no limit. Now:
1. the FS answer codes are on INFO (no mail content);
2. after FWD_LATER_MAX_H hours since the first such answer, or FWD_LATER_MAX_TRY answers in all (the column try,
   kept over a restart), the mail is given up for that partner ('EL', sysop PN), 'Offer again' takes it back;
3. PoPT as receiver frees the BID of a mail that never came (new block, failing lines after the BID was taken),
   so it never answers '=' for good;
4. counter tests: '=' once then '+' goes out; a short '=' is never given up; other mails of the block go on.
Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock, call

from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS

P = 'MD7BOX'
M = '11_MD1BBS'
OTHER = '12_MD1BBS'


def fid(bid):
    return f'{bid}-{P}'


class FakeDB:
    def __init__(self, tries=0):
        self.tries = {fid(M): tries}
        self.waits = []

    def bbs_fwd_q_tries(self, fwd_id):
        return self.tries.get(fwd_id, 0)

    def bbs_outMsg_wait_by_FWD_ID(self, fwd_id):
        self.waits.append(fwd_id)
        self.tries[fwd_id] = self.tries.get(fwd_id, 0) + 1


def conn(bbs, db, fs, bids=(M,)):
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = P
    c._bbs = bbs
    c._db = db
    c._rx_buff = fs + b'\r'
    c._tx_msg_BIDs = list(bids)
    c._tx_msg_header = b'x'
    c._send_next_time = []
    c._get_fwd_id = fid
    c._tx_out_msg_by_bid = MagicMock()
    c.end_conn = MagicMock()
    c._state = 5
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self.now = 1_800_000_000.0
        patch = mock.patch('bbs.bbs_main.time.time', lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)
        self.db = FakeDB()
        self.bbs = MagicMock()
        self.real = object.__new__(BBS)
        self.real._db = self.db
        self.bbs.note_fwd_later = self.real.note_fwd_later

    def session(self, fs=b'FS =', bids=(M,), hours=0.1):
        self.now += hours * 3600
        self.bbs.reset_mock()
        c = conn(self.bbs, self.db, fs, bids)
        c._wait_f_accept_msg()
        return c

    def acks(self):
        return self.bbs.ack_next_fwd_q.call_args_list


class GivenUp(Base):
    def test_always_later_given_up_after_the_hours(self):
        c = self.session()
        self.assertEqual((self.acks(), c._send_next_time), ([call(fid(M), 'SW')], [fid(M)]))
        for _ in range(3):
            self.session(hours=6)                                        # 18.1 h: still offered
            self.assertEqual(self.acks(), [call(fid(M), 'SW')])
        with self.assertLogs('BBS', 'WARNING') as cm:
            c = self.session(hours=6)                                    # 24.1 h since the first '='
        self.assertEqual(self.acks(), [call(fid(M), 'EL')])
        self.assertEqual(c._send_next_time, [])                         # not released to 'S=' at the end
        self.assertNotIn(fid(M), self.db.waits[4:])
        self.bbs.send_sysop_msg.assert_called_once()
        self.assertIn(M, self.bbs.send_sysop_msg.call_args.kwargs['msg'])
        self.assertTrue(any('given up (EL)' in r.getMessage() and r.levelname == 'WARNING' for r in cm.records))
        c._tx_out_msg_by_bid.assert_not_called()

    def test_no_answer_counts_the_same(self):
        self.session(fs=b'FS +', bids=(OTHER, M))                        # one answer for two proposals
        self.assertEqual(self.acks(), [call(fid(M), 'SW')])
        c = self.session(fs=b'FS +', bids=(OTHER, M), hours=24)
        self.assertEqual(self.acks(), [call(fid(M), 'EL')])
        c._tx_out_msg_by_bid.assert_called_once_with(OTHER)              # the other mail of the block goes

    def test_try_column_kept_over_a_restart(self):
        self.db.tries[fid(M)] = BBSConnection.FWD_LATER_MAX_TRY - 1    # the live case: hundreds of tries before
        self.session()
        self.assertEqual(self.acks(), [call(fid(M), 'EL')])              # the first '=' after the update ends it

    def test_count_limit_without_the_hours(self):
        for _ in range(BBSConnection.FWD_LATER_MAX_TRY - 1):
            self.session(hours=0.01)
            self.assertEqual(self.acks(), [call(fid(M), 'SW')])
        self.session(hours=0.01)
        self.assertEqual(self.acks(), [call(fid(M), 'EL')])

    def test_limits_below_the_mysql_tinyint(self):
        self.assertLess(BBSConnection.FWD_LATER_MAX_TRY, 127)
        self.assertEqual(BBSConnection.FWD_LATER_MAX_H, 24)

    def test_fs_codes_on_info_without_content(self):
        with self.assertLogs('BBS', 'INFO') as cm:
            self.session(fs=b'FS =+', bids=(M, OTHER))
        line = [r.getMessage() for r in cm.records if "FS '" in r.getMessage()]
        self.assertEqual(line, ["T FS '=+' for 2 proposal(s)"])


class Counter(Base):
    def test_later_once_then_accepted(self):
        self.session()
        self.assertEqual(self.acks(), [call(fid(M), 'SW')])
        c = self.session(fs=b'FS +', hours=30)
        c._tx_out_msg_by_bid.assert_called_once_with(M)                  # goes out, never given up
        self.assertNotIn(call(fid(M), 'EL'), self.acks())

    def test_a_short_later_is_never_given_up(self):
        for _ in range(5):
            self.session(hours=0.1)
        self.assertEqual(self.acks(), [call(fid(M), 'SW')])
        self.bbs.send_sysop_msg.assert_not_called()

    def test_other_answer_ends_the_count(self):
        self.real.note_fwd_later(fid(M))
        self.now += 30 * 3600
        self.real._logTag = 'T '
        self.db.bbs_ack_fwdQ_by_FWD_ID = lambda *_a: []
        BBS.ack_next_fwd_q(self.real, fid(M), 'S+')                     # sent at last (or '-', 'R', ...)
        count, hours = self.real.note_fwd_later(fid(M))
        self.assertEqual(hours, 0.0)                                     # a new count from here
        BBS.ack_next_fwd_q(self.real, fid(M), 'SW')
        self.assertIn(fid(M), self.real._fwd_later_c)                   # 'SW' itself keeps it

    def test_a_mock_bbs_never_gives_up(self):
        bbs = MagicMock()                                                # the other tests of the session
        c = conn(bbs, FakeDB(), b'FS =')
        c._wait_f_accept_msg()
        self.assertEqual(bbs.ack_next_fwd_q.call_args_list, [call(fid(M), 'SW')])


class Queue(unittest.TestCase):
    def box(self):
        b = object.__new__(BBS)
        b._logTag = 'T '
        b._fwd_BBS_q = {P: {'bbs_fwd_q': {M: {'flag': 'EL'}, OTHER: {'flag': 'F'}}, 'bbs_fwd_next_q': []}}
        b._check_msg2fwd = MagicMock()
        return b

    def test_given_up_leaves_the_queue_and_is_not_pending(self):
        from bbs.bbs_status import PENDING_FLAGS
        self.assertNotIn('EL', PENDING_FLAGS)
        b = self.box()
        b._prune_done_fwd_q(['S+', 'S-', 'H', 'R', 'EE', 'EO', 'EL'])
        self.assertEqual(list(b._fwd_BBS_q[P]['bbs_fwd_q']), [OTHER])

    def test_offer_again_memory(self):
        b = self.box()
        b._fwd_later_c = {fid(M): [119, 0.0]}
        self.assertEqual(b.fwd_reoffer_memory([(fid(M), M, P)]), 1)
        self.assertEqual(list(b._fwd_BBS_q[P]['bbs_fwd_q']), [OTHER])  # the next build loads the row 'F'
        self.assertEqual(b._fwd_later_c, {})
        b._check_msg2fwd.assert_called_once()
        b._fwd_BBS_q[P]['bbs_fwd_q'][OTHER]['flag'] = '$'
        b.fwd_reoffer_memory([(fid(OTHER), OTHER, P)])
        self.assertIn(OTHER, b._fwd_BBS_q[P]['bbs_fwd_q'])               # counter: a running entry stays
        self.assertEqual(b.fwd_reoffer_memory([]), 0)

    def test_gui_flags_equal_the_core(self):
        from gui.bbs_gui import guiBBS_fwd_q
        self.assertEqual(guiBBS_fwd_q.GIVEN_UP_FLAGS, BBS.FWD_GIVEN_UP)


class RealDb(unittest.TestCase):
    def test_offer_again_on_sqlite(self):
        from db_fixtures import make_memory_db
        from test_db_bbs_fwd_move import add_row, rows
        db = make_memory_db()
        given = add_row(db, partner=P, flag='EL', bid='21_MD1BBS', tries=120)
        sent = add_row(db, partner=P, flag='S+', bid='22_MD1BBS', tries=0)
        db.bbs_ack_fwdQ_by_FWD_ID(given, 'EL')
        self.assertEqual(db.bbs_fwd_q_tries(given), 120)
        self.assertEqual(db.bbs_fwd_q_tries('none'), 0)
        got = db.bbs_fwd_q_reoffer([given, sent, 'none'], BBS.FWD_GIVEN_UP)
        self.assertEqual(got, [(given, '21_MD1BBS', P)])
        after = rows(db)
        self.assertEqual((after[given]['flag'], after[given]['try'], after[given]['tx_time']), ('F', 0, None))
        self.assertEqual(after[sent]['flag'], 'S+')                    # counter: other flags untouched
        self.assertEqual(db.bbs_fwd_q_reoffer([given], BBS.FWD_GIVEN_UP), [])
        self.assertIn(given, [r[0] for r in db.pms_get_active_fwd_q()])  # loaded by the next build


class Facade(unittest.TestCase):
    def setUp(self):
        import bbs.bbs_ui_port  # noqa: F401  (registers the names)
        from core.ui_port.commands import COMMANDS
        self.cmd = COMMANDS['bbs.fwd_q_reoffer']
        self.bbs = MagicMock()
        self.bbs.fwd_reoffer_db.return_value = [(fid(M), M, P)]
        self.jobs = []
        self.core = SimpleNamespace(get_bbs=lambda: self.bbs, ui_events=MagicMock(),
                                    ui_jobs=SimpleNamespace(submit=lambda n, f, **k: self.jobs.append(f) or True))

    def run_cmd(self, **args):
        return self.cmd.fnc(self.core, **self.cmd.check_args(args))

    def test_admin_local_db_then_memory(self):
        self.assertEqual((self.cmd.role, self.cmd.local_only, self.cmd.slow), ('admin', True, True))
        self.assertEqual(self.run_cmd(fwd_ids=[fid(M)]), 1)
        self.bbs.fwd_reoffer_db.assert_called_once_with([fid(M)])
        self.bbs.fwd_reoffer_memory.assert_not_called()                 # not in the worker thread
        self.jobs[0]()
        self.bbs.fwd_reoffer_memory.assert_called_once_with([(fid(M), M, P)])

    def test_arguments_checked(self):
        for bad in ([], ['x' * 65], [3]):
            with self.assertRaises(ValueError):
                self.run_cmd(fwd_ids=bad)
        self.bbs.fwd_reoffer_db.return_value = []
        self.assertEqual(self.run_cmd(fwd_ids=[fid(OTHER)]), 0)
        self.assertEqual(self.jobs, [])                                  # nothing changed: no round


class Panel(unittest.TestCase):
    def test_offer_again_sends_only_given_up_rows(self):
        from gui.bbs_gui import guiBBS_fwd_q as fq
        sent = []
        panel = SimpleNamespace(_selected_fwdid=[fid(M), fid(OTHER)], _root_win=object(),
                                _data=[(fid(M),) + ('',) * 9 + ('EL',), (fid(OTHER),) + ('',) * 9 + ('$',)],
                                _update_fwdQ_tree=MagicMock())
        with mock.patch.object(fq, 'call_soon', lambda _w, name, **a: sent.append((name, a))):
            self.assertTrue(fq.FwdQPanel._reoffer(panel))
            self.assertEqual(sent, [('bbs.fwd_q_reoffer', {'fwd_ids': [fid(M)]})])
            panel._selected_fwdid = [fid(OTHER)]
            self.assertFalse(fq.FwdQPanel._reoffer(panel))               # counter: a running row is not sent
        self.assertEqual(len(sent), 1)


class Receiver(unittest.TestCase):
    """ (3) PoPT as receiver: a BID taken for a mail that never came is free again """
    def conn(self):
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD3BBS'
        c._bbs = MagicMock()
        c._rx_msg_header = {}
        return c

    def test_a_new_block_frees_the_bids_of_the_last(self):
        c = self.conn()
        c._rx_msg_header = {'31_MD3BBS': {}, '32_MD3BBS': {}}           # accepted, the mails never came
        c._parse_header([])
        self.assertEqual(c._bbs.delete_incoming_fwd_bid.call_args_list, [call('31_MD3BBS'), call('32_MD3BBS')])
        self.assertEqual(c._rx_msg_header, {})

    def test_bid_in_the_header_at_once(self):
        """ a line after the BID was taken fails (here the hold reason): the header holds the BID already """
        from bbs.bbs_constant import FWD_RESP_HLD, FWD_RESP_OK
        c = self.conn()
        c._bbs.check_reject_tab.return_value = FWD_RESP_HLD
        c._bbs.swap_msg = None
        c._bbs.insert_incoming_fwd_bid.return_value = True
        c._bid_wanted = lambda _bid: FWD_RESP_OK
        c._event = MagicMock()
        msg = {'bid_mid': '33_MD3BBS', 'message_type': 'B', 'message_size': '100'}
        with mock.patch('bbs.bbs_fwd_connection.rule_reason', side_effect=RuntimeError('rule')):
            with self.assertRaises(RuntimeError):
                c._check_rx_proposal(msg, 'T ', '')
        c._bbs.insert_incoming_fwd_bid.assert_called_once_with('33_MD3BBS')
        self.assertIn('33_MD3BBS', c._rx_msg_header)                    # freed by the session end / next block
        c._parse_header([])
        c._bbs.delete_incoming_fwd_bid.assert_called_once_with('33_MD3BBS')

    def test_session_end_frees_the_header_bids(self):
        b = object.__new__(BBS)
        b._logTag = 'T '
        b._incoming_fwd_bids = ['34_MD3BBS', '35_MD3BBS']
        session = MagicMock()
        session.get_fwd_header.return_value = {'34_md3bbs': {}}         # disconnect / timeout in the mail
        session.get_dest_bbs_call.return_value = 'MD3BBS'
        b._fwd_connections = [session]
        b._update_fwd_alarm = MagicMock()
        b._st = MagicMock()
        b._check_msg2fwd = MagicMock()
        self.assertTrue(b.end_fwd_conn(session))
        self.assertEqual(b._incoming_fwd_bids, ['35_MD3BBS'])
        self.assertTrue(b.insert_incoming_fwd_bid('34_MD3BBS'))         # the next offer gets '+', not '='


if __name__ == '__main__':
    unittest.main()
