"""PRIO 86 sketch 2.3a stage B (R50, KOORDINATION>BBS-86/87): route_why(bid) explains why a mail goes to a partner
from the real forward lookup run with a trace (quiet log, no sysop PN, nothing written); reroute(fwd_id, partner)
moves one waiting entry once to another partner that takes the mail. Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from bbs import bbs_route_why as rw
from bbs.bbs_center_facade import BbsCenterRead, BbsCenterWrite
from bbs.bbs_main import BBS
from cfg.string_tab_bbs import STR_TABLE_BBS
from tests.log_assert import assert_no_logs

HDR = b'Subject\rR:261224/0300Z @:MD7NOD.#BY.DEU.EU\r'


def out_row(bid='1_MD1BBS', typ='P', to='MD5XY', to_bbs='MD5BBS.#BY.DEU.EU', header=HDR, size=10):
    return (11, bid, 'MD1HST', 'MD1BBS', 'MD1BBS', to, to_bbs, to_bbs.split('.')[0], size, 'Subject', header,
            b'text', '', '', '', typ, 'F')


def q_row(partner, bid='1_MD1BBS', flag='F', typ='P'):
    return (f'{bid}-{partner}', bid, 'MD1HST', 'MD1BBS', 'MD5XY', 'MD5BBS', partner, typ, 'Subject', 10, flag, None)


def part(**kw):
    cfg = dict(pn_fwd=True, bl_fwd=True)
    cfg.update(kw)
    return cfg


def box(fwd_cfg, rows=(), queue=(), pms=None):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._fwd_cfg = fwd_cfg
    b._pms_cfg = dict(pms or {})
    b._fwd_BBS_q = {}
    b._fwd_connections = []
    b._db = mock.Mock()
    b._db.bbs_get_out_msg_for_GUI.return_value = list(rows)
    b._db.pms_get_fwd_q_for_GUI.return_value = list(queue)
    b._db.bbs_get_in_marks.return_value = []
    b._db.bbs_get_fwdPaths_mostCurrent.return_value = []
    b._db.bbs_get_fwdPaths_lowHop.return_value = []
    b.send_sysop_msg = mock.Mock()
    b._build_new_fwd_Q = mock.Mock()
    return b


CFG = {
    'MD2OFF': part(pn_fwd=False),
    'MD7NOD': part(pn_fwd_h_out=['EU']),            # on the R: path
    'MD3BLK': part(pn_fwd_h_out=['EU'], pn_fwd_not_call_out=['MD5XY']),
    'MD4HUB': part(pn_fwd_h_out=['DEU']),
    'MD6LAT': part(pn_fwd_h_out=['EU']),
}


def by_partner(res):
    return {c['partner']: c['reason'] for c in res['candidates']}


class TestRouteWhyPn(unittest.TestCase):
    def test_rule_and_the_others_with_their_reason(self):
        b = box(CFG, [out_row()], [q_row('MD4HUB')])
        with assert_no_logs(self, 'BBS', 'INFO'):
            res = b.route_why('1_MD1BBS')
        self.assertEqual((res['partner'], res['reason'], res['rule'], res['arg']), ('MD4HUB', 'rule', 'rule_h', 'DEU'))
        self.assertEqual(by_partner(res), {'MD2OFF': rw.PN_OFF, 'MD7NOD': rw.ON_PATH, 'MD3BLK': rw.CALL_BLOCK,
                                           'MD6LAT': rw.AFTER_PICK})
        self.assertEqual(res['picks'], ['MD4HUB'])
        self.assertEqual(res['queued'][0]['fwd_id'], '1_MD1BBS-MD4HUB')
        b._db.bbs_fwd_q_move.assert_not_called()
        b.send_sysop_msg.assert_not_called()
        # the explanation is the lookup itself: the real forward gives the same partner
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            self.assertEqual(b._get_fwd_bbs_pn(rw.lookup_msg(out_row())), 'MD4HUB')

    def test_direct_wins(self):
        cfg = dict(MD5BBS=part(), **CFG)               # the lookup goes in the order of the partner list
        res = box(cfg, [out_row()], [q_row('MD5BBS')]).route_why('1_MD1BBS')
        self.assertEqual((res['reason'], res['rule']), ('direct', 'direct'))

    def test_queued_elsewhere_is_manual(self):
        res = box(CFG, [out_row()], [q_row('MD6LAT')]).route_why('1_MD1BBS')
        self.assertEqual((res['partner'], res['reason']), ('MD6LAT', 'manual'))
        self.assertEqual(res['picks'], ['MD4HUB'])

    def test_auto_path_with_via(self):
        cfg = {'MD2OFF': part(pn_fwd=False), 'MD3NOA': part(), 'MD4AUT': part(pn_fwd_auto_path=True)}
        b = box(cfg, [out_row()], [q_row('MD4AUT')], pms={'pn_auto_path': 1})
        b._db.bbs_get_fwdPaths_mostCurrent.return_value = [('MD3NOA', 1, 'MD3NOA>MD5BBS'),
                                                            ('MD4AUT', 2, 'MD4AUT>MD8X>MD5BBS')]
        with assert_no_logs(self, 'BBS', 'INFO'):
            res = b.route_why('1_MD1BBS')
        self.assertEqual((res['reason'], res['via'], res['hops'], res['arg']),
                         ('auto_path', 'MD4AUT>MD8X>MD5BBS', 2, 'most current'))
        self.assertEqual(by_partner(res)['MD3NOA'], rw.NO_AUTO_PATH)

    def test_auto_path_off(self):
        res = box({'MD3NOA': part()}, [out_row()], []).route_why('1_MD1BBS')
        self.assertEqual((res['partner'], res['reason']), ('', 'manual'))
        self.assertEqual(by_partner(res), {'MD3NOA': rw.NO_RULE})

    def test_balance(self):
        cfg = {'MD3SLO': part(pn_fwd_h_out=['EU'], fwd_balance_pn=True),
               'MD4FST': part(pn_fwd_h_out=['EU'], fwd_balance_pn=True)}
        b = box(cfg, [out_row()], [q_row('MD4FST')])
        st = mock.Mock()
        st.is_down.return_value = False
        st.speed.side_effect = lambda c: {'bps': 900 if c == 'MD4FST' else 100}
        b._status = st
        with assert_no_logs(self, 'BBS', 'INFO'):
            res = b.route_why('1_MD1BBS')
        self.assertEqual((res['partner'], res['reason'], res['arg']), ('MD4FST', 'balance', 'MD3SLO, MD4FST'))
        self.assertEqual(by_partner(res), {'MD3SLO': rw.NOT_BALANCED})

    def test_hold_rule_and_unknown(self):
        b = box(CFG, [out_row()], [], pms={'reject_tab': [dict(msg_typ='B', r_h='H'),
                                                           dict(msg_typ='P', to_call='MD5XY', r_h='H')]})
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            self.assertEqual(b.route_why('1_MD1BBS')['hold_rule'], 1)
        self.assertEqual(box(CFG).route_why('9_MD1BBS'), {})
        self.assertEqual(box(CFG).route_why(''), {})


class TestRouteWhyBl(unittest.TestCase):
    def test_no_route_sends_no_pn_while_explaining(self):
        cfg = {'MD3DST': part(bl_dist_out=['EU']), 'MD4TOP': part(bl_top_out=['ALL'])}
        b = box(cfg, [out_row(typ='B', to='TEST', to_bbs='WW')], [])
        res = b.route_why('1_MD1BBS')
        b.send_sysop_msg.assert_not_called()
        self.assertEqual(by_partner(res), {'MD3DST': rw.NO_RULE, 'MD4TOP': rw.NO_RULE})
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            b._get_fwd_bbs_bl(rw.lookup_msg(out_row(typ='B', to='TEST', to_bbs='WW')))
        b.send_sysop_msg.assert_not_called()   # S1 (R67): the lookup never tells; _bl_no_route does, once a day

    def test_distributor_rule_per_partner(self):
        cfg = {'MD3DST': part(bl_dist_out=['EU']), 'MD4TOP': part(bl_top_out=['ALL']), 'MD2OFF': part(bl_fwd=False)}
        b = box(cfg, [out_row(typ='B', to='ALL', to_bbs='EU')], [q_row('MD3DST', typ='B'), q_row('MD4TOP', typ='B')])
        self.assertEqual(b.route_why('1_MD1BBS', 'md4top')['rule'], 'rule_topic')
        res = b.route_why('1_MD1BBS')
        self.assertEqual((res['partner'], res['rule'], res['arg']), ('MD3DST', 'rule_dist', 'EU'))
        self.assertEqual(by_partner(res)['MD2OFF'], rw.BL_OFF)


class TestReroute(unittest.TestCase):
    CFG = {'MD3OLD': part(), 'MD4NEW': part(), 'MD7NOD': part(), 'MD2OFF': part(pn_fwd=False),
           'MD6BLK': part(pn_fwd_not_h_out=['DEU'])}

    def box(self, flag='F', in_memory=False):
        b = box(self.CFG, [out_row()], [q_row('MD3OLD', flag=flag)])
        b._db.bbs_fwd_q_move.return_value = '1_MD1BBS-MD4NEW'
        if in_memory:
            b._fwd_BBS_q['MD3OLD'] = dict(bbs_fwd_q={'1_MD1BBS': {'fwd_id': '1_MD1BBS-MD3OLD', 'typ': 'P'}},
                                          bbs_fwd_next_q=['1_MD1BBS'])
        return b

    def run_it(self, b, partner='MD4NEW', fwd_id='1_MD1BBS-MD3OLD'):
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            return b.reroute(fwd_id, partner)

    def test_refusals(self):
        self.assertEqual(self.run_it(self.box(), 'MD9NON'), (False, rw.REROUTE_NO_PARTNER))
        self.assertEqual(self.run_it(self.box(), fwd_id='1_MD1BBS-MD9XX'), (False, rw.REROUTE_NO_ENTRY))
        self.assertEqual(self.run_it(self.box(flag='S=')), (False, rw.REROUTE_NOT_WAITING))
        self.assertEqual(self.run_it(self.box(), 'MD3OLD'), (False, rw.REROUTE_SAME))
        self.assertEqual(self.run_it(self.box(), 'MD7NOD'), (False, 'bbs_rw_on_path'))
        self.assertEqual(self.run_it(self.box(), 'MD2OFF'), (False, 'bbs_rw_pn_off'))
        self.assertEqual(self.run_it(self.box(), 'MD6BLK'), (False, 'bbs_rw_h_block'))
        b = self.box()
        b._pms_cfg['block_call'] = ['MD5XY']
        self.assertEqual(self.run_it(b), (False, 'bbs_rw_global_block'))
        b = self.box()
        b._fwd_connections.append(mock.Mock(get_dest_bbs_call=lambda: 'MD3OLD'))
        self.assertEqual(self.run_it(b), (False, rw.REROUTE_RUNNING))
        b = self.box()
        self.run_it(b, 'MD7NOD')
        b._db.bbs_fwd_q_move.assert_not_called()

    def test_moved_from_the_memory_queue(self):
        b = self.box(flag='$', in_memory=True)
        self.assertEqual(self.run_it(b), (True, rw.REROUTE_OK))
        b._db.bbs_fwd_q_move.assert_called_once_with('1_MD1BBS-MD3OLD', 'MD4NEW', reserved=True)
        self.assertEqual(b._fwd_BBS_q['MD3OLD'], {'bbs_fwd_q': {}, 'bbs_fwd_next_q': []})
        b._build_new_fwd_Q.assert_called_once()

    def test_memory_entry_back_when_not_moved(self):
        b = self.box(flag='$', in_memory=True)
        b._db.bbs_fwd_q_move.return_value = ''
        self.assertEqual(self.run_it(b), (False, rw.REROUTE_NOT_MOVED))
        self.assertIn('1_MD1BBS', b._fwd_BBS_q['MD3OLD']['bbs_fwd_q'])
        self.assertEqual(b._fwd_BBS_q['MD3OLD']['bbs_fwd_next_q'], ['1_MD1BBS'])

    def test_db_only(self):
        b = self.box()
        self.assertEqual(self.run_it(b), (True, rw.REROUTE_OK))
        b._db.bbs_fwd_q_move.assert_called_once_with('1_MD1BBS-MD3OLD', 'MD4NEW', reserved=True)
        b = self.box()
        b._db.bbs_fwd_q_move.return_value = ''
        self.assertEqual(self.run_it(b), (False, rw.REROUTE_NOT_MOVED))
        b = self.box()
        b._db.bbs_fwd_q_move.side_effect = ValueError('long')
        self.assertEqual(self.run_it(b), (False, rw.REROUTE_FAILED))

    def test_bulletin_blocks(self):
        b = box({'MD3OLD': part(), 'MD4TOP': part(bl_top_not_out=['ALL']), 'MD2OFF': part(bl_fwd=False)},
                [out_row(typ='B', to='ALL', to_bbs='EU')], [q_row('MD3OLD', typ='B')])
        self.assertEqual(self.run_it(b, 'MD4TOP'), (False, 'bbs_rw_topic_block'))
        self.assertEqual(self.run_it(b, 'MD2OFF'), (False, 'bbs_rw_bl_off'))


class TestFacade(unittest.TestCase):
    def test_read_route_why(self):
        bbs = mock.Mock()
        bbs.route_why.return_value = {'partner': 'MD4HUB'}
        self.assertEqual(BbsCenterRead(lambda: bbs).route_why(b'1_MD1BBS ', 'md4hub'), {'partner': 'MD4HUB'})
        bbs.route_why.assert_called_once_with('1_MD1BBS', 'MD4HUB')
        self.assertEqual(BbsCenterRead(lambda: bbs).route_why(''), {})
        with mock.patch('bbs.bbs_center_facade.log_throttled'):
            self.assertIsNone(BbsCenterRead(lambda: None).route_why('1_MD1BBS'))

    def test_write_reroute(self):
        bbs = mock.Mock()
        bbs.reroute.return_value = (True, rw.REROUTE_OK)
        self.assertEqual(BbsCenterWrite(lambda: bbs).reroute('1_MD1BBS-MD3OLD', 'md4new'), (True, rw.REROUTE_OK))
        bbs.reroute.assert_called_once_with('1_MD1BBS-MD3OLD', 'MD4NEW')
        self.assertEqual(BbsCenterWrite(lambda: bbs).reroute('', 'MD4NEW'), (False, rw.REROUTE_NO_ENTRY))
        self.assertEqual(BbsCenterWrite(lambda: bbs).reroute('x', ''), (False, rw.REROUTE_NO_PARTNER))
        bbs.reroute.side_effect = RuntimeError('db')
        with mock.patch('bbs.bbs_center_write.log_throttled'):
            self.assertEqual(BbsCenterWrite(lambda: bbs).reroute('x', 'MD4NEW'), (False, rw.REROUTE_FAILED))


class TestTexts(unittest.TestCase):
    def test_every_key_in_eleven_languages(self):
        keys = [rw.text_key(r) for r in rw.TRACE_REASONS] + list(rw.REROUTE_KEYS)
        for key in keys:
            self.assertIn(key, STR_TABLE_BBS, key)
            self.assertEqual(len(STR_TABLE_BBS[key]), 11, key)
            self.assertTrue(all(STR_TABLE_BBS[key]), key)


if __name__ == '__main__':
    unittest.main()
