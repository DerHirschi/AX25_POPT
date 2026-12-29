"""PRIO 154 T3 (R80, bbs_forward.md 3.8.1, SECURITY>BBS-116): one automatic reroute after a refusal - written by
DEV-Testwache BEFORE the build, from the spec text (KOORDINATION>TESTWACHE-152). Until the build they skip.

Seams (names of DEV-BBS, BBS>TESTWACHE-29):
  BBS.fwd_refused(bid, fwd_id, partner) -> dict(result, to); result 'rerouted' | 'no_way' | 'once' | 'off' |
      'not_pn' | 'error'. The forward session calls ack_next_fwd_q(fwd_id, 'R') first, then fwd_refused, for an
      'R' that answers OUR proposal (FBB FS position, W0RLI code); it decides the rest
  pms_fwd_reroute (BID key, from_partner, to_partner, reason, ts) - the table of the spec (DB part: DEV-DB)
  _pms_cfg['fwd_auto_reroute'] - the switch (a real bool)
  core.security.get_security().audit('bbs', 'bbs_fwd_refused', call=, bid=, reason='fs_r', rerouted=, to=)
  core.security.get_security().call_state(port_id, call) != 0 - a blocked call is no candidate
  the 'rejected' sysop PN (bbs_spn_t_rejected) comes from fwd_refused (with its new line and the hour throttle)
Real parts: BBSConnection (FBB and W0RLI, harness of test_bbs_fwd_w0rli_flow), the real PN lookup
(_get_fwd_bbs_pn with the R: path), SQL_Database on in-memory SQLite (tests/db_fixtures). Invented calls only.
"""
import cli  # noqa: F401  (import order)
import logging
import sqlite3
import threading
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from tests.db_fixtures import make_memory_db
from tests.test_bbs_fwd_w0rli_flow import Box, FlowEnv, take

HAVE = hasattr(BBS, 'fwd_refused')
NEED = 'T3 not built yet: BBS.fwd_refused (bbs_forward.md 3.8.1)'
FBB_GREETING = b'[FBB-7.0.10-FHM$]\rMD2AAA BBS>\r'
SID_XR = '[XR-505c-HM$]'
BID = 'A1_MD1BBS'
NOW = 1798761600.0
REGIO = '#TST.DEU.EU'


def part(**kw):
    cfg = dict(pn_fwd=True, bl_fwd=True, pn_fwd_h_out=['DEU'])
    cfg.update(kw)
    return cfg


NET = {'MD2AAA': part(), 'MD3BBB': part(), 'MD4CCC': part()}       # the real lookup takes them in this order


