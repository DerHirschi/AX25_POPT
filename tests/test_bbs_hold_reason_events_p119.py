"""PRIO 119 (user 28.12.): (a) the hold reason in words - in the BBS log (before only '..., held)') and in the
tooltip of the message center's way line, with the way to the release and to the switch or rule; (b) the BBS event
log of the core (bbs/bbs_events.py): forward, errors, blocks, hold, release, discard, restore, reject, passive
forward, import - kept in memory with a running number, filtered by kind, partner, severity and seq. The GUI view
comes with PRIO 120 (sketch). No Tk, invented calls MD<n>xxx."""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_passive_fwd as pft
from bbs import bbs_events as ev
from bbs import bbs_hold as bh
from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_help
from gui.msgcenter.center_win import hold_help


class TestReasonInWords(unittest.TestCase):
    def test_log_text(self):
        self.assertIn('private mail heard in the passive forward', bh.reason_log('passive_pn'))
        self.assertIn('passive_fwd_hold_p', bh.reason_log('passive_pn'))
        self.assertIn('reject rule 3 with action H', bh.reason_log('rule:3'))
        self.assertIn('without CRC16', bh.reason_log('no_crc'))
        self.assertIn('reason unknown', bh.reason_log(''))
        for code in ('rule:3', 'passive_pn', 'no_crc', '', 'kaputt'):
            with self.subTest(code):
                self.assertIn('release by the sysop', bh.reason_log(code))
                self.assertTrue(bh.reason_words(code).startswith('held: '))

    def test_gui_text_all_languages(self):
        for lang in range(11):
            get = lambda key: get_strTab(key, lang)        # noqa: E731
            with self.subTest(lang=lang):
                text = reason_help(get, 'passive_pn')
                self.assertIn(get('bbs_pf_hold'), text)                 # the switch by its label
                self.assertIn(get('passive_fwd_settings'), text)        # and its tab
                self.assertIn(get('mc_a_release'), text)                # the menu item of the release
                self.assertIn('3', reason_help(get, 'rule', '3'))
                self.assertIn(get('reject_settings'), reason_help(get, 'rule', '3'))
                self.assertNotIn('{}', reason_help(get, 'no_crc') + reason_help(get, 'old'))
        self.assertEqual(reason_help(lambda k: k, ''), '')

    def test_way_line_tooltip_only_for_held_mails(self):
        get = lambda key: get_strTab(key, 0)               # noqa: E731
        self.assertIn(get('bbs_pf_hold'), hold_help('hold', {'reason': 'passive_pn'}, {}, get))
        self.assertIn(get('bbs_hold_l_old').rstrip('.'), hold_help('hold', {}, {}, get))
        self.assertEqual(hold_help('bbs_pn', {'reason': 'passive_pn'}, {}, get), '')


class TestEventLog(unittest.TestCase):
    def test_add_and_query(self):
        log = ev.EventLog(size=5, clock=lambda: 100.0)
        for n in range(7):
            log.add('hold' if n % 2 else 'fwd_end', 'md2aaa' if n < 4 else 'MD3BBB', f'e{n}', bid=f'{n}_MD2AAA')
        res = log.query()
        self.assertEqual([e['seq'] for e in res['events']], [3, 4, 5, 6, 7])     # ring: the newest 5
        self.assertEqual((res['last_seq'], res['more']), (7, False))
        self.assertEqual({e['kind'] for e in res['events']}, {'fwd', 'hold'})      # fwd_end -> fwd
        self.assertEqual([e['seq'] for e in log.query(kinds=['hold'])['events']], [4, 6])
        self.assertEqual([e['seq'] for e in log.query(partner='md2aaa')['events']], [3, 4])
        self.assertEqual([e['seq'] for e in log.query(since_seq=5)['events']], [6, 7])
        part = log.query(limit=2)
        self.assertEqual(([e['seq'] for e in part['events']], part['more']), ([6, 7], True))
        self.assertEqual(log.query(kinds='hold,fwd')['events'][0]['seq'], 3)

    def test_clean_values(self):
        log = ev.EventLog()
        log.add('nonsense', 'MD2AAA\x1b[31m-123456789', 'a\r\nb' + 'x' * 500, bid=b'12_\x00MD2AAA', severity='?')
        [e] = log.query()['events']
        self.assertEqual((e['kind'], e['severity']), ('error', 'info'))
        self.assertTrue(e['text'].startswith('a??b') and len(e['text']) == ev.TEXT_MAX)
        self.assertLessEqual(len(e['partner']), ev.PARTNER_MAX)
        self.assertTrue(all(ch.isprintable() for ch in e['partner'] + e['bid'] + e['text']))

    def test_wrong_arguments(self):
        log = ev.EventLog()
        for kw in ({'kinds': ['nope']}, {'kinds': 5}, {'partner': 'X' * 13}, {'severity': 'loud'},
                   {'since_seq': -1}, {'since_seq': True}, {'limit': 0}, {'limit': ev.QUERY_MAX + 1}):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    log.query(**kw)

    def test_overview_events_go_in_too(self):
        st = BBSStatus()
        st.note_error('MD2AAA', 'connect timeout')
        st.block('MD2AAA')
        kinds = [e['kind'] for e in st.log.query()['events']]
        self.assertEqual(kinds, ['error', 'block'])


