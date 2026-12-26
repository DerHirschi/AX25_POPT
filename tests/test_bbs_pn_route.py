"""KOORDINATION>BBS-113 (route audit sysop report, DEV-Statistik): BBS.pn_route(to_call, at) says read only where
a PN would go ({ok, partner, reason, at_full}) with the real address check and forward lookup; submit.full_address
makes a bare BBS call whole; BBS.sysop_call(); submit_user_msg(origin=...) only names the sender in the log.
Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_route_why as rw
from bbs import bbs_submit as submit
from bbs.bbs_main import BBS
from tests.log_assert import assert_no_logs

REGIO = '#TST.DEU.EU'


class UDB:
    def __init__(self, learned=None):
        self.learned = dict(learned or {})

    def get_PRmail(self, call):
        return self.learned.get(call, '')


def part(**kw):
    cfg = dict(pn_fwd=True, bl_fwd=True)
    cfg.update(kw)
    return cfg


CFG = {
    'MD3BBS': part(regio='#HH.DEU.EU'),                         # a direct partner
    'MD2OFF': part(pn_fwd=False, regio='#M.BAY.DEU.EU'),
    'MD4HUB': part(pn_fwd_h_out=['DEU']),
}


def box(fwd_cfg=None, learned=None, pms=None):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._fwd_cfg = dict(CFG if fwd_cfg is None else fwd_cfg)
    b._pms_cfg = dict(user='MD1BBS', regio=REGIO, sysop='MD1ABC', local_dist=[])
    b._pms_cfg.update(pms or {})
    b._own_bbs_address = f'MD1BBS.{REGIO}'
    b._fwd_BBS_q = {}
    b._fwd_connections = []
    b._db = mock.Mock()
    b._db.bbs_get_in_marks.return_value = []
    b._db.bbs_get_fwdPaths_mostCurrent.return_value = []
    b._db.bbs_get_fwdPaths_lowHop.return_value = []
    b.send_sysop_msg = mock.Mock()
    b._save_route_notes = mock.Mock()   # 3.16 notes stay in _pms_cfg: no write of data/popt_cfg.popt (R68)
    b.get_userDB = mock.Mock(return_value=UDB(learned))
    return b


class TestFullAddress(unittest.TestCase):
    def test_forms(self):
        fa = submit.full_address
        self.assertEqual(fa('md3bbs.#hh.deu.eu'), 'MD3BBS.#HH.DEU.EU')                 # a dot: as it is
        self.assertEqual(fa('MD1BBS', 'MD1BBS', REGIO, '#XX.DEU.EU', 'MD1BBS.#YY'), 'MD1BBS.' + REGIO)  # own box
        self.assertEqual(fa('MD3BBS-1', 'MD1BBS', REGIO, '.#HH.DEU.EU.'), 'MD3BBS.#HH.DEU.EU')         # partner
        self.assertEqual(fa('MD5BBS', 'MD1BBS', REGIO, '', 'SYSOP@MD5BBS.#BY.DEU.EU'), 'MD5BBS.#BY.DEU.EU')
        self.assertEqual(fa('MD5BBS', 'MD1BBS', REGIO, 'bad regio!', 'MD5BBS.#BY.DEU.EU'), 'MD5BBS.#BY.DEU.EU')
        for args in (('MD5BBS', 'MD1BBS', REGIO, '', 'MD6BBS.#BY.DEU.EU'),     # learned for another BBS
                     ('MD5BBS', 'MD1BBS', REGIO), ('',), ('MD5 BBS',), ('X',), ('MD5BBS', '', '', '', 'MD5BBS')):
            with self.subTest(args):
                self.assertEqual(fa(*args), '')


@mock.patch('bbs.bbs_main.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD1ABC'])
class TestPnRoute(unittest.TestCase):
    def quiet(self, b, to, at):
        with assert_no_logs(self, 'BBS', 'INFO'):
            res = b.pn_route(to, at)
        b.send_sysop_msg.assert_not_called()
        for name in ('bbs_insert_new_msg', 'bbs_insert_local_msg_to_fwd', 'bbs_insert_msg_fm_fwd', 'bbs_fwd_q_move'):
            getattr(b._db, name).assert_not_called()
        return res

    def test_direct_partner_from_a_bare_call(self, _sys):
        res = self.quiet(box(), 'SYSOP', 'md3bbs')
        self.assertEqual(res, dict(ok=True, partner='MD3BBS', reason=rw.WHY_DIRECT, at_full='MD3BBS.#HH.DEU.EU'))

    def test_rule_with_the_learned_address(self, _sys):
        res = self.quiet(box(learned={'MD5BBS': 'MD5BBS.#BY.DEU.EU'}), 'SYSOP', 'MD5BBS')
        self.assertEqual(res, dict(ok=True, partner='MD4HUB', reason=rw.WHY_RULE, at_full='MD5BBS.#BY.DEU.EU'))

    def test_partner_with_pn_off_still_gives_the_address(self, _sys):
        res = self.quiet(box(), 'SYSOP', 'MD2OFF')
        self.assertEqual((res['ok'], res['partner'], res['at_full']), (True, 'MD4HUB', 'MD2OFF.#M.BAY.DEU.EU'))

    def test_no_route(self, _sys):
        res = self.quiet(box(), 'SYSOP', 'MD9BBS.#NY.USA.NOAM')
        self.assertEqual(res, dict(ok=False, partner='', reason='no_route', at_full='MD9BBS.#NY.USA.NOAM'))

    def test_unknown_short_address_refused(self, _sys):
        res = self.quiet(box(), 'SYSOP', 'MD9BBS')
        self.assertEqual(res, dict(ok=False, partner='', reason='box_error_invalid_dist', at_full=''))
        self.assertEqual(self.quiet(box(), 'MD1TOOLONG', 'MD3BBS')['reason'], 'bbs_err_invalid_call')

    def test_local(self, _sys):
        self.assertEqual(self.quiet(box(), 'SYSOP', 'MD1BBS'),
                         dict(ok=True, partner='', reason='local', at_full='MD1BBS.' + REGIO))
        self.assertEqual(self.quiet(box(pms={'local_dist': ['MD8LOC']}), 'SYSOP', 'MD8LOC.#TST.DEU.EU')['reason'],
                         'local')
        self.assertEqual(self.quiet(box(), 'MD1ABC', 'MD3BBS')['reason'], 'local')    # a sysop call of this station

    def test_changed_settings_while_reading(self, _sys):
        b = box()
        b._get_fwd_bbs_pn = mock.Mock(side_effect=RuntimeError('dictionary changed size during iteration'))
        self.assertEqual(b.pn_route('SYSOP', 'MD3BBS'),
                         dict(ok=False, partner='', reason='retry', at_full='MD3BBS.#HH.DEU.EU'))


class TestSysopCallAndOrigin(unittest.TestCase):
    def test_sysop_call(self):
        self.assertEqual(box().sysop_call(), 'MD1ABC')
        self.assertEqual(box(pms={'sysop': 'md1abc-2 '}).sysop_call(), 'MD1ABC-2')
        for bad in ('', None, 'X', 'MD1 ABC'):
            with self.subTest(bad):
                self.assertEqual(box(pms={'sysop': bad}).sysop_call(), 'MD1BBS')

    def test_origin_only_in_the_log(self):
        for origin, want in (('', 'Web mail 5 '), ('route_audit', 'route_audit mail 5 ')):
            b = box()
            b.submit_prepared = mock.Mock(return_value={'ok': True, 'mid': 5})
            with self.subTest(origin), self.assertLogs('BBS', 'INFO') as logs:
                b.submit_user_msg('MD1ABC', 'P', 'SYSOP', 'MD3BBS.#HH.DEU.EU', 'Subj', b'text', origin=origin)
            self.assertTrue(any(want in line for line in logs.output), logs.output)
            sent = b.submit_prepared.call_args[0][0]
            self.assertEqual((sent['sender'], sent['receiver'], sent['recipient_bbs']),
                             ('MD1ABC', 'SYSOP', 'MD3BBS.#HH.DEU.EU'))


if __name__ == '__main__':
    unittest.main()