# ============================================================ forward session: which answers reach fwd_refused
@unittest.skipUnless(HAVE, NEED)
class TestSessionTrigger(FlowEnv):
    def fbb(self, mails, fs):
        box = Box('MD2AAA', mails=mails)
        box.bbs.fwd_refused.return_value = {'result': 'no_way', 'to': ''}
        fwd, conn = self.master(box)
        self.feed(fwd, FBB_GREETING)
        take(conn)
        self.feed(fwd, fs)
        return box

    @staticmethod
    def refused(box):
        """ -> [(bid, fwd_id, partner)] """
        return [(c.args + tuple(c.kwargs.values()))[:3] for c in box.bbs.fwd_refused.call_args_list]

    def test_fbb_r_by_its_position_in_our_block(self):
        box = self.fbb([('P', 'MD3A', 'MD2AAA', 'MD4ABC', '61_MD1BBS'), ('P', 'MD3B', 'MD2AAA', 'MD4ABC', '62_MD1BBS'),
                        ('P', 'MD3C', 'MD2AAA', 'MD4ABC', '63_MD1BBS')], b'FS R+R\r')
        got = self.refused(box)
        self.assertEqual([g[0] for g in got], ['61_MD1BBS', '63_MD1BBS'])
        for g in got:
            self.assertEqual(g[1], g[0] + '-MD2AAA')        # fwd_id of OUR row
            self.assertEqual(g[2], 'MD2AAA')                # the session's call, never a call from a text
        self.assertEqual(box.acks['61_MD1BBS'], 'R')        # the refused row keeps flag R (history)

    def test_no_refusal_answers_never_trigger(self):
        mails = [('P', f'MD3{c}', 'MD2AAA', 'MD4ABC', f'7{n}_MD1BBS') for n, c in enumerate('ABCDE')]
        box = self.fbb(mails, b'FS -=HE+\r')                  # have it, later, held, error, accepted
        box.bbs.fwd_refused.assert_not_called()

    def test_r_beyond_our_proposals_triggers_nothing(self):
        box = self.fbb([('P', 'MD3A', 'MD2AAA', 'MD4ABC', '81_MD1BBS')], b'FS +RR\r')   # we proposed one
        box.bbs.fwd_refused.assert_not_called()

    def test_w0rli_rej_code(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', '91_MD1BBS')])
        box.bbs.fwd_refused.return_value = {'result': 'rerouted', 'to': 'MD3BBB'}
        fwd, conn = self.master(box)
        self.feed(fwd, f'{SID_XR}\rWelcome\rMD2XR>\r'.encode())
        self.feed(fwd, b'>\r')
        take(conn)
        self.feed(fwd, b'REJ\r>\r')
        self.assertEqual([(g[0], g[2]) for g in self.refused(box)], [('91_MD1BBS', 'MD2XR')])
        self.assertEqual(box.acks['91_MD1BBS'], 'R')

    def test_session_sends_no_second_rejected_pn(self):
        """ the rejected PN with its new line comes from fwd_refused (throttled there) - the session sends none """
        box = self.fbb([('P', 'MD3A', 'MD2AAA', 'MD4ABC', '65_MD1BBS')], b'FS R\r')
        self.assertNotIn('REJECTED MAIL', box.sysop)


# ============================================================ the BBS side on a real DB
class FakeSec:
    def __init__(self, blocked=()):
        self.blocked = set(blocked)
        self.audits = []

    def call_state(self, port_id, call, *args, **kwargs):
        return 2 if str(call).split('-')[0] in self.blocked else 0

    def audit(self, service, action, call='', ip='', **detail):
        self.audits.append(dict(detail, service=service, action=action, call=call))

    def __getattr__(self, name):                # every other check of the null security: allowed, nothing written
        from core.security.api import NullSecurity
        return getattr(NullSecurity(), name)


def header(path_calls):
    return ''.join(f'R:261231/12{n:02d}Z @:{c}.{REGIO} #:{n}\r\n' for n, c in enumerate(path_calls)).encode()


class _Box(unittest.TestCase):
    def setUp(self):
        from bbs import bbs_main
        self.cfg = mock.patch.object(bbs_main, 'POPT_CFG', mock.MagicMock(
            get_BBS_cfg=mock.Mock(return_value={}), get_stat_CFGs_by_typ=mock.Mock(return_value=['MD1ABC'])))
        self.cfg.start()
        self.addCleanup(self.cfg.stop)
        import core.security as security
        self.sec = FakeSec()
        self._old_sec = getattr(security, '_instance', None)
        security._instance = self.sec
        self.addCleanup(setattr, security, '_instance', self._old_sec)
        self.clock = [NOW]
        for target in ('time.time', 'bbs.bbs_main.time.time'):
            try:
                p = mock.patch(target, side_effect=lambda: self.clock[0])
                p.start()
                self.addCleanup(p.stop)
            except (AttributeError, ImportError):
                pass
        self.db = make_memory_db(with_data=False)
        self.b = self.box()

    def box(self, net=None, on=True):
        from tests.test_bbs_pn_route import box
        b = box(dict(NET if net is None else net))
        b._db = self.db
        b._pms_cfg['fwd_auto_reroute'] = on
        b.send_sysop_msg = mock.Mock()
        return b

    def mail(self, bid=BID, typ='P', to_call='MD7USR', to_bbs='MD7FAR', partner='MD2AAA', path=(), flag='R',
             subject='hello', from_call='MD5ABC'):
        conn = self.db.db.conn
        cur = conn.execute(
            "INSERT INTO pms_out_msg (BID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, to_bbs_call, size, "
            "subject, header, msg, time, utctime, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (bid, from_call, f'MD1BBS.{REGIO}', 'MD1BBS', to_call, f'{to_bbs}.{REGIO}', to_bbs, 10, subject,
             header(path), b'Hello\r\n', '2026-12-31 12:00:00', '2026-12-31 12:00:00', typ, 'F'))
        self.add_row(bid, cur.lastrowid, partner, flag, typ=typ, to_call=to_call, to_bbs=to_bbs, subject=subject,
                     from_call=from_call)
        conn.commit()
        return f'{bid}-{partner}'

    def add_row(self, bid, mid, partner, flag, typ='P', to_call='MD7USR', to_bbs='MD7FAR', subject='hello',
                from_call='MD5ABC'):
        self.db.db.conn.execute(
            "INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, to_bbs_call, "
            "fwd_bbs_call, size, subject, type, flag, try) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f'{bid}-{partner}', bid, mid, from_call, f'MD1BBS.{REGIO}', 'MD1BBS', to_call, f'{to_bbs}.{REGIO}',
             to_bbs, partner, 10, subject, typ, flag, 3))
        self.db.db.conn.commit()

    def sql(self, query, args=()):
        self.db.db.conn.execute(query, args)
        self.db.db.conn.commit()

    def rows(self, bid=BID):
        return {r[0]: (r[1], r[2]) for r in self.db.db.conn.execute(
            "SELECT fwd_bbs_call, flag, try FROM pms_fwd_q WHERE BID = ?;", (bid,))}

    def marks(self, bid=BID):
        try:
            return self.db.db.conn.execute(
                "SELECT BID, from_partner, to_partner, reason FROM pms_fwd_reroute WHERE BID = ?;", (bid,)).fetchall()
        except sqlite3.OperationalError as ex:
            self.fail(f'table pms_fwd_reroute (bbs_forward.md 3.8.1 Memory): {ex}')

    def refuse(self, fwd_id, partner='MD2AAA', b=None, bid=BID):
        res = (b or self.b).fwd_refused(bid, fwd_id, partner)
        res['rerouted'] = res.get('result') == 'rerouted'          # short form for the checks below
        return res


