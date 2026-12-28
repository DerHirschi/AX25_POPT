"""PRIO 127 a F2/F3 (R75, spec bbs_netx.md 3.1, bbs_fwdneg.md 3.4): FWDNEG results and status.
F2: bbs.fwdneg_status - the running negotiations (call, side, state, seconds) and the last result per call.
F3: one BBS log and one monitor line per end; side B with 'NO auth': one sysop PN a day per call, more only counted.
Invented calls MD<n>xxx, invented secrets."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import re
import time
import unittest
from unittest import mock

from bbs import bbs_fwdneg as fn
from bbs.bbs_fwdneg_link import FwdNegLink
from tests.test_bbs_fwdneg import A, B, PW, Pair, env_b
from tests import test_bbs_fwdneg_store_p127a as store_tests


class TestStatus(store_tests.Folder):
    box = store_tests.TestBox.box        # module attribute, not a class here: not run twice

    def test_status_running_and_results(self):
        b = self.box(persist=False)
        pair = Pair()
        b.fwdneg_begin(pair.a, 'A')
        b.fwdneg_begin(pair.b, 'B')
        status = b.get_fwdneg_status(now=fn.time.time())
        self.assertEqual([(r['call'], r['side'], r['state']) for r in status['running']],
                         [(A, 'B', fn.S_CONNECT), (B, 'A', fn.S_CONNECT)])
        pair.run()
        self.assertEqual(b.fwdneg_end(pair.a, 'A'), 'done')
        self.assertEqual(b.fwdneg_end(pair.a, 'A', lost=True), '')        # one result per run
        self.assertEqual(b.fwdneg_end(pair.b, 'B'), 'done')
        status = b.get_fwdneg_status()
        self.assertEqual(status['running'], [])
        self.assertEqual({(r['call'], r['side'], r['result']) for r in status['results']}, {(B, 'A', 'done'),
                                                                                           (A, 'B', 'done')})
        say = b._port_handler.api.sysmsg_to_gui
        self.assertEqual(say.call_count, 2)
        self.assertIn('FWDNEG', say.call_args[0][0])

    def test_results_of_every_end(self):
        cases = []
        p = Pair(secret=('AUTH', 'falsch')).run()
        cases.append((p.a, 'A', 'NO auth'))
        cases.append((p.b, 'B', 'NO auth'))
        p = Pair(env=env_b(enabled=False)).run()
        cases.append((p.a, 'A', 'NO off'))
        a = fn.NegA(B, {}, ('AUTH', PW), now=0)
        a.no_sid()
        cases.append((a, 'A', 'foreign'))
        a = fn.NegA(B, {}, ('AUTH', PW), now=0)
        a.greeting('[PoPTBOX-2.1-B$]', 0)
        a.tick(fn.STEP_S + 1)
        cases.append((a, 'A', 'timeout'))
        cases.append((fn.NegA(B, {}, ('AUTH', PW), now=0), 'A', ''))       # still running
        for neg, side, want in cases:
            with self.subTest(want=want, side=side):
                self.assertEqual(fn.result_of(neg), want)
        self.assertEqual(fn.result_of(fn.NegA(B, {}, ('AUTH', PW), now=0), lost=True), 'no connection')

    def test_wrong_access_one_pn_a_day(self):
        b = self.box(persist=False)
        for _ in range(3):
            p = Pair(secret=('AUTH', 'falsch')).run()
            b.fwdneg_begin(p.b, 'B')
            self.assertEqual(b.fwdneg_end(p.b, 'B'), 'NO auth')
        self.assertEqual(b.send_sysop_msg.call_count, 1)
        subject, text = b.send_sysop_msg.call_args[0]
        self.assertIn(A, subject)
        self.assertIn(A, text)
        self.assertNotIn('falsch', text)
        self.assertEqual(b.get_fwdneg_status()['auth_tries'], {A: 3})
        p = Pair(secret=('AUTH', 'falsch')).run()
        b.fwdneg_begin(p.a, 'A')
        b.fwdneg_end(p.a, 'A')                                            # side A: no PN, it was our try
        self.assertEqual(b.send_sysop_msg.call_count, 1)

    def test_no_connection_at_the_start(self):
        b = self.box(persist=False)
        b._fwdneg_target = lambda call, port: ({'port': 1, 'dest': call, 'axip': ('', 0)}, '')
        b.fwdneg_sf_password = lambda call: PW
        b._port_handler.connection_manager = mock.Mock()
        b._port_handler.connection_manager.new_outgoing_connection.return_value = (False, 'busy port')
        self.assertEqual(b.fwdneg_start('MD3BBS'), (False, 'busy port'))
        self.assertEqual(b.get_fwdneg_status()['results'][0]['result'], 'no connection')

    def test_end_never_raises(self):
        b = self.box(persist=False)
        b._fwdneg_shared()['store'].add_result = mock.Mock(side_effect=OSError('disk'))
        neg = fn.NegA(B, {}, ('AUTH', PW), now=0)
        neg.no_sid()
        b.fwdneg_begin(neg, 'A')
        self.assertEqual(b.fwdneg_end(neg, 'A'), '')

    def test_foreign_reason_is_never_kept_raw(self):
        """ SECURITY>BBS-90 1 / RECHTE>BBS-5 1: a NEG NO reason of the other side is only taken from REASONS """
        b = self.box(persist=False)
        for value, want in (('auth', 'NO auth'), ('RATE extra words', 'NO rate'), ('kaputt<qzx>', 'NO other'),
                            ('', 'NO proto'), ('x' * 150, 'NO other')):
            with self.subTest(value=value):
                a = fn.NegA(B, {}, ('AUTH', PW), now=0)
                a.greeting('[PoPTBOX-2.1-B$]', 0)
                a.feed(f'NEG NO {value}'.rstrip(), 1)
                b.fwdneg_begin(a, 'A')
                self.assertEqual(b.fwdneg_end(a, 'A'), want)
        shown = json.dumps(b.get_fwdneg_status())
        self.assertNotIn('kaputt', shown)
        self.assertNotIn('qzx', shown)

    def test_only_checked_calls(self):
        """ SECURITY>BBS-90 2: a peer that is no valid call is neither shown nor kept; the SSID goes """
        b = self.box(persist=False)
        for peer in ('NOCALL!', 'M-D2BBS', 'X' * 12, ''):
            with self.subTest(peer=peer):
                neg = fn.NegB(peer, env_b(), now=0)
                b.fwdneg_begin(neg, 'B')
                neg.close()
                self.assertEqual(b.fwdneg_end(neg, 'B'), '')
        neg = fn.NegB('md3bbs-5', env_b(), now=0)
        b.fwdneg_begin(neg, 'B')
        self.assertEqual(b.get_fwdneg_status()['running'][0]['call'], 'MD3BBS')
        status = b.get_fwdneg_status()
        self.assertEqual(status['results'], [])
        self.assertIsNone(fn.checked_call('NOCALL!') or None)

    def test_pns_bounded_over_all_calls(self):
        """ SECURITY>BBS-91: 10 calls with a wrong secret give at most 3 PNs, the counter says 10 """
        b = self.box(persist=False)
        calls = [f'MD{i + 1}AUX' for i in range(9)] + ['MD1AUY']
        for call in calls:
            p = fn.NegB(call, env_b(), now=0)
            p.state, p.reason = fn.S_ABORT, fn.R_AUTH
            b.fwdneg_begin(p, 'B')
            self.assertEqual(b.fwdneg_end(p, 'B'), 'NO auth')
        self.assertEqual(b.send_sysop_msg.call_count, b.FWDNEG_AUTH_PN_ALL)
        status = b.get_fwdneg_status()
        self.assertEqual(sum(status['auth_tries'].values()), 10)
        self.assertEqual(status['auth_pn_held'], 10 - b.FWDNEG_AUTH_PN_ALL)
        with mock.patch('bbs.bbs_main.time.time', return_value=time.time() + 86400):
            b._fwdneg_auth_pn('MD3AUZ')                     # the next day: again
            self.assertEqual(b.get_fwdneg_status()['auth_pn_held'], 0)
        self.assertEqual(b.send_sysop_msg.call_count, b.FWDNEG_AUTH_PN_ALL + 1)

    def test_auth_tries_bounded(self):
        """ SECURITY>BBS-90 3 / RECHTE>BBS-5 2: many invented calls do not grow the counter or the answer """
        b = self.box(persist=False)
        calls = [f'MD{i % 9 + 1}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}X' for i in range(260)]
        for _ in range(3):
            b._fwdneg_auth_pn(calls[0])
        for call in calls[1:]:
            b._fwdneg_auth_pn(call)
        seen = b._fwdneg_shared()['auth_pn']
        self.assertEqual(len(seen), b.FWDNEG_AUTH_KEPT)
        self.assertIn(calls[-1], seen)                          # the newest stays
        tries = b.get_fwdneg_status()['auth_tries']
        self.assertEqual(len(tries), b.FWDNEG_AUTH_SHOWN)
        self.assertEqual(tries.get(calls[0]), 3)                # the most tries first

    def test_no_secret_in_the_answer(self):
        """ SECURITY>BBS-90 4: neither an AUTH/CODE value nor the challenge in bbs.fwdneg_status """
        b = self.box(persist=False)
        p = Pair().run()
        for neg, side in ((p.a, 'A'), (p.b, 'B')):
            b.fwdneg_begin(neg, side)
            b.fwdneg_end(neg, side)
        status = b.get_fwdneg_status()
        shown = json.dumps(status)
        self.assertNotIn(PW, shown)
        self.assertIsNone(re.search(r'[0-9a-f]{32}', shown))
        lines = json.dumps([t['lines'] for t in status['transcripts']])   # 'time' is an epoch of 10 digits
        self.assertIsNone(re.search(r'\b\d{10}\b', lines))
        self.assertIn('NEG AUTH ***', shown)


class TestLink(unittest.TestCase):
    def test_lost_link_and_done_once(self):
        bbs = mock.Mock()
        conn = mock.Mock()
        neg = fn.NegA(B, {}, ('AUTH', PW), now=time.time())
        link = FwdNegLink(bbs, conn, neg)
        link.end_conn()
        bbs.fwdneg_end.assert_called_once_with(neg, 'A', lost=True)

    def test_done_reports_before_the_disconnect(self):
        bbs = mock.Mock()
        pair = Pair()
        link = FwdNegLink(bbs, mock.Mock(), pair.a)
        pair.run()
        link._send([])
        self.assertEqual(bbs.fwdneg_end.call_args_list[0], mock.call(pair.a, 'A', lost=False))
        bbs.fwdneg_draft.assert_called_once()

if __name__ == '__main__':
    unittest.main()
