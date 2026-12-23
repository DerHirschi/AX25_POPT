"""
R44 FWDNEG despite a BBS login password (KOORDINATION>BBS-66, TESTBBS>BBS-59 N2): with 'Aushandlung annehmen' on, B
sends its SID on its own line before the login challenge; exactly 'FWDNEG <n>' as answer goes to the negotiation,
without a login try. Rules of PLAN-PROTOKOLL>BBS-2 (MUSS 1/2, SOLL 3, KANN 4, T1-T4) and SECURITY>BBS-33/34 (a-g).
Calls and passwords invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from unittest.mock import patch

from bbs import bbs_fwdneg as fn
from bbs import bbs_user_login as ul
from cli.cli_frontends.cliBOX import BoxCLI
from cli.cli_main import login_pw as lp
from tests import test_bbs_user_login as tul
from tests.test_bbs_fwdneg import A, B, PW, env_b, offer_a
from tests.log_assert import assert_no_logs

SID = '[PoPTBOX-2.127.59-BFHM$]'
LOGIN_PW = 'Lg7wq2Zk9x'


class Base(unittest.TestCase):
    def setUp(self):
        ul.reset()
        self.reports = []
        self.sec = tul.FakeSecurity(self.reports)
        patches = (
            patch('cli.cli_frontends.cliBOX.get_security', return_value=self.sec),
            patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE']),
            patch.object(BoxCLI, '_is_outgoing', return_value=False),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.env = env_b()
        self.drafts = []

    def box(self, accept=True, call=A + '-2', typ='MD5', ip='', kind='PORT'):
        c, sent = make_box(call, typ)
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {},
                                        'fwdneg_accept': accept}
        bbs.fwdneg_env = lambda via_digi=False: dict(self.env, via_digi=via_digi)
        bbs.fwdneg_draft = self.drafts.append
        c._bbs = bbs
        c._connection.via_calls = []
        c._origin_ip = lambda: ip
        c._origin_kind = lambda: kind
        c._s0()
        return c, sent

    @staticmethod
    def text(sent):
        out = b''.join(sent).decode('latin-1')
        sent.clear()
        return out

    def feed(self, c, raw: bytes):
        c.cli_exec(raw)

    def talk(self, c, sent, secret=('AUTH', PW)):
        """ the real side A on the greeting B sent; lines pass until both are quiet """
        a = fn.NegA(B, offer_a(), secret, now=time.time())
        to_b = a.greeting(self.text(sent), time.time())
        wire = []
        while to_b:
            wire += to_b
            self.feed(c, ('\r'.join(to_b) + '\r').encode())
            to_b = []
            for line in [x for x in self.text(sent).split('\r') if x]:
                wire.append(line)
                to_b += a.feed(line, time.time())
        return a, wire

    def kinds(self):
        return [(svc, kind) for svc, kind, _kw in self.reports]


def make_box(call, typ):
    c, sent = tul.make_cli('BOX', call=call)
    c._user_db = tul.FakeUserDB({call.split('-')[0]: tul.ent(pw=LOGIN_PW, typ=typ)})
    bbs = c._port_handler.get_bbs.return_value
    bbs.bbs_id_flag = SID.encode()
    bbs.get_new_pn_count_by_call.return_value = 0
    c._aprs_chat_cmds = tul.MagicMock()
    c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
    c._c_text = 'Welcome C-TEXT\r'
    c._user_db_ent.PRmail = 'MD3USR@MD1BBS.TEST'
    sent.clear()
    return c, sent


class TestGreeting(Base):
    def test_t1_sid_alone_then_challenge(self):
        c, sent = self.box()
        lines = self.text(sent).split('\r')
        self.assertEqual(lines[0], SID)                     # MUSS 1: the SID line without the challenge
        self.assertEqual(len([x for x in lines if x]), 2)
        self.assertIsNotNone(lp.parse_login_prompt(lines[1] + '\r').get('md5'))
        self.assertEqual(c.state_index, c._USER_LOGIN_STATE)

    def test_switch_off_greeting_as_before(self):
        c, sent = self.box(accept=False)
        out = self.text(sent)
        self.assertNotIn('PoPT', out)
        self.assertEqual(len([x for x in out.split('\r') if x]), 1)

    def test_challenge_is_last_line_for_the_prompt_detection(self):
        c, sent = self.box(typ='BAYCOM')
        lines = [x for x in self.text(sent).split('\r') if x]
        self.assertEqual(lines[0], SID)
        self.assertTrue(lp.parse_login_prompt(lines[-1] + '\r').get('baycom'))  # the challenge stays the last line

    def test_side_a_answers_the_greeting_with_fwdneg(self):
        c, sent = self.box()
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=time.time())
        self.assertEqual(a.greeting(self.text(sent), time.time()), ['FWDNEG 1'])


class TestNegotiationAtLogin(Base):
    def test_negotiation_runs_without_login(self):
        c, sent = self.box()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            a, wire = self.talk(c, sent)
        self.assertEqual(a.state, fn.S_DONE)
        self.assertEqual(len(self.drafts), 1)
        self.assertEqual(self.kinds(), [])                  # d: no login_ok, no login_fail
        self.assertFalse(c._user_login_done)
        self.assertEqual(c._crone_state_index, 100)         # g: B disconnects
        self.assertEqual(c.state_index, 5)
        self.assertNotIn('Welcome C-TEXT', ' '.join(wire))

    def test_t4_fwdneg_before_reading_the_challenge(self):
        c, sent = self.box()
        sent.clear()                                        # A did not wait for the challenge line
        self.feed(c, b'FWDNEG 1\r')
        self.assertTrue(self.text(sent).startswith('NEG HELLO 1 '))
        self.assertEqual(self.kinds(), [])

    def test_fl1_fwdneg_in_pieces(self):
        # TESTWACHE>BBS-9 FL1: node chains and Telnet keep no frame borders
        for pieces in ((b'FWD', b'NEG 1\r'), tuple(bytes([b]) for b in b'FWDNEG 1\r'), (b'FWDNEG 1', b'\r\n')):
            with self.subTest(pieces=pieces):
                self.reports.clear()
                c, sent = self.box(call=f'{A}-{len(pieces) % 16}')
                sent.clear()
                for piece in pieces:
                    self.feed(c, piece)
                self.assertTrue(self.text(sent).startswith('NEG HELLO 1 '))
                self.assertEqual(self.kinds(), [])
                c.cli_conn_cleanup()

    def test_fl1_next_line_in_the_same_frame_goes_to_the_negotiation(self):
        c, sent = self.box()
        sent.clear()
        self.feed(c, b'FWDNEG 1\rNEG AUTH ' + b'0' * 32 + b'\r')
        out = [x for x in self.text(sent).split('\r') if x]
        self.assertTrue(out[0].startswith('NEG HELLO 1 '))
        self.assertEqual(out[1:], ['NEG NO auth'])         # the old challenge's answer is wrong: auth, not login
        self.assertEqual(self.reports, [('bbs_login', 'login_fail', {'method': 'FWDNEG', 'via': 'fwdneg'})])

    def test_fl1_command_behind_fwdneg_is_no_command(self):
        c, sent = self.box()
        sent.clear()
        with patch.object(type(c), 'exec_cmd', return_value='CMD-OUT\r') as exe:
            self.feed(c, b'FWDNEG 1\rL\r')
        exe.assert_not_called()
        self.assertIn('NEG NO proto', self.text(sent))

    def test_no_second_line_after_the_end(self):
        c, sent = self.box()
        self.talk(c, sent)
        sent.clear()
        self.feed(c, b'L\r')
        self.feed(c, b'FWDNEG 1\r')
        self.assertEqual(self.text(sent), '')

    def test_success_does_not_reset_the_fail_count(self):
        self.sec.fails[('bbs_login', A)] = 4
        c, sent = self.box()
        self.talk(c, sent)
        self.assertEqual(self.sec.fails[('bbs_login', A)], 4)
        self.assertEqual(ul.is_locked(A), False)

    def test_wrong_password_counts_for_the_login_brake(self):
        c, sent = self.box()
        a, wire = self.talk(c, sent, secret=('AUTH', 'falsch'))
        self.assertIn('NEG NO auth', wire)
        self.assertEqual(self.reports, [('bbs_login', 'login_fail', {'method': 'FWDNEG', 'via': 'fwdneg'})])
        self.assertEqual(self.sec.seen, [('', A)])          # base call, no SSID
        self.assertEqual(c._crone_state_index, 100)

    def test_no_challenge_or_answer_in_the_logs(self):
        c, sent = self.box()
        with self.assertLogs('BBS', level='DEBUG') as logs:
            a, wire = self.talk(c, sent, secret=('AUTH', 'falsch'))
        hello = [x for x in wire if x.startswith('NEG HELLO')][0]
        answer = [x for x in wire if x.startswith('NEG AUTH ')][0].split()[2]
        text = '\n'.join(logs.output)
        self.assertNotIn(hello.split()[3], text)
        self.assertNotIn(answer, text)


class TestNotNegotiation(Base):
    def test_a_switch_off_fwdneg_is_a_failed_login(self):
        c, sent = self.box(accept=False)
        self.feed(c, b'FWDNEG 1\r')
        self.assertIsNone(c._fwdneg)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])
        self.assertEqual(c._crone_state_index, 100)

    def test_t3_only_the_exact_line(self):
        for raw in (b'FWDNEG 1 x\r', b'FWDNEGX\r', b'fwdneg 1\r', b'FWDNEG\r', b' FWDNEG 1\r'):
            with self.subTest(raw=raw):
                self.reports.clear()
                ul.reset()
                c, sent = self.box()
                self.feed(c, raw)
                self.assertIsNone(c._fwdneg)
                self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])

    def test_t3_counter_exact_line_negotiates(self):
        c, sent = self.box()
        self.feed(c, b'FWDNEG 1\r')
        self.assertIsNotNone(c._fwdneg)
        self.assertEqual(self.kinds(), [])

    def test_fwdneg_behind_a_started_answer_is_a_login_answer(self):
        c, sent = self.box()
        self.feed(c, b'abc')                                # a login answer started without line end
        self.feed(c, b'FWDNEG 1\r')
        self.assertIsNone(c._fwdneg)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])

    def test_t2_sid_with_hex_is_refused_not_checked(self):
        c, sent = self.box()
        self.feed(c, b'[FBB-7.0.10-AB1FHMRX$] ' + b'0123456789abcdef0123456789abcdef' + b'\r')
        self.assertEqual(self.kinds(), [('bbs_login', 'fwd_refused')])
        self.assertIn('No forward partner', self.text(sent))
        self.assertEqual(c._crone_state_index, 100)

    def test_t2_counter_hex_without_sid_is_checked(self):
        c, sent = self.box()
        self.feed(c, b'0123456789abcdef0123456789abcdef\r')
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])


class TestFailClosed(Base):
    def test_e_env_raises_refuse_and_disconnect(self):
        c, sent = self.box()
        c._bbs.fwdneg_env = lambda via_digi=False: 1 / 0
        sent.clear()
        with self.assertLogs('PoPT', level='ERROR'):
            self.feed(c, b'FWDNEG 1\r')
        self.assertEqual(c._crone_state_index, 100)
        self.assertEqual(c.state_index, 5)
        self.assertIsNone(c._fwdneg)
        self.assertFalse(c._user_login_done)
        self.assertNotIn('Welcome', self.text(sent))
        self.assertNotIn(('bbs_login', 'login_ok'), self.kinds())

    def test_e_no_env_refuse_and_disconnect(self):
        c, sent = self.box()
        c._bbs.fwdneg_env = None
        self.feed(c, b'FWDNEG 1\r')
        self.assertEqual(c._crone_state_index, 100)
        self.assertFalse(c._user_login_done)

    def test_e_password_lookup_raises_is_a_failed_access(self):
        def boom(call):
            raise RuntimeError('db')
        self.env['sf_password'] = boom
        c, sent = self.box()
        a, wire = self.talk(c, sent)
        self.assertNotEqual(a.state, fn.S_DONE)
        self.assertEqual(self.drafts, [])
        self.assertEqual(c._crone_state_index, 100)
        self.assertNotIn(('bbs_login', 'login_ok'), self.kinds())

    def test_e_switch_not_readable_is_off(self):
        c, sent = self.box()
        c._bbs.get_pms_cfg.side_effect = RuntimeError('cfg')
        with self.assertLogs('PoPT', level='ERROR'):
            self.feed(c, b'FWDNEG 1\r')
        self.assertIsNone(c._fwdneg)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])


class TestRate(Base):
    def test_c_ssid_rotation_does_not_get_more_tries(self):
        results = []
        for ssid in range(1, 5):
            c, sent = self.box(call=f'{A}-{ssid}')
            sent.clear()
            self.feed(c, b'FWDNEG 1\r')
            results.append(self.text(sent).split('\r')[0])
            c.cli_conn_cleanup()
        self.assertEqual([r.startswith('NEG HELLO') for r in results], [True, True, True, False])
        self.assertEqual(results[3], 'NEG NO rate')

    def test_c_ip_passes_to_the_rate(self):
        seen = []
        rate = self.env['rate']
        orig = rate.allow
        rate.allow = lambda call, now, ip='': seen.append(ip) or orig(call, now, ip=ip)
        c, sent = self.box(ip='192.0.2.7', kind='TELNET')
        self.feed(c, b'FWDNEG 1\r')
        c.cli_conn_cleanup()
        c, sent = self.box(call=A + '-3', ip='192.0.2.8', kind='AXIP')
        self.feed(c, b'FWDNEG 1\r')
        self.assertEqual(seen, ['192.0.2.7', ''])          # SECURITY>BBS-35 SOLL 1: per IP only over Telnet

    def test_c_axip_node_with_many_calls_is_not_locked_by_ip(self):
        got = []
        for n in range(1, 5):
            c, sent = self.box(call=f'MD{n}BBS-1', ip='192.0.2.9', kind='AXIP')
            sent.clear()
            self.feed(c, b'FWDNEG 1\r')
            got.append(self.text(sent).startswith('NEG HELLO'))
            c.cli_conn_cleanup()
        self.assertEqual(got, [True] * 4)

    def test_c_telnet_ip_with_many_calls_is_limited(self):
        got = []
        for n in range(1, 5):
            c, sent = self.box(call=f'MD{n}BBS-1', ip='192.0.2.9', kind='TELNET')
            sent.clear()
            self.feed(c, b'FWDNEG 1\r')
            got.append(self.text(sent).split('\r')[0])
            c.cli_conn_cleanup()
        self.assertEqual([x.startswith('NEG HELLO') for x in got], [True, True, True, False])
        self.assertEqual(got[3], 'NEG NO rate')


class TestRateGuard(unittest.TestCase):
    T = 1_800_000_000.0

    def test_per_ip_over_calls(self):
        g = fn.RateGuard()
        got = [g.allow(f'MD{n}BBS', self.T, ip='192.0.2.9') for n in range(1, 6)]
        self.assertEqual(got, [True] * fn.RATE_IP_DAY + [False] * (5 - fn.RATE_IP_DAY))
        self.assertTrue(g.allow('MD9BBS', self.T, ip='192.0.2.10'))     # another IP
        self.assertTrue(g.allow('MD8BBS', self.T))                      # radio: no IP

    def test_total_per_day(self):
        g = fn.RateGuard()
        got = [g.allow(f'MD{n}X{n % 7}Y', self.T) for n in range(fn.RATE_TOTAL_DAY + 2)]
        self.assertEqual(got.count(True), fn.RATE_TOTAL_DAY)
        self.assertTrue(g.allow('MD1NEW', self.T + 86400))              # next UTC day

    def test_refused_try_uses_up_nothing(self):
        g = fn.RateGuard()
        for _ in range(fn.RATE_IP_DAY):
            g.allow('MD1BBS', self.T, ip='192.0.2.9')
        self.assertFalse(g.allow('MD2BBS', self.T, ip='192.0.2.9'))     # IP full
        self.assertTrue(all(g.allow('MD2BBS', self.T) for _ in range(fn.RATE_PER_DAY)))  # call untouched


if __name__ == '__main__':
    unittest.main()
