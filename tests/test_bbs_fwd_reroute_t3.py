"""PRIO 154 T3 (bbs_forward.md 3.8.1, SECURITY>BBS-116): one automatic reroute after a refusal - BBS side against
the DB interface of DEV-DB (a fake here: bbs_reroute_take is the atomic INSERT on the BID). Invented calls."""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_fwd_reroute as rr
from bbs.bbs_passive_fwd import MARK_HEARD

OWN = 'MD0AAA'
A, B, C, D = 'MD1BBB', 'MD2CCC', 'MD3DDD', 'MD4EEE'


class FakeDB:
    def __init__(self):
        self.marks, self.rows, self.in_marks, self.fail = {}, {}, {}, False
        self.out = {}
        self._lock = threading.Lock()

    def bbs_get_out_msg_for_GUI(self, bid):
        msg = self.out.get(bid)
        if msg is None:
            return []
        return [(7, bid, 'MD5FFF', 'MD5FFF.#X.DEU.EU', 'MD5FFF', msg.get('to', 'MD6GGG'), msg.get('at', 'MD9ZZZ.#Y.DEU.EU'),
                 msg.get('at', 'MD9ZZZ').split('.')[0], 100, msg.get('subject', 'hello'), b'', b'', '', '', '', msg.get('typ', 'P'), 'F')]

    def bbs_get_in_marks(self, bid):
        return self.in_marks.get(bid, [])

    def bbs_reroute_get(self, bid):
        return self.marks.get(bid)

    def bbs_fwd_q_partners(self, bid):
        return list(self.rows.get(bid, []))

    def bbs_reroute_take(self, bid, frm, to, reason, ts):
        if self.fail:
            return 'error'
        with self._lock:
            if bid in self.marks:
                return 'known'
            self.marks[bid] = dict(bid=bid, from_partner=frm, to_partner=to, reason=reason, ts=ts)
            if to:
                self.rows.setdefault(bid, []).append((to, 'F'))
            return 'ok'


class FakeBBS:
    def __init__(self, order=(A, B, C, D), on=True):
        self._db = FakeDB()
        self._pms_cfg = {'user': OWN, 'fwd_auto_reroute': on}
        self._fwd_cfg = {c: {'pn_fwd': True, 'port_id': 0} for c in (A, B, C, D)}
        self.order, self.blocks, self.path = list(order), [], []
        self.pns, self.rebuilt, self.lookups = [], 0, []

    def get_db(self):
        return self._db

    def _global_block_list(self, *_keys):
        return list(self.blocks)

    def _path_and_heard(self, _msg):
        return list(self.path)

    def _get_fwd_bbs_pn(self, msg, skip=()):
        self.lookups.append(tuple(skip))
        return next((c for c in self.order if c not in skip), '')

    def send_sysop_msg(self, topic, msg):
        self.pns.append((topic, msg))

    def _build_new_fwd_Q(self):
        self.rebuilt += 1


class _Sec:
    def __init__(self, banned=()):
        self.banned, self.audits = set(banned), []

    def call_state(self, _port, call):
        return 2 if call in self.banned else 0

    def audit(self, service, action, **kw):
        self.audits.append((service, action, kw))