@unittest.skipUnless(HAVE, NEED)
class TestReroute(_Box):
    def test_r_gives_one_new_row_over_the_next_candidate(self):
        res = self.refuse(self.mail())
        self.assertTrue(res['rerouted'])
        self.assertEqual(res['to'], 'MD3BBB')
        self.assertEqual(self.rows(), {'MD2AAA': ('R', 3), 'MD3BBB': ('F', 0)})
        self.assertEqual(self.marks(), [(BID, 'MD2AAA', 'MD3BBB', 'fs_r')])

    def test_second_refusal_no_third_row(self):
        self.refuse(self.mail())
        self.sql("UPDATE pms_fwd_q SET flag = 'R' WHERE FWDID = ?;", (f'{BID}-MD3BBB',))
        res = self.refuse(f'{BID}-MD3BBB', 'MD3BBB')
        self.assertEqual(res['result'], 'once')
        self.assertEqual(sorted(self.rows()), ['MD2AAA', 'MD3BBB'])
        self.assertEqual(len(self.marks()), 1)

    def test_no_candidate_undeliverable(self):
        self.b = self.box({'MD2AAA': part(), 'MD3BBB': part(pn_fwd=False)})
        res = self.refuse(self.mail())
        self.assertEqual(res['result'], 'no_way')
        self.assertEqual(self.rows(), {'MD2AAA': ('R', 3)})
        self.assertEqual(self.marks(), [(BID, 'MD2AAA', '', 'fs_r')])     # the BID had its one try

    def test_path_partners_and_refusing_partner_never(self):
        res = self.refuse(self.mail(path=('MD3BBB', 'MD5ABC')))           # MD3BBB has it already (R: path)
        self.assertEqual(res['to'], 'MD4CCC')
        self.assertNotIn('MD3BBB', self.rows())

    def test_partner_with_a_row_of_this_bid_is_no_candidate(self):
        fwd_id = self.mail()
        mid = self.db.db.conn.execute("SELECT MID FROM pms_out_msg WHERE BID = ?;", (BID,)).fetchone()[0]
        self.add_row(BID, mid, 'MD3BBB', 'S-')                              # any flag
        self.assertEqual(self.refuse(fwd_id)['to'], 'MD4CCC')

    def test_blocked_partner_is_no_candidate(self):
        self.sec.blocked.add('MD3BBB')
        self.assertEqual(self.refuse(self.mail())['to'], 'MD4CCC')

    def test_refuser_of_this_bid_before_is_no_candidate(self):
        """ a partner that refused this BID before (its R row) is skipped, also when the mark is gone """
        fwd_id = self.mail()
        mid = self.db.db.conn.execute("SELECT MID FROM pms_out_msg WHERE BID = ?;", (BID,)).fetchone()[0]
        self.add_row(BID, mid, 'MD3BBB', 'R')
        self.assertEqual(self.refuse(fwd_id)['to'], 'MD4CCC')

    def test_only_pn(self):
        for n, typ in enumerate(('B', 'T')):
            bid = f'B{n}_MD1BBS'
            with self.subTest(typ=typ):
                res = self.refuse(self.mail(bid=bid, typ=typ, to_call='ALL', to_bbs='WW'), bid=bid)
                self.assertEqual(res['result'], 'not_pn')
                self.assertEqual(list(self.rows(bid)), ['MD2AAA'])
                self.assertEqual(self.marks(bid), [])

    def test_not_for_own_sysop_notes_local_or_unconfigured(self):
        cases = (('N1_MD1BBS', dict(subject='*** Forward error ***'), 'MD2AAA'),   # PoPT's own note: no loop
                 ('N2_MD1BBS', dict(to_bbs='MD1BBS'), 'MD2AAA'),                    # local delivery
                 ('N3_MD1BBS', dict(partner='MD9XXX'), 'MD9XXX'))                   # refuser not configured
        for bid, kw, partner in cases:
            with self.subTest(bid=bid):
                res = self.refuse(self.mail(bid=bid, **kw), partner, bid=bid)
                self.assertFalse(res['rerouted'])
                self.assertEqual(len(self.rows(bid)), 1)

    def test_switch_off_as_before(self):
        self.b = self.box(on=False)
        res = self.refuse(self.mail())
        self.assertEqual(res['result'], 'off')
        self.assertEqual(self.rows(), {'MD2AAA': ('R', 3)})
        self.assertEqual(self.marks(), [])

    def test_restart_keeps_the_mark(self):
        self.refuse(self.mail())
        self.sql("DELETE FROM pms_fwd_q WHERE FWDID = ?;", (f'{BID}-MD3BBB',))
        res = self.refuse(f'{BID}-MD2AAA', b=self.box())                  # a new BBS on the same DB
        self.assertFalse(res['rerouted'])
        self.assertEqual(list(self.rows()), ['MD2AAA'])

    def test_two_sessions_at_once_one_reroute(self):
        fwd_id = self.mail()
        boxes, out, gate = [self.box(), self.box()], [], threading.Barrier(2)

        def run(b):
            gate.wait()
            out.append(self.refuse(fwd_id, b=b))
        threads = [threading.Thread(target=run, args=(b,)) for b in boxes]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(sorted(r['rerouted'] for r in out), [False, True])
        self.assertEqual(sorted(self.rows()), ['MD2AAA', 'MD3BBB'])
        self.assertEqual(len(self.marks()), 1)

    def test_one_transaction_db_error_neither(self):
        """ the new queue row fails: no mark either (and the next refusal may try again) """
        fwd_id = self.mail()
        real = self.db.db.conn

        class Conn:
            def __getattr__(self, name):
                return getattr(real, name)

            def execute(self, sql, *a):
                if 'pms_fwd_q' in sql and sql.lstrip().upper().startswith('INSERT'):
                    raise sqlite3.OperationalError('disk I/O error (test)')
                return real.execute(sql, *a)

            def cursor(self):
                cur = real.cursor()
                outer = self

                class Cur:
                    def __getattr__(self, name):
                        return getattr(cur, name)

                    def execute(self, sql, *a):
                        if 'pms_fwd_q' in sql and sql.lstrip().upper().startswith('INSERT'):
                            raise sqlite3.OperationalError('disk I/O error (test)')
                        return cur.execute(sql, *a)
                return Cur()
        self.db.db.conn = Conn()
        try:
            logging.disable(logging.CRITICAL)
            res = self.refuse(fwd_id)
        finally:
            logging.disable(logging.NOTSET)
            self.db.db.conn = real
        self.assertEqual(res['result'], 'error')
        self.assertEqual(list(self.rows()), ['MD2AAA'])
        self.assertEqual(self.marks(), [])

    def test_never_changes_config_or_paths(self):
        before = (repr(self.b._fwd_cfg), repr(self.b._pms_cfg))
        self.refuse(self.mail())
        self.assertEqual((repr(self.b._fwd_cfg), repr(self.b._pms_cfg)), before)
        self.assertEqual(self.db.db.conn.execute("SELECT COUNT(*) FROM fwdPaths;").fetchone()[0], 0)


