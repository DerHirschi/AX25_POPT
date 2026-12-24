"""TestBBS-112 O3-O5 (R50, TESTBBS>KOORDINATION-112, KOORDINATION r50). Invented calls (MD<n>xxx), RFC 5737 only.
O3: a forward refused although entry and way are right (the SID came after text, at the login or the new user menu)
    logged 'forward refused ()' and sent the sysop a PN with an empty reason.
O4: over the own node the WARNING said 'over AXIP' without naming the local link; the local link proves only the
    caller's call at the node, the AXIP caller is still not checked by an address - the text names both now.
O5: two sessions to one partner (both sides called in the same second) proposed the same BIDs from the shared
    next_q; the second acknowledgement logged three ERROR lines 'not in bbs_fwd_q or bbs_fwd_next_q'."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS
from cli.cli_frontends import cliBOX
from tests import test_bbs_fwd_partner_local_link as ll
from tests import test_bbs_fwd_partner_no_addr as na
from tests.log_assert import assert_no_logs


class TestO3Reason(unittest.TestCase):
    def refuse(self, late, why=''):
        sent, notes = [], []
        bbs = NS(get_pms_cfg=lambda: {'fwd_bbs_cfg': {'MD4BOX': {'dest_call': 'MD4BOX'}}},
                 note_refused_fwd=lambda call, cfg, reason: notes.append(reason))
        box = NS(_bbs=bbs, _to_call='MD4BOX', _to_call_str='MD4BOX', _connection=object(), _logTag='T: ',
                 _user_login=None, _user_login_quit=sent.append)
        with mock.patch.object(cliBOX, 'why_not_partner', return_value=why), \
                mock.patch.object(cliBOX, 'BBS_LOG') as log, mock.patch.object(cliBOX, 'logger'):
            cliBOX.BoxCLI._refuse_fwd(box, late)
        return notes, log.warning.call_args[0][0], sent

    def test_late_sid_has_a_reason(self):
        for late in ('SID after text, served as BOX user', 'SID at the login challenge', 'SID at the new user menu'):
            notes, line, sent = self.refuse(late)
            self.assertEqual(notes, [late])
            self.assertIn(f'forward refused ({late})', line)
        notes, line, _s = self.refuse('')
        self.assertEqual(notes, ['SID out of turn'])
        self.assertNotIn('()', line)

    def test_partner_reason_wins(self):
        notes, _l, sent = self.refuse('SID at the login challenge', why='way L4 not allowed')
        self.assertEqual(notes, ['way L4 not allowed'])
        self.assertIn('NET/ROM L4', sent[0])

    def test_sysop_pn_names_it(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b.send_sysop_msg = mock.Mock()
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            self.assertTrue(b.note_refused_fwd('MD4BOX', {'dest_call': 'MD4BOX'}, 'SID after text, served as BOX user'))
        msg = b.send_sysop_msg.call_args[1]['msg']
        self.assertIn('refused (SID after text, served as BOX user)', msg)
        self.assertIn('out of turn', msg)


class TestO4LocalLinkText(na.TestSessionLog):
    def test_local_link_named(self):
        recs = self._run(dict(na.CFG), ll.wired(ll.origin('MD4BOX', ip='192.0.2.9')))
        warn = [r.getMessage() for r in recs if r.levelname == 'WARNING']
        self.assertEqual(len(warn), 1, warn)
        self.assertIn('over the local link of the node, at the node over AXIP without address', warn[0])
        self.assertIn('call not checked by address', warn[0])

    def test_direct_axip_unchanged(self):
        recs = self._run(dict(na.CFG), na.axip())
        warn = [r.getMessage() for r in recs if r.levelname == 'WARNING']
        self.assertIn('accepted as forward partner over AXIP without address', warn[0])
        self.assertNotIn('local link', warn[0])

    test_warning_without_password = test_info_with_password = None      # run in test_bbs_fwd_partner_no_addr


class Sess:
    def __init__(self, call, bids=(), w_bid=None):
        self._call, self._tx_msg_BIDs, self._w_bid = call, list(bids), w_bid

    def get_dest_bbs_call(self):
        return self._call


def box(next_q, q_bids=None):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    q = {bid: {'fwd_header': f'P MD1BBS MD4BOX MD5XY {bid} 10', 'bin_mode': False} for bid in (q_bids or next_q)}
    b._fwd_BBS_q = {'MD4BOX': {'bbs_fwd_q': q, 'bbs_fwd_next_q': list(next_q)}}
    b._fwd_connections = []
    b._process_bbs_next_fwd_q = lambda call: list(b._fwd_BBS_q[call]['bbs_fwd_next_q'])
    return b


class TestO5InFlight(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(bbs_main, 'BBS_LOG')
        self.log = p.start()
        self.addCleanup(p.stop)

    def test_second_session_skips_the_bids_of_the_first(self):
        b = box(['1_MD1BBS', '2_MD1BBS', '3_MD1BBS'])
        first, second = Sess('MD4BOX', ['1_MD1BBS', '2_MD1BBS']), Sess('MD4BOX')
        b._fwd_connections += [first, second, Sess('MD7OTH', ['3_MD1BBS'])]
        _h, bids = b.get_bbs_next_fwd_header_fm_next_q('MD4BOX', False, conn=second)
        self.assertEqual(bids, ['3_MD1BBS'])               # another partner's session holds nothing of MD4BOX
        _h, bids = b.get_bbs_next_fwd_header_fm_next_q('MD4BOX', False, conn=first)
        self.assertEqual(bids, ['1_MD1BBS', '2_MD1BBS', '3_MD1BBS'])     # its own BIDs stay

    def test_w0rli_bid_counts(self):
        b = box(['1_MD1BBS', '2_MD1BBS'])
        b._fwd_connections.append(Sess('MD4BOX', w_bid='1_MD1BBS'))
        self.assertEqual(b.get_bbs_next_fwd_header_fm_next_q('MD4BOX', False, conn=Sess('MD4BOX'))[1], ['2_MD1BBS'])

    def test_without_conn_as_before(self):
        b = box(['1_MD1BBS'])
        b._fwd_connections.append(Sess('MD4BOX', ['1_MD1BBS']))
        self.assertEqual(b.get_bbs_next_fwd_header_fm_next_q('MD4BOX', False)[1], ['1_MD1BBS'])

    def test_second_ack_is_no_error(self):
        b = box([], q_bids=['1_MD1BBS'])
        b._db = NS(bbs_ack_fwdQ_by_FWD_ID=lambda fwd_id, flag: [('1_MD1BBS', 'MD4BOX')])
        b.ack_next_fwd_q('1_MD1BBS-MD4BOX', 'S-')
        self.log.error.assert_not_called()
        self.assertIn('already acknowledged', self.log.info.call_args[0][0])

    def test_unknown_bid_still_an_error(self):
        b = box([], q_bids=['9_MD1BBS'])
        b._db = NS(bbs_ack_fwdQ_by_FWD_ID=lambda fwd_id, flag: [('1_MD1BBS', 'MD4BOX')])
        b.ack_next_fwd_q('1_MD1BBS-MD4BOX', 'S-')
        self.assertTrue(self.log.error.called)


if __name__ == '__main__':
    unittest.main()
