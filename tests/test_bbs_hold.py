"""
R41 held mails (sketch SKIZZE_HELD_MAILS, released by the user): reasons at every place a mail is held, the facade
bbs_hold.BBSHold (list / view / apply / log / counts over the DEV-DB functions bbs_hold_*) and
BBS.held_summary() from memory. Calls invented (MD<n>xxx).
"""
import logging
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order)
from bbs import bbs_hold as bh
from bbs.bbs_constant import FWD_RESP_HLD
from test_bbs_passive_fwd import Base, FakeBBS, OWN, SID_B1, bin_mail, mail_text


class FakeHoldDB:
    """ The DEV-DB contract (DEV-BBS post to DEV-DB, R41): rows as tuples, apply only from the starting flag """
    START = {'release': 'H', 'discard': 'H', 'restore': 'DL'}
    END = {'release': '$', 'discard': 'DL', 'restore': 'H'}

    def __init__(self):
        self.rows = {}          # bid -> dict
        self.log = []
        self.calls = []

    def add(self, msgid, bid, frm='MD3USR', frm_bbs='MD3BBS', to='MD1ABC', to_bbs='MD1BOX', typ='P',
            subject='Test', size=100, reason='passive_pn', rx_time='2026-12-21 22:40:00', header=b'', msg=b'x\r',
            flag='H'):
        self.rows[bid] = dict(msgid=msgid, bid=bid, frm=frm, frm_bbs=frm_bbs, to=to, to_bbs=to_bbs, typ=typ,
                              subject=subject, size=size, reason=reason, rx_time=rx_time, header=header, msg=msg,
                              path='', flag=flag)

    def _tuple(self, r, full=False):
        t = (r['msgid'], r['bid'], r['frm'], r['frm_bbs'], r['to'], r['to_bbs'], r['typ'], r['subject'], r['size'],
             r['reason'], r['rx_time'])
        return t + (r['header'], r['msg'], r['path'], r['flag']) if full else t

    def bbs_hold_list(self, limit=200):
        self.calls.append(('list', limit))
        return [self._tuple(r) for r in sorted(self.rows.values(), key=lambda r: r['msgid']) if r['flag'] == 'H']

    def bbs_hold_get(self, bid):
        r = self.rows.get(bid)
        return self._tuple(r, full=True) if r and r['flag'] in ('H', 'DL') else None

    def bbs_hold_apply(self, bids, action, by_call, via):
        self.calls.append(('apply', list(bids), action, by_call, via))
        done = []
        for bid in bids:
            r = self.rows.get(bid)
            if not r or r['flag'] != self.START[action]:
                continue
            last = [e[3] for e in self.log if e[1] == bid]
            if action == 'restore' and (not last or last[-1] != 'discard'):
                continue
            r['flag'] = self.END[action]
            self.log.append((0, bid, r['msgid'], action, r['reason'], by_call, via))
            done.append(bid)
        return done

    def bbs_hold_log_list(self, limit=100):
        return list(reversed(self.log))[:limit]

    def bbs_hold_counts(self):
        held = [r for r in self.rows.values() if r['flag'] == 'H']
        if not held:
            return (0, 0, 0, None)
        return (len(held), sum(r['typ'] == 'P' for r in held), sum(r['typ'] == 'B' for r in held),
                min(r['rx_time'] for r in held))

    def bbs_hold_log_prune(self, days):
        return 0