@unittest.skipUnless(HAVE, NEED)
class TestReport(_Box):
    def test_audit_without_subject_or_text(self):
        self.refuse(self.mail(subject='secret plans'))
        a = [x for x in self.sec.audits if x['action'] == 'bbs_fwd_refused']
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]['service'], a[0]['call'], a[0]['bid'], a[0]['reason'], a[0]['rerouted'], a[0]['to']),
                         ('bbs', 'MD2AAA', BID, 'fs_r', 'yes', 'MD3BBB'))
        self.assertNotIn('secret', repr(a))
        self.assertNotIn('MD7USR', repr(a))

    def test_log_lines(self):
        with self.assertLogs('BBS', 'INFO') as cm:
            self.refuse(self.mail())
        self.assertTrue(any(f'Refused by MD2AAA: {BID} rerouted over MD3BBB' in m for m in cm.output), cm.output)
        self.sql("UPDATE pms_fwd_q SET flag = 'R' WHERE FWDID = ?;", (f'{BID}-MD3BBB',))
        with self.assertLogs('BBS', 'INFO') as cm:
            self.refuse(f'{BID}-MD3BBB', 'MD3BBB')
        self.assertTrue(any(f'Refused by MD3BBB: {BID} already rerouted once (undeliverable)' in m
                            for m in cm.output), cm.output)
        self.b = self.box({'MD2AAA': part()})
        with self.assertLogs('BBS', 'INFO') as cm:
            self.refuse(self.mail(bid='C1_MD1BBS'), bid='C1_MD1BBS')
        self.assertTrue(any('Refused by MD2AAA: C1_MD1BBS no other way (undeliverable)' in m for m in cm.output),
                        cm.output)

    def pn_texts(self):
        return [str(c.kwargs.get('msg', c.args[1] if len(c.args) > 1 else '')) for c in
                self.b.send_sysop_msg.call_args_list]

    def test_rejected_pn_with_the_new_line(self):
        self.refuse(self.mail())
        texts = self.pn_texts()
        self.assertEqual(len(texts), 1)
        self.assertIn('rerouted over md3bbb', texts[0].lower())             # the spec quotes the content, not the case

    def test_pn_throttled_per_partner_and_hour(self):
        for n in range(4):
            bid = f'D{n}_MD1BBS'
            self.refuse(self.mail(bid=bid), bid=bid)
            self.clock[0] += 60
        self.assertEqual(len(self.pn_texts()), 1)                       # one PN an hour per partner
        self.clock[0] += 3600
        bid = 'D9_MD1BBS'
        self.refuse(self.mail(bid=bid), bid=bid)
        texts = self.pn_texts()
        self.assertEqual(len(texts), 2)
        self.assertIn('3', texts[1])                                    # "and 3 more" (refusals in between)


if __name__ == '__main__':
    unittest.main()
