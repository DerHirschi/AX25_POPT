"""PRIO 58b: BBS status overview (bbs/bbs_status.py), its BBS hooks, FWDINFO STATUS and the side frame view.

Invented values only: calls MD<n>xxx.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_status as bs
from bbs.bbs_main import BBS
from gui.bbs_gui import bbs_status_view as view

A, B, C, D = 'MD2AAA', 'MD3BBB', 'MD4CCC', 'MD5DDD'
NOW = 1_800_000_000.0


class FakeConn:
    def __init__(self, call, state, sent=(), created=NOW - 30):
        self._dest = call
        self._state = state
        self._tx_msg_BIDs = list(sent)
        self._created = created

    def get_dest_bbs_call(self):
        return self._dest


class FakeBBS:
    def __init__(self, conns=(), fwd_on=True):
        self.pms = dict(user='MD1BBS', regio='#TST.DEU.EU', enable_fwd=fwd_on)
        self.cfg = {A: dict(port_id=1), B: dict(port_id=0, noConnect=True), C: dict(port_id=1), D: dict(port_id=2)}
        self.q = {
            A: dict(bbs_fwd_q={'1': {'typ': 'P'}, '2': {'typ': 'B'}, '3': {'typ': 'B'}}, bbs_fwd_timeout=0,
                    bbs_fwd_error_c=0),
            B: dict(bbs_fwd_q={}, bbs_fwd_timeout=0, bbs_fwd_error_c=0),
            C: dict(bbs_fwd_q={'4': {'typ': 'P'}}, bbs_fwd_timeout=NOW + 600, bbs_fwd_error_c=3),
            D: dict(bbs_fwd_q={}, bbs_fwd_timeout=NOW + 300, bbs_fwd_error_c=0),
        }
        self.conns = list(conns)

    def get_pms_cfg(self):
        return self.pms

    def get_bbsQ_vars(self):
        return self.q

    def get_fwd_connections(self):
        return self.conns

    def get_fwdCfg(self, call):
        return self.cfg.get(call, {})


def by_call(snap):
    return {p['call']: p for p in snap['partners']}


class TestModel(unittest.TestCase):
    def test_states_queue_and_order(self):
        st = bs.BBSStatus()
        st.note_error(C, 'session error', now=NOW - 100)
        snap = st.snapshot(FakeBBS(conns=[FakeConn(D, 31, sent=['x', 'y'])]), now=NOW)
        p = by_call(snap)
        self.assertEqual(p[A]['state'], bs.ST_IDLE)
        self.assertEqual((p[A]['q_pn'], p[A]['q_bl']), (1, 2))
        self.assertEqual(p[B]['state'], bs.ST_WAIT)
        self.assertEqual(p[C]['state'], bs.ST_ERROR)
        self.assertEqual(p[C]['reason'], 'proto')
        self.assertEqual(p[C]['next_ts'], NOW + 600)
        self.assertEqual((p[D]['state'], p[D]['progress'], p[D]['next_ts']), (bs.ST_SEND, '2', None))
        self.assertEqual(snap['queue'], 4)
        self.assertEqual(snap['active'], 1)
        # active first, then errors, then by queue length
        self.assertEqual([x['call'] for x in snap['partners']], [D, C, A, B])

    def test_forward_off_and_block(self):
        st = bs.BBSStatus()
        self.assertTrue(st.block(A))
        self.assertFalse(st.block(A))
        p = by_call(st.snapshot(FakeBBS(fwd_on=False), now=NOW))
        self.assertEqual(p[A]['state'], bs.ST_BLOCKED)
        self.assertEqual(p[C]['state'], bs.ST_OFF)
        self.assertTrue(st.unblock(A))
        self.assertFalse(st.is_blocked(A))

    def test_session_result(self):
        st = bs.BBSStatus()
        st.session_end(A, started=NOW - 60, now=NOW)
        st.note_error(C, 'connect failed', now=NOW - 30)
        st.session_end(C, started=NOW - 60, now=NOW)
        st.note_error(D, 'timeout', now=NOW - 300)          # before this session: not its error
        st.session_end(D, started=NOW - 60, now=NOW)
        p = by_call(st.snapshot(FakeBBS(), now=NOW + 1))
        self.assertTrue(p[A]['last_ok'])
        self.assertFalse(p[C]['last_ok'])
        self.assertEqual(p[C]['reason'], 'connect')
        self.assertTrue(p[D]['last_ok'])

    def test_mapping_helpers(self):
        self.assertEqual(bs.conn_state(20), bs.ST_CONN)
        self.assertEqual(bs.conn_state(5), bs.ST_NEGO)
        self.assertEqual(bs.conn_state(4), bs.ST_RECV)
        self.assertEqual(bs.conn_state(34), bs.ST_SEND)
        self.assertEqual(bs.short_reason('mail not stored (dup)'), 'reject')
        self.assertEqual(bs.short_reason(''), '')

    def test_events_ring(self):
        st = bs.BBSStatus()
        for i in range(bs.EVENTS_MAX + 10):
            st.event('x', A, str(i))
        events = st.snapshot(FakeBBS(), now=NOW)['events']
        self.assertEqual(len(events), bs.EVENTS_MAX)
        self.assertEqual(events[-1]['text'], str(bs.EVENTS_MAX + 9))


class TestCli(unittest.TestCase):
    def _snap(self):
        st = bs.BBSStatus()
        st.set_counts(new=3, hold=2)
        st.note_error(C, 'session error', now=NOW - 100)
        return st.snapshot(FakeBBS(conns=[FakeConn(D, 3)]), now=NOW)

    def test_sysop_sees_more(self):
        sysop = bs.format_cli(self._snap(), sysop=True)
        user = bs.format_cli(self._snap(), sysop=False)
        self.assertIn('hold 2', sysop)
        self.assertNotIn('hold', user)
        self.assertIn('3 proto', sysop)
        self.assertNotIn('proto', user)
        self.assertIn('session error', sysop)       # events
        self.assertNotIn('session error', user)
        for text in (sysop, user):
            for line in text.split('\r'):
                self.assertLessEqual(len(line), 79)
                self.assertTrue(line.isascii())
        self.assertIn('<< recv', user)
        self.assertIn('running', user)

    def test_partner_filter_and_missing(self):
        out = bs.format_cli(self._snap(), partner=A.lower())
        self.assertIn(A, out)
        self.assertNotIn(C, out)
        self.assertIn('no forward partner', bs.format_cli(self._snap(), partner='MD9ZZZ'))
        self.assertEqual(bs.format_cli(None), 'BBS: not available\r')


def bare_bbs():
    box = object.__new__(BBS)
    box._logTag = 'T '
    box._pms_cfg = dict(user='MD1BBS', regio='#TST.DEU.EU', enable_fwd=True, auto_conn=True)
    box._fwd_cfg = {A: dict(port_id=1, dest_call=A)}
    box._fwd_BBS_q = {A: dict(bbs_fwd_q={}, bbs_fwd_timeout=0, bbs_fwd_error_c=0, bbs_fwd_next_q=[])}
    box._fwd_connections = []
    box._fwd_ports = {1: dict(block_fwd_tasks=[A])}
    box._fwd_port_cfg = {}
    box._fwd_stop = {}
    box._last_fwd_error = None
    return box


class TestBBSHooks(unittest.TestCase):
    def setUp(self):
        p = mock.patch('bbs.bbs_main.BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def test_block_stops_the_scheduled_connect(self):
        box = bare_bbs()
        box.start_autoFwd = mock.Mock(return_value=object())
        box.set_bbs_timeout = mock.Mock()
        box._check_msg2fwd = mock.Mock()
        self.assertTrue(box.fwd_block(A))
        box._exec_fwdQ_task()
        box.start_autoFwd.assert_not_called()
        self.assertTrue(box.fwd_unblock(A))
        box._exec_fwdQ_task()
        box.start_autoFwd.assert_called_once_with(A)

    def test_unknown_partner_and_fwd_now(self):
        box = bare_bbs()
        box.start_autoFwd = mock.Mock(return_value=object())
        self.assertFalse(box.fwd_block('MD9ZZZ'))
        self.assertFalse(box.fwd_now('MD9ZZZ'))
        box._fwd_BBS_q[A]['bbs_fwd_timeout'] = time.time() + 999
        self.assertTrue(box.fwd_block(A))
        self.assertTrue(box.fwd_now(A))         # 'forward now' works while blocked
        box.start_autoFwd.assert_called_once_with(A, force=True)     # Block A: also outside the call window
        self.assertLessEqual(box._fwd_BBS_q[A]['bbs_fwd_timeout'], time.time())

    def test_session_end_and_error_reach_the_overview(self):
        box = bare_bbs()
        box._update_fwd_alarm = mock.Mock()
        box._check_msg2fwd = mock.Mock()
        box.delete_incoming_fwd_bid = mock.Mock(return_value=True)
        conn = FakeConn(A, 3, created=time.time() - 5)
        conn.get_fwd_header = lambda: []
        box._fwd_connections.append(conn)
        box.note_fwd_error(A, 'session error')
        box.end_fwd_conn(conn)
        part = by_call(box.get_status_snapshot())[A]
        self.assertFalse(part['last_ok'])
        self.assertEqual(part['state'], bs.ST_IDLE)

    def test_counts_task(self):
        box = bare_bbs()
        db = box._db = mock.Mock()
        db.bbs_web_in_count.return_value = 4
        db.bbs_count_active.side_effect = lambda exclude_flags=(): 10 if not exclude_flags else 7
        box._status_counts_task()
        snap = box._st().snapshot(box, now=NOW)
        self.assertEqual((snap['new'], snap['hold']), (4, 3))


class TestFwdinfoCommand(unittest.TestCase):
    def _cli(self, params, sysop):
        from cli.cli_frontends.cliBOX import BoxCLI
        cli = object.__new__(BoxCLI)
        cli._logTag = 'T '
        cli._encoding = ('UTF-8', 'ignore')
        cli._parameter = [p.encode() for p in params]
        st = bs.BBSStatus()
        st.set_counts(new=1, hold=5)
        snap = st.snapshot(FakeBBS(), now=NOW)
        cli._bbs = mock.Mock(get_status_snapshot=mock.Mock(return_value=snap))
        patch = mock.patch.object(BoxCLI, 'is_sysop_auth', new_callable=mock.PropertyMock, return_value=sysop)
        patch.start()
        self.addCleanup(patch.stop)
        return cli

    def test_status_subcommand(self):
        out = self._cli(['ST'], sysop=False)._cmd_box_fwdinfo()
        self.assertIn('Partner  Port State', out)
        self.assertNotIn('hold', out)
        self.assertIn('hold 5', self._cli(['STATUS', 'ALL'], sysop=True)._cmd_box_fwdinfo())
        one = self._cli(['status', A], sysop=False)._cmd_box_fwdinfo()
        self.assertIn(A, one)
        self.assertNotIn(C, one)


class TestView(unittest.TestCase):
    def test_lines_and_targets(self):
        st = bs.BBSStatus()
        st.set_counts(new=1, hold=0)
        st.note_error(C, 'session error', now=NOW - 100)
        lines = view.build_lines(st.snapshot(FakeBBS(conns=[FakeConn(D, 31, sent=['x'])]), now=NOW), lambda k: k)
        targets = [t for _s, t in lines if t]
        self.assertIn(('partner', D), targets)
        self.assertIn(('new', ''), targets)
        text = ' '.join(part for segs, _t in lines for part, _tag in segs)
        self.assertIn('bbs_st_send 1', text)
        self.assertIn('bbs_st_error', text)
        self.assertEqual(view.build_lines(None, lambda k: k)[0][0][0][0], 'bbs_st_waiting')

    def test_actions_go_to_core_functions(self):
        bbs = SimpleNamespace(fwd_now=mock.Mock(return_value=True), fwd_block=mock.Mock(return_value=True),
                              fwd_unblock=mock.Mock(return_value=False))
        self.assertTrue(view.run_action(bbs, view.ACT_NOW, A))
        self.assertTrue(view.run_action(bbs, view.ACT_BLOCK, A))
        self.assertFalse(view.run_action(bbs, view.ACT_UNBLOCK, A))
        self.assertFalse(view.run_action(None, view.ACT_NOW, A))
        self.assertFalse(view.run_action(bbs, 'drop', A))
        bbs.fwd_now.assert_called_once_with(A)


class TestPendingFlagsOneList(unittest.TestCase):
    def test_queue_prune_and_status_count_the_same_flags(self):
        """ CLEANUP>R39: the status overview and _prune_done_fwd_q used two copies of the pending flags """
        from bbs import bbs_main, bbs_status
        self.assertIs(bbs_main.BBS.FWD_Q_PENDING, bbs_status.PENDING_FLAGS)


if __name__ == '__main__':
    unittest.main()