class TestReasons(unittest.TestCase):

    def test_rule_reason(self):
        bbs = MagicMock()
        bbs.reject_rule_index.return_value = 2
        self.assertEqual(bh.rule_reason(bbs, {}), 'rule:3')            # shown 1-based
        for bad in (None, True, -1, 'x', MagicMock()):
            bbs.reject_rule_index.return_value = bad
            self.assertEqual(bh.rule_reason(bbs, {}), 'rule')
        bbs.reject_rule_index.side_effect = RuntimeError('cfg')
        self.assertEqual(bh.rule_reason(bbs, {}), 'rule')              # display only: no exception
        self.assertEqual(bh.rule_reason(object(), {}), 'rule')

    def test_passive_reason_order(self):
        bbs = MagicMock()
        bbs.reject_rule_index.return_value = 0
        bbs.check_reject_tab.return_value = FWD_RESP_HLD
        self.assertEqual(bh.passive_reason(bbs, {}, crc16=False), 'rule:1')   # the sysop's rule first
        bbs.check_reject_tab.return_value = ''
        self.assertEqual(bh.passive_reason(bbs, {}, crc16=False), 'no_crc')
        self.assertEqual(bh.passive_reason(bbs, {}, crc16=True), 'passive_pn')

    def test_reason_parts(self):
        self.assertEqual(bh.reason_parts('rule:12'), ('rule', '12'))
        self.assertEqual(bh.reason_parts('rule'), ('rule', ''))
        self.assertEqual(bh.reason_parts('no_crc'), ('no_crc', ''))
        for old in ('', None, 'rule:0', 'rule:x', '\x1b[2J', 'other'):
            self.assertEqual(bh.reason_parts(old), ('old', ''))
        for code in ('rule:99999', 'passive_pn', 'no_crc'):
            self.assertLessEqual(len(code), bh.REASON_MAX)


class TestRejectRuleIndex(unittest.TestCase):

    def _bbs(self, tab):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._pms_cfg = {'reject_tab': tab}
        return bbs

    def test_index_only_for_hold_rules(self):
        tab = [dict(msg_typ='B', to_call='SPAM', r_h='R'), dict(msg_typ='B', to_call='DX', r_h='H'),
               dict(msg_typ='P', from_call='MD5XYZ', r_h='H')]
        bbs = self._bbs(tab)
        msg = dict(message_type='B', receiver='DX', bid_mid='1_MD5BB', message_size='10')
        with mock.patch('bbs.bbs_main.BBS_LOG'):
            self.assertEqual(bbs.check_reject_tab(msg), 'H')
            self.assertEqual(bbs.reject_rule_index(msg), 1)
            spam = dict(msg, receiver='SPAM')
            self.assertEqual(bbs.check_reject_tab(spam), 'R')
            self.assertIsNone(bbs.reject_rule_index(spam))
            none = dict(msg, receiver='OTHER')
            self.assertEqual(bbs.check_reject_tab(none), '')
            self.assertIsNone(bbs.reject_rule_index(none))
            pn = dict(message_type='P', sender='MD5XYZ', receiver='MD1ABC', bid_mid='2_MD5BB', message_size='10')
            self.assertEqual(bbs.reject_rule_index(pn), 2)


class TestActiveProposal(unittest.TestCase):

    def _conn(self, rej):
        from bbs.bbs_fwd_connection import BBSConnection
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._rx_msg_header = {}
        c._bbs = MagicMock()
        c._bbs.check_reject_tab.return_value = rej
        c._bbs.reject_rule_index.return_value = 4
        c._bbs.is_bid_in_db.return_value = '+'
        c._bbs.insert_incoming_fwd_bid.return_value = True
        return c

    def test_held_proposal_carries_the_rule(self):
        c = self._conn(FWD_RESP_HLD)
        msg = dict(message_type='B', bid_mid='7_MD5BB', receiver='DX', sender='MD5XYZ')
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertEqual(c._check_rx_proposal(msg, 'T '), FWD_RESP_HLD)
        self.assertEqual(c._rx_msg_header['7_MD5BB']['hold_reason'], 'rule:5')

    def test_taken_proposal_has_no_reason(self):
        c = self._conn('')
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        c._check_rx_proposal(dict(message_type='B', bid_mid='8_MD5BB', receiver='DX'), 'T ')
        self.assertNotIn('hold_reason', c._rx_msg_header['8_MD5BB'])