class TestFedByTheBBS(pft.Base):
    def box(self):
        b = object.__new__(BBS)
        b._logTag = 'T '
        return b

    def test_note_event_and_get_events(self):
        b = self.box()
        b.note_event('import', '', 'stored 3, failed 0, skipped 0')
        b.note_event('reject', 'MD2AAA', 'proposal refused by the reject table', '7_MD2AAA')
        self.assertEqual([e['kind'] for e in b.get_events()['events']], ['import', 'reject'])
        self.assertEqual(b.get_events(kinds=['reject'])['events'][0]['bid'], '7_MD2AAA')

    def test_note_event_never_raises(self):
        b = self.box()
        b._status = mock.Mock()
        b._status.log.add.side_effect = RuntimeError('x')
        with mock.patch('bbs.bbs_main.BBS_LOG'):
            b.note_event('hold', 'MD2AAA', 'x')

    def test_hold_actions(self):
        from db_fixtures import make_memory_db
        db = make_memory_db(all_states=True)
        b = self.box()
        b._db = db
        b.get_db = lambda: db
        held = [r[0] for r in db._send_query_bin("SELECT BID FROM pms_in_msg WHERE flag = 'H';", ())]
        self.assertTrue(held)
        b.get_hold().apply(held[:1], bh.ACT_RELEASE, 'MD1OWN', bh.VIAS[0])
        [e] = b.get_events()['events']
        self.assertEqual((e['kind'], e['bid']), ('release', held[0]))
        self.assertIn('by MD1OWN', e['text'])

    def test_passive_stored_and_held(self):
        fake = pft.FakeBBS()
        fake.events = []
        fake.note_event = lambda *a: fake.events.append(a)
        air = self.session([b'FB P MD5USR MD1OWN MD6USR 501_MD2AAA 300'], b'+',
                           [pft.mail_text(b'501_MD2AAA', b'x\r') + b'\x1a\r'])
        self.run_air(air, fake)
        kinds = [(a[0], a[1], a[3]) for a in fake.events]
        self.assertEqual(kinds, [('passive', pft.A, '501_MD2AAA'), ('hold', pft.A, '501_MD2AAA')])
        self.assertIn('without CRC16', fake.events[1][2])           # text forward: no CRC
        logged = ' '.join(str(c) for c in pft.pf.BBS_LOG.info.call_args_list)
        self.assertIn('501_MD2AAA held: heard in the passive forward without CRC16', logged)

    def test_forward_hold_and_reject(self):
        from bbs.bbs_constant import FWD_RESP_HLD
        from bbs.bbs_fwd_connection import BBSConnection
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = pft.A
        c._rx_msg_header = {}
        c._bbs = mock.Mock()
        c._bbs.check_reject_tab.side_effect = lambda m: {'1_MD2AAA': FWD_RESP_HLD, '2_MD2AAA': 'R'}.get(
            m.get('bid_mid'), '')
        c._bbs.is_bid_in_db.return_value = '+'
        c._bbs.insert_incoming_fwd_bid.return_value = True
        with mock.patch('bbs.bbs_fwd_connection.rule_reason', return_value='rule:2'), \
                mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            answers, _t = c._parse_header([b'FB P MD5USR MD1OWN MD6USR 1_MD2AAA 300',
                                           b'FB P MD5USR MD1OWN MD6USR 2_MD2AAA 300'])
        self.assertEqual(answers, 'HR')
        calls = [cl.args for cl in c._bbs.note_event.call_args_list]
        self.assertEqual([(k, p, b) for k, p, _t, b in calls], [('hold', pft.A, '1_MD2AAA'),
                                                                ('reject', pft.A, '2_MD2AAA')])
        self.assertIn('reject rule 2 with action H', calls[0][2])
        self.assertIn('held: reject rule 2', ' '.join(str(c) for c in log.info.call_args_list))


if __name__ == '__main__':
    unittest.main()