class TestReroute(unittest.TestCase):
    def setUp(self):
        self.sec = _Sec()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.bbs = FakeBBS()
        self.bbs._db.out['1_MD5FFF'] = {}
        self.bbs._db.rows['1_MD5FFF'] = [(A, 'R')]

    def refuse(self, partner=A, bid='1_MD5FFF', now=1000.0):
        return rr.refused(self.bbs, bid, f'{bid}-{partner}', partner, now=now)

    def test_one_new_row_over_the_next_candidate(self):
        out = self.refuse()
        self.assertEqual(out, dict(result=rr.REROUTED, to=B))
        self.assertEqual(self.bbs._db.rows['1_MD5FFF'], [(A, 'R'), (B, 'F')])
        self.assertEqual(self.bbs._db.marks['1_MD5FFF']['from_partner'], A)
        self.assertEqual(self.bbs.rebuilt, 1)
        self.assertEqual(self.sec.audits, [('bbs', 'bbs_fwd_refused',
                                            dict(call=A, bid='1_MD5FFF', reason='fs_r', rerouted='yes', to=B))])
        self.assertEqual(len(self.bbs.pns), 1)
        self.assertIn(B, self.bbs.pns[0][1])

    def test_second_refusal_no_third_row(self):
        self.refuse()
        out = self.refuse(partner=B, now=1001.0)
        self.assertEqual(out['result'], rr.ONCE)
        self.assertEqual(self.bbs._db.rows['1_MD5FFF'], [(A, 'R'), (B, 'F')])

    def test_two_sessions_at_once_one_reroute(self):
        self.bbs._db.rows['1_MD5FFF'] = [(A, 'R'), (C, 'R')]
        real_get = self.bbs._db.bbs_reroute_get
        barrier = threading.Barrier(2)

        def slow_get(bid):
            res = real_get(bid)
            barrier.wait(2)             # both sessions read "no mark" before either writes
            return res
        self.bbs._db.bbs_reroute_get = slow_get
        outs = []
        threads = [threading.Thread(target=lambda p=p: outs.append(self.refuse(partner=p))) for p in (A, C)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(sorted(o['result'] for o in outs), [rr.ONCE, rr.REROUTED])
        self.assertEqual(sum(1 for _p, f in self.bbs._db.rows['1_MD5FFF'] if f == 'F'), 1)

    def test_skips_refuser_path_rows_and_blocked(self):
        self.bbs._db.rows['1_MD5FFF'] = [(A, 'R'), (B, 'S+')]
        self.bbs.path = [C]
        self.sec.banned = {D}
        self.assertEqual(self.refuse()['result'], rr.NO_WAY)
        self.assertEqual(self.bbs._db.marks['1_MD5FFF']['to_partner'], '')
        self.assertIn('no other way', self.bbs.pns[0][1].lower().replace('kein anderer weg', 'no other way'))

    def test_global_block_is_no_candidate(self):
        self.bbs.blocks = [B]
        self.assertEqual(self.refuse()['to'], C)

    def test_lookup_skips_refuser(self):
        self.refuse()
        self.assertIn(A, self.bbs.lookups[0])

    def test_never_bulletin_nts_sysop_note_passive(self):
        for name, setup in (('bulletin', lambda: self.bbs._db.out.update({'1_MD5FFF': {'typ': 'B'}})),
                            ('nts', lambda: self.bbs._db.out.update({'1_MD5FFF': {'typ': 'T'}})),
                            ('sysop note', lambda: self.bbs._db.out.update({'1_MD5FFF': {'subject': '*** x ***'}})),
                            ('passive', lambda: self.bbs._db.in_marks.update({'1_MD5FFF': [MARK_HEARD + C]}))):
            with self.subTest(name):
                self.setUp()
                setup()
                self.assertEqual(self.refuse()['result'], rr.NOT_PN)
                self.assertEqual(self.bbs._db.marks, {})
                self.assertEqual(len(self.bbs.pns), 1)              # today's PN
                self.assertEqual(self.sec.audits, [])

    def test_local_delivery_never(self):
        self.bbs._db.out['1_MD5FFF'] = {'at': OWN + '.#X.DEU.EU'}
        self.assertEqual(self.refuse()['result'], rr.NOT_PN)
        self.assertEqual(self.bbs._db.marks, {})

    def test_partner_not_configured_nothing(self):
        self.assertEqual(self.refuse(partner='MD7HHH')['result'], rr.NOT_PN)
        self.assertEqual(self.bbs._db.marks, {})

    def test_switch_off_as_before(self):
        self.bbs._pms_cfg['fwd_auto_reroute'] = False
        self.assertEqual(self.refuse()['result'], rr.OFF)
        del self.bbs._pms_cfg['fwd_auto_reroute']               # K1: a kept config without the key: off
        self.assertEqual(self.refuse()['result'], rr.OFF)
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(len(self.bbs.pns), 2)
        self.assertNotIn('\r', self.bbs.pns[0][1].split('\r', 2)[2])  # today's 3-line PN, nothing added

    def test_db_error_neither(self):
        self.bbs._db.fail = True
        self.assertEqual(self.refuse()['result'], rr.ERROR)
        self.assertEqual(self.bbs._db.rows['1_MD5FFF'], [(A, 'R')])
        self.assertEqual(len(self.bbs.pns), 1)
        self.assertEqual(self.bbs.rebuilt, 0)

    def test_db_without_interface_is_today(self):
        del FakeDB.bbs_reroute_take
        try:
            self.assertEqual(self.refuse()['result'], rr.ERROR)
        finally:
            FakeDB.bbs_reroute_take = _TAKE
        self.assertEqual(len(self.bbs.pns), 1)

    def test_pn_throttled_per_partner_and_hour(self):
        for n in range(4):
            bid = f'{n + 2}_MD5FFF'
            self.bbs._db.out[bid] = {}
            self.refuse(bid=bid, now=1000.0 + n)
        self.assertEqual(len(self.bbs.pns), 1)
        self.assertEqual(len(self.sec.audits), 4)                 # audit not throttled
        self.bbs._db.out['9_MD5FFF'] = {}
        self.refuse(bid='9_MD5FFF', now=1000.0 + rr.PN_THROTTLE_S)
        self.assertEqual(len(self.bbs.pns), 2)
        self.assertIn('3', self.bbs.pns[1][1].split('\r')[-1])    # "and 3 more"

    def test_audit_no_subject_no_address(self):
        self.bbs._db.out['1_MD5FFF'] = {'subject': 'secret words', 'to': 'MD6GGG'}
        self.refuse()
        text = repr(self.sec.audits)
        self.assertNotIn('secret', text)
        self.assertNotIn('MD6GGG', text)

    def test_fwdid_over_20_is_no_candidate(self):
        # DB>BBS-29: FWDID = <bid>-<partner>, at most 20 characters
        self.bbs._db.out['123456_MD5FFF'] = {}
        self.bbs._fwd_cfg['MD2CCC-15'] = {'pn_fwd': True}
        self.bbs.order = [A, 'MD2CCC-15', C]
        self.assertEqual(self.refuse(bid='123456_MD5FFF')['to'], C)

    def test_queue_without_partner_method(self):
        rows = [('x', '1_MD5FFF', '', '', '', '', A, 'P', '', '', 'R'), ('y', '1_MD5FFF', '', '', '', '', B, 'P', '',
                                                                          '', 'S+'), ('z', '2_X', '', '', '', '', C)]
        db = mock.Mock(spec=['pms_get_fwd_q_for_GUI'])
        db.pms_get_fwd_q_for_GUI.return_value = rows
        self.assertEqual(rr._q_partners(db, '1_MD5FFF'), [(A, 'R'), (B, 'S+')])

    def test_queue_build_error_stays_out_of_the_session(self):
        self.bbs._build_new_fwd_Q = mock.Mock(side_effect=AttributeError('no tasker'))
        self.assertEqual(self.refuse()['result'], rr.REROUTED)

    def test_never_raises(self):
        self.bbs._db.bbs_get_out_msg_for_GUI = mock.Mock(side_effect=RuntimeError('db gone'))
        self.assertEqual(self.refuse()['result'], rr.ERROR)
        self.assertEqual(len(self.bbs.pns), 1)


_TAKE = FakeDB.bbs_reroute_take


class TestCallers(unittest.TestCase):
    """ SECURITY>BBS-116 SOLL 1: the FS 'R' goes by OUR proposal at its position, never a BID the partner names """

    def conn(self):
        from bbs.bbs_fwd_connection import BBSConnection
        conn = BBSConnection.__new__(BBSConnection)
        conn._bbs, conn._db = mock.Mock(), mock.Mock()
        conn._logTag, conn._dest_bbs_call = 'T ', A
        conn._send_next_time, conn._tx_out_msg_by_bid = [], mock.Mock()
        conn._get_fwd_id = lambda bid: f'{bid}-{A}'
        return conn

    def test_fs_r_by_position(self):
        conn = self.conn()
        conn._tx_msg_BIDs = ['11_MD5FFF', '12_MD5FFF']
        conn._get_lines_fm_rx_buff = lambda *a, **k: [b'FS -R']
        self.assertTrue(conn._wait_f_accept_msg())
        conn._bbs.fwd_refused.assert_called_once_with('12_MD5FFF', f'12_MD5FFF-{A}', A)
        conn._bbs.send_sysop_msg.assert_not_called()          # the PN comes from fwd_refused now

    def test_fs_r_beyond_our_block_nothing(self):
        conn = self.conn()
        conn._tx_msg_BIDs = ['11_MD5FFF']
        conn._get_lines_fm_rx_buff = lambda *a, **k: [b'FS +RR']
        conn._wait_f_accept_msg()
        conn._bbs.fwd_refused.assert_not_called()               # answers without our proposal behind them


try:
    from sql_db import db_bbs_reroute as _db_rr  # noqa: F401  (DB part of DEV-DB, DB>BBS-29)
except ImportError:
    _db_rr = None


@unittest.skipUnless(_db_rr, 'pms_fwd_reroute (DEV-DB f29f0d9b5) not in this tree yet')
class TestRealTable(unittest.TestCase):
    """ against the real SQLite table of DEV-DB: one transaction, a second refusal no third row """

    def setUp(self):
        import cli  # noqa: F401  (import order)
        from db_fixtures import make_memory_db
        from test_db_bbs_fwd_move import BID, add_row, rows
        self.db, self.bid, self.rows = make_memory_db(), BID, rows
        add_row(self.db, A, flag='R')
        add_row(self.db, C, flag='R')
        sec = _Sec()
        p = mock.patch('core.security.get_security', lambda: sec)
        p.start()
        self.addCleanup(p.stop)
        self.bbs = FakeBBS()
        fake = self.bbs._db
        fake.out[BID] = {}
        real = self.db

        class Wrap:
            def __getattr__(self, name):
                return getattr(real, name)

            bbs_get_out_msg_for_GUI = staticmethod(fake.bbs_get_out_msg_for_GUI)
            bbs_get_in_marks = staticmethod(lambda bid: [])
        self.bbs._db = Wrap()

    def test_reroute_once_in_the_real_queue(self):
        out = rr.refused(self.bbs, self.bid, f'{self.bid}-{A}', A, now=1.0)
        self.assertEqual(out, dict(result=rr.REROUTED, to=B))
        got = self.rows(self.db)
        self.assertEqual(got[f'{self.bid}-{B}']['flag'], 'F')
        self.assertEqual(got[f'{self.bid}-{A}']['flag'], 'R')
        self.assertEqual(rr.refused(self.bbs, self.bid, f'{self.bid}-{C}', C, now=2.0)['result'], rr.ONCE)
        self.assertEqual(sorted(got), sorted(self.rows(self.db)))           # no third row


class TestFacade(unittest.TestCase):
    """ T3 facade fields for DEV-GUI, without a GUI: route_why.auto_reroute and the notes of bbs.fwd_queue_page """
    MARK = {'bid': '1_MD5FFF', 'from_partner': A, 'to_partner': B, 'reason': 'fs_r', 'ts': 5.0}

    def db(self, marks=None):
        db = mock.Mock(spec=['bbs_reroute_get', 'bbs_reroute_for'])
        marks = {self.MARK['bid']: self.MARK} if marks is None else marks
        db.bbs_reroute_get.side_effect = marks.get
        db.bbs_reroute_for.side_effect = lambda bids: {b: marks[b] for b in bids if b in marks}
        return db

    def test_auto_reroute(self):
        self.assertEqual(rr.auto_reroute(self.db(), '1_MD5FFF'), {'from': A, 'to': B, 'time': 5.0})
        self.assertIsNone(rr.auto_reroute(self.db(), '2_MD5FFF'))
        self.assertIsNone(rr.auto_reroute(None, '1_MD5FFF'))
        self.assertIsNone(rr.auto_reroute(mock.Mock(spec=[]), '1_MD5FFF'))          # DB without the interface

    def test_route_why_has_auto_reroute(self):
        from bbs.bbs_main import BBS
        box = BBS.__new__(BBS)
        box._db = self.db()
        self.assertEqual(box._auto_reroute_of('1_MD5FFF'), {'from': A, 'to': B, 'time': 5.0})
        import inspect
        self.assertIn('auto_reroute=self._auto_reroute_of(bid)', inspect.getsource(BBS.route_why))

    def test_row_notes(self):
        marks = rr.marks_for(self.db(), ['1_MD5FFF', '2_MD5FFF'])
        self.assertEqual(rr.row_note(marks, '1_MD5FFF', A, 'R'), {'refused_by': A})
        self.assertEqual(rr.row_note(marks, '1_MD5FFF', B, 'F'), {'rerouted_from': A})
        self.assertEqual(rr.row_note(marks, '1_MD5FFF', C, 'R'), {})                # another refusal: no note
        self.assertEqual(rr.row_note(marks, '2_MD5FFF', A, 'R'), {})

    def test_no_way_note_on_the_refused_row(self):
        marks = rr.marks_for(self.db({'1_MD5FFF': dict(self.MARK, to_partner='')}), ['1_MD5FFF'])
        self.assertEqual(rr.row_note(marks, '1_MD5FFF', A, 'R'), {'refused_by': A})
        self.assertEqual(rr.row_note(marks, '1_MD5FFF', '', 'F'), {})

    def test_marks_in_chunks_of_500(self):
        db = self.db({})
        rr.marks_for(db, [f'{i}_X' for i in range(1201)])
        self.assertEqual([len(c.args[0]) for c in db.bbs_reroute_for.call_args_list], [500, 500, 201])
        self.assertEqual(rr.marks_for(mock.Mock(spec=[]), ['1_X']), {})

    def test_queue_page_notes(self):
        import bbs.bbs_ui_port as bp
        from types import SimpleNamespace
        rows = [['1', '1_MD5FFF', 'x', 'y', 'z', 'w', A, 'P', 's', '1', 'R', ''],
                ['2', '1_MD5FFF', 'x', 'y', 'z', 'w', B, 'P', 's', '1', 'F', ''],
                ['3', '3_MD5FFF', 'x', 'y', 'z', 'w', C, 'P', 's', '1', 'F', '']]
        box = SimpleNamespace(get_active_fwd_q_tab=lambda active_only: rows, get_db=self.db)
        core = SimpleNamespace(get_bbs=lambda: box)
        with mock.patch.object(bp, '_in_core_round', lambda c, n, fnc, t: fnc()), \
                mock.patch.object(bp, '_store_queue', lambda c: setattr(c, bp.QUEUE_ATTR,
                                                                        getattr(c, bp.QUEUE_NEXT_ATTR))):
            bp._fwd_queue_load(core, True)
        page = bp._fwd_queue_page(core, newest_first=False)
        self.assertEqual(page['notes'], [{'refused_by': A}, {'rerouted_from': A}, {}])
        self.assertEqual(len(page['notes']), len(page['rows']))


class TestPrune(unittest.TestCase):
    def test_once_a_day_90_days(self):
        db = mock.Mock(spec=['bbs_reroute_cleanup'])
        db.bbs_reroute_cleanup.return_value = 3
        bbs = SimpleNamespace(get_db=lambda: db)
        day = 20000 * 86400.0
        self.assertEqual(rr.prune(bbs, day + 10), 3)
        db.bbs_reroute_cleanup.assert_called_once_with(day + 10 - 90 * 86400)
        self.assertEqual(rr.prune(bbs, day + 5000), 0)               # same day: nothing
        self.assertEqual(db.bbs_reroute_cleanup.call_count, 1)
        rr.prune(bbs, day + 86400)
        self.assertEqual(db.bbs_reroute_cleanup.call_count, 2)

    def test_no_db_or_no_interface_or_error(self):
        self.assertEqual(rr.prune(SimpleNamespace(get_db=lambda: None), 1.0), 0)
        self.assertEqual(rr.prune(SimpleNamespace(get_db=lambda: mock.Mock(spec=[])), 1.0), 0)
        db = mock.Mock(spec=['bbs_reroute_cleanup'])
        db.bbs_reroute_cleanup.side_effect = RuntimeError('x')
        self.assertEqual(rr.prune(SimpleNamespace(get_db=lambda: db), 1.0), 0)

    def test_a_cron_step(self):
        from bbs.bbs_main import BBS
        self.assertIn('fwd_reroute_prune', [n for n, _f in BBS._main_cron_steps(mock.MagicMock())])


class TestK1(unittest.TestCase):
    def test_new_install_on_kept_off(self):
        from bbs.bbs_cfg_compat import factory_new_install, new_key
        self.assertTrue(new_key(factory_new_install({}), 'fwd_auto_reroute'))
        self.assertFalse(new_key({}, 'fwd_auto_reroute'))
        self.assertFalse(new_key({'fwd_auto_reroute': 1}, 'fwd_auto_reroute'))


if __name__ == '__main__':
    unittest.main()