class TestHeldInPmsMode(unittest.TestCase):
    """ R41 (DEV-Koordination): a held mail gets flag H also with the forward off (PMS mode), never visible """

    def _parse(self, hold, enable_fwd):
        from bbs.bbs_fwd_connection import BBSConnection
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._bbs = MagicMock()
        c._db = MagicMock()
        c._userDB = MagicMock()
        c._rx_msg_header = {'9_MD5BB': dict(bid_mid='9_MD5BB', message_type='B', hold=hold)}
        with mock.patch('bbs.bbs_fwd_connection.parse_rx_mail', return_value=('9_MD5BB', [], 'MD5XYZ@MD5BB', b'x')), \
                mock.patch('bbs.bbs_fwd_connection.POPT_CFG') as cfg:
            cfg.get_BBS_cfg.return_value = {'enable_fwd': enable_fwd}
            logging.disable(logging.CRITICAL)
            try:
                c._parse_msg(b'x')
            finally:
                logging.disable(logging.NOTSET)
        return c._db.bbs_insert_msg_fm_fwd.call_args[0][0].get('flag')

    def test_flags(self):
        self.assertEqual(self._parse(hold=True, enable_fwd=False), 'H')
        self.assertEqual(self._parse(hold=True, enable_fwd=True), 'H')
        self.assertEqual(self._parse(hold=False, enable_fwd=True), '$')
        self.assertIsNone(self._parse(hold=False, enable_fwd=False))       # PMS: stays local as before


class TestPassiveReasons(Base):

    def test_private_without_crc(self):
        air = self.session([b'FA P MD5USR ' + OWN.encode() + b' MD6USR 701_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'701_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual((bbs.inserted[0]['flag'], bbs.inserted[0]['hold_reason']), ('H', 'no_crc'))

    def test_private_with_crc_is_the_switch(self):
        air = self.session([b'FA P MD5USR ' + OWN.encode() + b' MD6USR 702_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'702_MD2AAA'), b1=True)], sid_a=SID_B1, sid_b=SID_B1)
        bbs, _p = self.run_air(air)
        self.assertEqual((bbs.inserted[0]['flag'], bbs.inserted[0]['hold_reason']), ('H', 'passive_pn'))

    def test_rule(self):
        air = self.session([b'FA B MD5USR WW T2 703_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'703_MD2AAA'), b1=True)], sid_a=SID_B1, sid_b=SID_B1)
        fake = FakeBBS(rej={'703_MD2AAA': FWD_RESP_HLD})
        fake.reject_rule_index = lambda msg: 0
        bbs, _p = self.run_air(air, fake)
        self.assertEqual(bbs.inserted[0]['hold_reason'], 'rule:1')

    def test_not_held_no_reason(self):
        air = self.session([b'FA B MD5USR WW TEST 704_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'704_MD2AAA'), b1=True)], sid_a=SID_B1, sid_b=SID_B1)
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted[0]['flag'], '$')
        self.assertNotIn('hold_reason', bbs.inserted[0])


class TestCleanBody(unittest.TestCase):

    def test_control_bytes(self):
        raw = b'Zeile\x1b[2J\r\n\tTab\x07\x7f\x9b\xe4\x00'
        self.assertEqual(bh.clean_body(raw), b'Zeile?[2J\r\n\tTab???\xe4?')
        self.assertEqual(bh.clean_body(None), b'')
        self.assertEqual(bh.clean_body('a\x1bb'), b'a?b')


class TestFacade(unittest.TestCase):

    def setUp(self):
        self.db = FakeHoldDB()
        self.db.add(1, '11_MD3BB', subject='Treffen\x1b[2J am Samstag', frm='MD3\x07USR')
        self.db.add(2, '12_MD5BB', typ='B', to='ALLE', to_bbs='EU', reason='rule:3', rx_time='2026-12-22 01:12:00')
        self.db.add(3, '13_MD6BB', typ='B', reason='', rx_time='')
        self.hold = bh.BBSHold(self.db)

    def test_list_numbered_and_clean(self):
        rows = self.hold.list()
        self.assertEqual([r['nr'] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0]['subject'], 'Treffen?[2J am Samstag')
        self.assertEqual(rows[0]['frm'], 'MD3?USR@MD3BBS')
        self.assertEqual((rows[1]['reason'], rows[1]['reason_arg'], rows[1]['to']), ('rule', '3', 'ALLE@EU'))
        self.assertEqual(rows[2]['reason'], 'old')
        self.assertIsNone(rows[2]['rx_ts'])
        self.assertIsInstance(rows[1]['rx_ts'], float)
        self.hold.list(5000)
        self.assertEqual(self.db.calls[-1], ('list', 1000))                    # capped

    def test_view_cleans_and_shows_old_rows(self):
        self.db.add(4, '14_MD6BB', header=b'Alt\r\nR:261201/1200Z @:MD6BBS\r\n\r\nText ohne Leerzeile\x1b\r', msg=b'',
                    subject='Alt')
        v = self.hold.view('14_MD6BB')
        self.assertIn(b'Text ohne Leerzeile?', v['body'])                       # display_body + clean
        self.assertIsNone(self.hold.view('99_NONE'))

    def test_apply(self):
        with mock.patch.object(bh, 'logger'):
            self.assertEqual(self.hold.apply(['11_MD3BB', '11_MD3BB', '', '12_MD5BB'], 'release', 'MD1SYS', 'BOX'),
                             ['11_MD3BB', '12_MD5BB'])
            self.assertEqual(self.hold.apply(['11_MD3BB'], 'release', 'MD1SYS', 'GUI'), [])   # already released
            self.assertEqual(self.hold.apply(['13_MD6BB'], 'discard', 'MD1\x1bSYS-LONGCALLX', 'NODE'), ['13_MD6BB'])
            self.assertEqual(self.db.calls[-1][3], 'MD1?SYS-LONG')               # cleaned, at most 12
            self.assertEqual(self.hold.apply(['13_MD6BB'], 'restore', 'GUI', 'GUI'), ['13_MD6BB'])
            self.assertEqual(self.hold.apply(['12_MD5BB'], 'restore', 'GUI', 'GUI'), [])  # released, not discarded
        for bad in (('x', 'BOX'), ('release', 'TELNET')):
            with self.assertRaises(ValueError):
                self.hold.apply(['11_MD3BB'], *(bad[0], 'MD1SYS', bad[1]))
        self.assertEqual(self.hold.apply([], 'release', 'MD1SYS', 'BOX'), [])
        log = self.hold.log()
        self.assertEqual([e['action'] for e in log], ['restore', 'discard', 'release', 'release'])
        self.assertEqual(log[0]['reason'], 'old')

    def test_counts(self):
        c = self.hold.counts()
        self.assertEqual((c['count'], c['pn'], c['bl']), (3, 1, 2))
        self.assertEqual(bh.BBSHold(lambda: self.db).counts()['count'], 3)      # a getter works too

    def test_no_db(self):
        with self.assertRaises(RuntimeError):
            bh.BBSHold(lambda: None).list()


class TestHeldSummary(unittest.TestCase):

    def _bbs(self, db):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._db = db
        return bbs

    def test_from_memory_after_the_worker_count(self):
        db = FakeHoldDB()
        db.add(1, '21_MD3BB')
        db.add(2, '22_MD3BB', typ='B', rx_time='2026-12-20 10:00:00')
        bbs = self._bbs(db)
        self.assertEqual(bbs.held_summary()['count'], 0)                       # not counted yet: no hint
        bbs._held_counts_task()
        s = bbs.held_summary()
        self.assertEqual((s['count'], s['pn'], s['bl']), (2, 1, 1))
        self.assertIsInstance(s['oldest_ts'], float)
        guard = MagicMock()
        bbs._db = guard
        bbs.held_summary()
        self.assertEqual(guard.mock_calls, [])                                   # never the DB

    def test_db_without_hold_functions(self):
        bbs = self._bbs(object())
        bbs._held_counts_task()
        self.assertEqual(bbs.held_summary(), dict(count=0, pn=0, bl=0, oldest_ts=None))

    def test_count_error_keeps_the_last(self):
        db = FakeHoldDB()
        db.add(1, '23_MD3BB')
        bbs = self._bbs(db)
        bbs._held_counts_task()
        db.bbs_hold_counts = MagicMock(side_effect=RuntimeError('db gone'))
        with mock.patch('bbs.bbs_main.BBS_LOG'):
            bbs._held_counts_task()
        self.assertEqual(bbs.held_summary()['count'], 1)


if __name__ == '__main__':
    unittest.main()
