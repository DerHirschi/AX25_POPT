"""BBS login S3 (PLAN_BBS_LOGIN): password before the C-text, wrong answer ends the connection,
5 failed logins within 1 h lock the call for 1 h, own station calls are never asked.
Invented calls and passwords only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import random
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from bbs import bbs_user_login as ul
from cli.cli_main import login_pw as lp
from cli_fake import make_cli

PW = 'k3x9qZt7mWb2'


class FakeUserDB:
    def __init__(self, entries):
        self.entries = entries
        self.asked = []

    def get_entry(self, call, add_new=True):
        self.asked.append((call, add_new))
        return self.entries.get(call)


def ent(pw=PW, typ='BAYCOM'):
    return SimpleNamespace(bbs_pw=pw, bbs_pw_type=typ)


class TestPwCfg(unittest.TestCase):
    def test_base_call_entry_only(self):
        db = FakeUserDB({'MD3USR': ent(), 'MD3USR-2': ent(pw='', typ='OFF')})
        self.assertEqual(ul.user_pw_cfg(db, 'MD3USR-2'), ('BAYCOM', PW))      # SSID does not get around it
        self.assertEqual(db.asked, [('MD3USR', False)])                         # never creates an entry

    def test_off_cases(self):
        for entry in (None, ent(pw=''), ent(typ='OFF'), ent(typ='nonsense'), ent(pw='    ')):
            self.assertEqual(ul.user_pw_cfg(FakeUserDB({'MD3USR': entry}), 'MD3USR'), ('OFF', ''), entry)
        self.assertEqual(ul.user_pw_cfg(FakeUserDB({'MD3USR': ent(typ='md5')}), 'MD3USR'), ('MD5', PW))


class TestLock(unittest.TestCase):
    def setUp(self):
        ul.reset()

    def test_five_fails_lock_for_one_hour(self):
        t = 1000000.0
        for i in range(4):
            ul.note_fail('MD3USR-1', now=t + i * 60)
        self.assertFalse(ul.is_locked('MD3USR', now=t + 300))
        self.assertEqual(ul.note_fail('MD3USR-7', now=t + 600), 5)                # any SSID counts
        self.assertTrue(ul.is_locked('MD3USR-3', now=t + 601))
        self.assertTrue(ul.is_locked('MD3USR', now=t + 600 + 3599))
        self.assertFalse(ul.is_locked('MD3USR', now=t + 600 + 3601))
        self.assertFalse(ul.is_locked('MD4OTH', now=t + 601))

    def test_spread_fails_do_not_lock(self):
        t = 1000000.0
        for i in range(10):
            ul.note_fail('MD3USR', now=t + i * 1000)                              # 5 fails take > 1 h
        self.assertFalse(ul.is_locked('MD3USR', now=t + 9 * 1000 + 1))

    def test_ok_resets(self):
        for i in range(4):
            ul.note_fail('MD3USR', now=100.0 + i)
        ul.note_ok('MD3USR-1')
        self.assertEqual(ul.note_fail('MD3USR', now=110.0), 1)


class TestUserLogin(unittest.TestCase):
    def test_baycom(self):
        login = ul.UserLogin('BAYCOM', PW, 'MD1BBS', rng=random.Random(3))
        line = login.challenge()
        self.assertTrue(line.startswith('MD1BBS> ') and line.endswith('\r'))
        pos = lp.parse_login_prompt(line)['baycom']
        answer = 'zz' + lp.baycom_expected(PW, pos) + 'yy'
        self.assertIsNone(login.feed(answer[:4]))                                 # line not complete
        self.assertEqual(login.feed(answer[4:] + '\rLB\r'), (True, 'LB\r'))

    def test_md5(self):
        login = ul.UserLogin('MD5', PW, 'MD1BBS')
        line = login.challenge()
        ch = lp.parse_login_prompt(line)['md5']
        self.assertEqual(line, f'MD1BBS> [{ch}]\r')
        self.assertEqual(login.feed(lp.md5_response(ch, PW).upper() + '\n'), (True, ''))
        login2 = ul.UserLogin('MD5', PW, 'MD1BBS')
        login2.challenge()
        self.assertEqual(login2.feed(lp.md5_response(ch, PW) + '\r'), (False, ''))   # old challenge

    def test_no_line_end_is_judged_at_1k(self):
        login = ul.UserLogin('BAYCOM', PW, 'MD1BBS')
        login.challenge()
        self.assertEqual(login.feed('x' * 1100), (False, ''))


class TestLockList(unittest.TestCase):
    """ Call lock in the security window (SKIZZE_CALL_SPERRE_GUI variant A, R28): list and lift. """
    def setUp(self):
        ul.reset()
        self.addCleanup(ul.reset)

    def test_locked_call_listed_and_expires(self):
        t = 1000000.0
        for i in range(ul.LOCK_FAILS):
            ul.note_fail('MD3USR-1', now=t + i * 60)
        ul.note_fail('MD4ABC', now=t)
        rows = ul.locked_calls(now=t + 300)
        self.assertEqual(rows[0], {'call': 'MD3USR', 'fails': ul.LOCK_FAILS, 'left': ul.LOCK_TIME - 60})
        self.assertEqual(rows[1], {'call': 'MD4ABC', 'fails': 1, 'left': 0})
        self.assertEqual(ul.locked_calls(now=t + 240 + ul.LOCK_TIME + ul.LOCK_WINDOW), [])
        self.assertNotIn('pw', str(rows).lower())

    def test_unlock_lifts_the_lock(self):
        for _ in range(ul.LOCK_FAILS):
            ul.note_fail('MD3USR')
        self.assertTrue(ul.is_locked('MD3USR'))
        self.assertTrue(ul.unlock('MD3USR-7'))                       # base call
        self.assertFalse(ul.is_locked('MD3USR'))
        self.assertEqual(ul.locked_calls(), [])
        self.assertFalse(ul.unlock('MD3USR'))

    def test_register_with_security(self):
        got = []
        sec = SimpleNamespace(register_lock_provider=lambda name, rows, unlock: got.append((name, rows, unlock)))
        self.assertTrue(ul.register_lock_provider(sec))
        self.assertEqual(got, [('bbs_call', ul.locked_calls, ul.unlock)])
        self.assertFalse(ul.register_lock_provider(SimpleNamespace()))   # older / Null security

        def broken(*_a):
            raise RuntimeError('x')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(ul.register_lock_provider(SimpleNamespace(register_lock_provider=broken)))


class FakeSecurity:
    """ Like core.security (report, login_wait of the LoginGuard: a wait after 5 failures per call). """
    active = True

    def __init__(self, reports):
        self.engine = SimpleNamespace(enabled=True)
        self.reports = reports
        self.seen = []                      # (ip, call) of every report
        self.fails = {}

    def report(self, service, ip, kind, port_id=-1, call='', **kw):
        self.reports.append((service, kind, kw))
        self.seen.append((ip, call))
        if kind == 'login_fail':
            self.fails[(service, call)] = self.fails.get((service, call), 0) + 1
        elif kind == 'login_ok':
            self.fails.pop((service, call), None)

    def login_wait(self, service, call):
        return 30.0 if self.fails.get((service, call), 0) >= 5 else 0.0

    def is_active(self):                    # like SecurityAPI.is_active (engine.is_active)
        enabled = self.engine.enabled
        return enabled() if callable(enabled) else enabled


class TestBoxLogin(unittest.TestCase):
    def setUp(self):
        ul.reset()
        self.reports = []
        self.sec = FakeSecurity(self.reports)
        patches = (
            patch('cli.cli_frontends.cliBOX.get_security', return_value=self.sec),
            patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE']),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def box(self, call='MD3USR-2', entries=None):
        c, sent = make_cli('BOX', call=call)
        c._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
        c._user_db = FakeUserDB(entries if entries is not None else {'MD3USR': ent()})
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {}}
        bbs.bbs_id_flag = b'[PoPT-2.127-BFHM$]'
        bbs.get_new_pn_count_by_call.return_value = 0
        c._aprs_chat_cmds = MagicMock()
        c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
        c._c_text = 'Welcome C-TEXT\r'
        c._user_db_ent.PRmail = 'MD3USR@MD1BBS.TEST'
        return c, sent

    def feed(self, c, text):
        c._raw_input = text.encode()
        c._s_user_login()

    def out(self, sent):
        return b''.join(sent).decode()

    def test_no_password_no_question(self):
        c, sent = self.box(entries={})
        c._s0()
        self.assertIn('Welcome C-TEXT', self.out(sent))
        self.assertEqual(c.state_index, 1)

    def test_right_answer_then_ctext_and_command(self):
        c, sent = self.box()
        c._s0()
        prompt = self.out(sent)
        self.assertNotIn('Welcome', prompt)
        self.assertNotIn('PoPT', prompt)                       # only the question before the login
        self.assertEqual(c.state_index, 15)
        pos = lp.parse_login_prompt(prompt)['baycom']
        sent.clear()
        with patch.object(type(c), 'exec_cmd', return_value='CMD-OUT\r') as exe:
            self.feed(c, 'ab' + lp.baycom_expected(PW, pos) + 'cd\rLB\r')
        out = self.out(sent)
        self.assertIn('Welcome C-TEXT', out)
        self.assertIn('[PoPT-2.127-BFHM$]', out)
        self.assertIn('CMD-OUT', out)
        exe.assert_called_once()
        self.assertEqual(c.state_index, 1)
        self.assertEqual(self.reports, [('bbs_login', 'login_ok', {'method': 'BAYCOM'})])

    def test_md5_answer(self):
        c, sent = self.box(entries={'MD3USR': ent(typ='MD5')})
        c._s0()
        ch = lp.parse_login_prompt(self.out(sent))['md5']
        self.feed(c, lp.md5_response(ch, PW) + '\r')
        self.assertIn('Welcome C-TEXT', self.out(sent))

    def test_wrong_answer_ends_connection_and_is_reported(self):
        c, sent = self.box()
        c._s0()
        sent.clear()
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.feed(c, 'totally-wrong\r')
        self.assertIn('Login failed', self.out(sent))
        self.assertNotIn('Welcome', self.out(sent))
        self.assertEqual(c._crone_state_index, 100)
        self.assertEqual(c.state_index, 5)
        self.assertFalse(any('totally-wrong' in line for line in logs.output))   # answer never logged
        self.assertEqual(self.reports, [('bbs_login', 'login_fail', {'method': 'BAYCOM'})])

    def test_fifth_fail_locks_the_call(self):
        for _ in range(5):
            c, sent = self.box()
            c._s0()
            with self.assertLogs('PoPT', level='WARNING'):
                self.feed(c, 'wrong\r')
        c, sent = self.box(call='MD3USR-9')
        with self.assertLogs('PoPT', level='INFO'):
            c._s0()
        self.assertIn('Login locked', self.out(sent))
        self.assertNotIn('MD1BBS>', self.out(sent))            # no question while locked
        self.assertEqual(c._crone_state_index, 100)

    def test_own_station_is_asked_but_never_locked(self):
        """ Review R19: the local link proves nothing (any remote user opens NODE -> BBS); own calls
            are asked like others, but never locked (user decision BBS-28). """
        for _ in range(5):
            c, sent = self.box(call='MD1NODE-5', entries={'MD1NODE': ent()})
            c._connection.is_local_link = lambda: True
            c._s0()
            self.assertEqual(c.state_index, 15)
            with self.assertLogs('PoPT', level='WARNING'):
                self.feed(c, 'wrong\r')
        self.assertFalse(ul.is_locked('MD1NODE'))
        c, sent = self.box(call='MD1NODE', entries={'MD1NODE': ent()})
        c._s0()
        self.assertNotIn('Login locked', self.out(sent))          # never the hard lock ...
        self.assertIn('try again in', self.out(sent))              # ... but the rising wait (R19d)

    def test_own_call_over_a_port_is_asked(self):
        """ Review R17b S1: over radio the own call can be faked. """
        c, sent = self.box(call='MD1NODE-5', entries={'MD1NODE': ent()})
        c._s0()
        self.assertNotIn('Welcome', self.out(sent))
        self.assertEqual(c.state_index, 15)

    def test_station_type_does_not_skip_the_login(self):
        """ Review R17b M1: TYP DIGI/NODE of an SSID entry (settable from outside) skips nothing. """
        for typ in ('DIGI', 'NODE', 'BBS'):
            ul.reset()
            c, sent = self.box(call='MD3USR-9')
            c._user_db_ent.TYP = typ
            c._s0()
            self.assertEqual(c.state_index, 15, typ)
            self.assertNotIn('[PoPT', self.out(sent))
            with patch.object(type(c), 'exec_cmd', return_value='CMD-OUT\r') as exe:
                c.change_cli_state(1)                           # even if something switches to state 1
                c._raw_input = b'ALTER PW OFF\r'
                c._s1()
            exe.assert_not_called()

    def test_state1_without_ctext_asks_first(self):
        """ Review R17b M1, second way: L4 auto login state 6 -> 1 without _s0. """
        c, sent = self.box()
        c.change_cli_state(1)
        with patch.object(type(c), 'exec_cmd', return_value='CMD-OUT\r') as exe:
            c._raw_input = b'A PW OFF\r'
            c._s1()
        exe.assert_not_called()
        self.assertEqual(c.state_index, 15)
        self.assertIsNotNone(lp.parse_login_prompt(self.out(sent))['baycom'])

    def test_telnet_fails_do_not_lock_the_call(self):
        """ Review R17b S2: over Telnet a faked call must not lock out the real user. """
        for _ in range(6):
            c, sent = self.box()
            c._connection.own_port.port_kind = 'TELNET'
            c._s0()
            if c.state_index == 15:
                with self.assertLogs('PoPT', level='WARNING'):
                    self.feed(c, 'wrong\r')
        self.assertFalse(ul.is_locked('MD3USR'))
        self.assertEqual(len(self.reports), 5)                  # the security system counts ...
        self.assertIn('try again in 30 s', self.out(sent))       # ... and the 6th attempt has to wait

    def test_parallel_sessions_cannot_get_around_the_wait(self):
        """ Review R19g SOLL 1: challenges sent before the 5th failure are not checked afterwards. """
        boxes = []
        for _ in range(8):
            c, sent = self.box()
            c._connection.own_port.port_kind = 'TELNET'
            c._s0()
            self.assertEqual(c.state_index, 15)
            boxes.append((c, sent))
        c, sent = boxes[-1]
        pos = lp.parse_login_prompt(self.out(sent))['baycom']
        for c, sent in boxes[:-1]:
            with self.assertLogs('PoPT', level='WARNING'):
                self.feed(c, 'wrong\r')
        c, sent = boxes[-1]
        with self.assertLogs('PoPT', level='WARNING'):
            self.feed(c, lp.baycom_expected(PW, pos) + '\r')      # right answer, but the wait runs
        self.assertNotIn('Welcome', self.out(sent))
        self.assertNotIn(('bbs_login', 'login_ok', {'method': 'BAYCOM'}), self.reports)

    def test_telnet_without_security_gets_the_call_lock(self):
        """ Review R19g SOLL 2: security switched off -> no endless guessing over Telnet. """
        self.sec.engine.enabled = False
        self.sec.login_wait = lambda service, call: 0.0          # like the engine while off
        for _ in range(ul.LOCK_FAILS):
            c, sent = self.box()
            c._connection.own_port.port_kind = 'TELNET'
            c._s0()
            with self.assertLogs('PoPT', level='WARNING'):
                self.feed(c, 'wrong\r')
        self.assertTrue(ul.is_locked('MD3USR'))
        c, sent = self.box()
        c._connection.own_port.port_kind = 'TELNET'
        with self.assertLogs('PoPT', level='INFO'):
            c._s0()
        self.assertIn('Login locked', self.out(sent))

    def test_failing_security_wait_falls_back_to_the_call_lock(self):
        """ AP-10 A2: login_wait raises -> no 'no wait': the call lock counts (also over Telnet). """
        def broken(service, call):
            raise RuntimeError('guard broken')
        self.sec.login_wait = broken
        for _ in range(ul.LOCK_FAILS):
            c, sent = self.box()
            c._connection.own_port.port_kind = 'TELNET'
            with self.assertLogs('PoPT', level='WARNING'):
                c._s0()
                self.assertEqual(c.state_index, 15)                 # still asked: nobody is shut out
                self.feed(c, 'wrong\r')
        self.assertTrue(ul.is_locked('MD3USR'))
        c, sent = self.box()
        c._connection.own_port.port_kind = 'TELNET'
        with self.assertLogs('PoPT', level='INFO'):
            c._s0()
        self.assertIn('Login locked', self.out(sent))

    def test_guard_follows_is_active_like_the_real_api(self):
        """ SECURITY>BBS-21: SecurityAPI has 'active' True also while off and no 'engine' attribute;
            only is_active() tells. Off -> the BBS call lock; a security without is_active -> call lock. """
        c, _ = self.box()
        for is_on, expected in ((False, False), (True, True)):
            stub = SimpleNamespace(active=True, _engine=SimpleNamespace(enabled=is_on),
                                   login_wait=lambda service, call: 0.0, is_active=lambda v=is_on: v)
            with patch('cli.cli_frontends.cliBOX.get_security', return_value=stub):
                self.assertIs(c._login_guard_on(), expected)
        old = SimpleNamespace(active=True, login_wait=lambda service, call: 0.0)
        with patch('cli.cli_frontends.cliBOX.get_security', return_value=old):
            self.assertFalse(c._login_guard_on())

    def test_unreadable_security_state_logs(self):
        """ AP-10 A2 (2): the state cannot be read -> False (call lock) and a log line. """
        def broken():
            raise RuntimeError('state broken')
        self.sec.engine.enabled = broken
        c, _ = self.box()
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(c._login_guard_on())

    def test_unreadable_userdb_no_login(self):
        """ AP-10 A1: the UserDB fails -> no login without the check, the session ends. """
        c, sent = self.box()
        def broken(call, add_new=True):
            raise OSError('db gone')
        c._user_db.get_entry = broken
        with self.assertLogs('PoPT', level='ERROR'):
            c._s0()
        out = self.out(sent)
        self.assertNotIn('Welcome', out)
        self.assertIn('Login not possible right now', out)
        self.assertEqual(c._crone_state_index, 100)
        self.assertTrue(c._login_gate())                            # every later path stays closed

    def test_telnet_guest_behind_local_link_has_to_wait(self):
        """ Review R19d: Telnet guest -> C BBS cannot guess the BBS password without end. """
        outs = []
        for _ in range(7):
            c, sent = self.box(call='MD3USR-7')
            origin = SimpleNamespace(to_call_str='MD3USR-7', is_local_link=None, axip_add=('', 0), via_calls=[],
                                     own_port=SimpleNamespace(port_kind='TELNET', get_telnet_sessions=lambda: [
                                         dict(call='MD3USR-7', ip='198.51.100.23')]))
            c._connection.is_local_link = lambda: True
            c._connection._wire = SimpleNamespace(LINK_Connection=origin)
            c._s0()
            if c.state_index == 15:
                with self.assertLogs('PoPT', level='WARNING'):
                    self.feed(c, 'wrong\r')
            outs.append(self.out(sent))
        self.assertEqual(len(self.reports), 5)
        self.assertTrue(all('try again in' in out for out in outs[5:]))
        self.assertEqual(set(self.sec.seen), {('198.51.100.23', 'MD3USR')})   # telnet IP, base call

    def test_origin_ip_two_sessions_same_call(self):
        """ Review P19 NIT-4: the Telnet session is found by the call; with two sessions of this call and
            different IPs no IP goes to the security system (not the wrong one). """
        def origin_with(sessions):
            return SimpleNamespace(to_call_str='MD3USR-7', is_local_link=None, axip_add=('', 0), via_calls=[],
                                   own_port=SimpleNamespace(port_kind='TELNET', get_telnet_sessions=lambda: sessions))
        for sessions, ip in (([dict(call='MD3USR-7', ip='198.51.100.23')], '198.51.100.23'),
                             ([dict(call='MD3USR-7', ip='198.51.100.23'), dict(call='MD3USR-7', ip='203.0.113.9')], ''),
                             ([dict(call='MD3USR-7', ip='198.51.100.23'), dict(call='MD3USR-7', ip='198.51.100.23'),
                               dict(call='MD5ABC', ip='203.0.113.9')], '198.51.100.23')):
            with self.subTest(sessions=sessions):
                c, _ = self.box(call='MD3USR-7')
                c._connection.is_local_link = lambda: True
                c._connection._wire = SimpleNamespace(LINK_Connection=origin_with(sessions))
                self.assertEqual(c._origin_ip(), ip)

    def test_forward_partner_is_not_asked(self):
        c, sent = self.box(call='MD7BOX', entries={'MD7BOX': ent()})
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST',
                                        'fwd_bbs_cfg': {'MD7BOX': {'dest_call': 'MD7BOX', 'port_id': 0}}}
        bbs.features_flag = ['F', 'M', 'H']
        c._connection.circuit = None
        c._s0()
        self.assertNotIn('MD1BBS>', self.out(sent))

    def test_other_base_call_than_the_partner_is_asked(self):
        """ Rights review L7: only the partner call skips the login; any SSID of it since BBS-76 (user). """
        c, sent = self.box(call='MD7BOY-5', entries={'MD7BOY': ent()})
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST',
                                        'fwd_bbs_cfg': {'MD7BOX': {'dest_call': 'MD7BOX', 'port_id': 0}}}
        c._connection.circuit = None
        c._s0()
        self.assertEqual(c.state_index, 15)


class TestAlterNotLogged(unittest.TestCase):
    def test_password_never_in_command_log(self):
        """ Review R17b M2: 'A PW <password>' must not reach the command log. """
        from cli import cli_cmd_log
        c, _ = make_cli('BOX')
        c._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
        self.assertEqual(c._cmd_meta['ALTER'].log_args, 'none')
        event = cli_cmd_log.make_event(c._connection, 'BOX', 'ALTER', ['PW', 'Geheim123'], 'ok', False,
                                       c._cmd_meta['ALTER'].log_args)
        self.assertNotIn('Geheim123', repr(event))


class FakeEntryDB(FakeUserDB):
    """ get_entry with add_new creates the entry (like UserDB). """
    def get_entry(self, call, add_new=True):
        self.asked.append((call, add_new))
        if call not in self.entries and add_new:
            self.entries[call] = SimpleNamespace(bbs_pw='', bbs_pw_type='OFF')
        return self.entries.get(call)


def proven(**kw):
    """ Entry of a user who logs in over Telnet with his own telnet password (call proven, L18). """
    return SimpleNamespace(**dict(dict(bbs_pw='', bbs_pw_type='OFF', telnet_access='password',
                                       telnet_pw_hash='pbkdf2$x', blocked=False), **kw))


class TestAlter(unittest.TestCase):
    def box(self, call='MD3USR-2', entries=None, telnet=True):
        c, sent = make_cli('BOX', call=call)
        c._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
        c._to_call = call.split('-')[0]
        self.db = FakeEntryDB(entries if entries is not None else {'MD3USR': proven()})
        c._user_db = self.db
        c._connection.own_port.port_kind = 'TELNET' if telnet else 'AXIP'
        return c, sent

    def alter(self, c, line):
        c.set_parameter([w.encode() for w in line.split(' ') if w])
        return c._cmd_box_alter()

    def test_set_append_and_switch_on(self):
        c, _ = self.box()
        out = self.alter(c, 'PW k3x9q')
        self.assertIn('5 characters', out)
        self.assertIn('A LO BAYCOM', out)                  # hint: still off
        self.alter(c, 'PW Zt7')                            # OpenBCM: appends
        ent = self.db.entries['MD3USR']                    # always the base call entry
        self.assertEqual(ent.bbs_pw, 'k3x9qZt7')
        self.assertEqual(ent.bbs_pw_type, 'OFF')
        out = self.alter(c, 'LO md5')
        self.assertEqual(ent.bbs_pw_type, 'MD5')
        self.assertIn('LOGINPWTYPE: MD5', out)
        c.set_parameter([])
        self.assertIn('PW: set', c._cmd_box_alter())

    def test_password_never_in_log_or_answer(self):
        c, _ = self.box()
        c.set_parameter([b'PW', b'geheimXY'])
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            out = c._cmd_box_alter()
        self.assertNotIn('geheimXY', out)
        self.assertFalse(any('geheimXY' in line for line in logs.output))

    def test_telnet_no_radio_note(self):
        c, _ = self.box(telnet=True)
        self.assertNotIn('over radio', self.alter(c, 'PW k3x9qZt7'))

    def test_radio_note_when_changed_over_radio(self):
        c, _ = self.box(entries={'MD3USR': SimpleNamespace(bbs_pw='k3x9q', bbs_pw_type='MD5')}, telnet=False)
        c._user_login_passed = True                                          # MD5 login answered right
        self.assertIn('over radio', self.alter(c, 'PW Zt7'))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'k3x9qZt7')      # change after login: ok

    def test_first_password_only_with_proven_call(self):
        """ Rights review L18: a faked call must not set the first password and lock out the owner. """
        for telnet, entries in ((False, {}),                                       # radio, unknown call
                                (False, {'MD3USR': proven()}),                     # radio
                                (True, {}),                                        # Telnet guest
                                (True, {'MD3USR': proven(telnet_access='call')}),  # Telnet by call only
                                (True, {'MD3USR': proven(telnet_pw_hash=None)}),
                                (True, {'MD3USR': proven(blocked=True)})):
            with self.subTest(telnet=telnet, entries=entries):
                c, _ = self.box(entries=entries, telnet=telnet)
                self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))
                self.assertEqual(getattr(self.db.entries.get('MD3USR'), 'bbs_pw', ''), '')

    def test_set_but_off_not_changed_by_faked_call(self):
        """ Security review P19 MUSS-1: password stored, login still OFF, no BBS login, call not proven
            (radio, Telnet guest / by call): A PW, A LO and A PW OFF change nothing. """
        for telnet, extra in ((False, {}), (True, {'telnet_access': 'call'}), (True, {'telnet_pw_hash': None})):
            for line in ('PW x9', 'LO MD5', 'LO BAYCOM', 'PW OFF', 'PW', 'LO OFF'):
                with self.subTest(telnet=telnet, extra=extra, line=line):
                    c, _ = self.box(entries={'MD3USR': proven(bbs_pw='k3x9q', **extra)}, telnet=telnet)
                    self.assertIn('only after the BBS login', self.alter(c, line))
                    ent = self.db.entries['MD3USR']
                    self.assertEqual((ent.bbs_pw, ent.bbs_pw_type), ('k3x9q', 'OFF'))

    def test_set_but_off_changed_with_proof_or_login(self):
        c, _ = self.box(entries={'MD3USR': proven(bbs_pw='k3x9q')}, telnet=True)      # proven Telnet call
        self.alter(c, 'LO MD5')
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw_type, 'MD5')
        c, _ = self.box(entries={'MD3USR': SimpleNamespace(bbs_pw='k3x9q', bbs_pw_type='MD5')}, telnet=False)
        self.assertIn('only after the BBS login', self.alter(c, 'LO OFF'))              # login not passed
        c._user_login_passed = True
        self.alter(c, 'LO OFF')
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw_type, 'OFF')

    def test_lo_hints(self):
        """ Review P19 SOLL-1: 'A LO' alone suggests MD5, BAYCOM gets the note about listening. """
        c, _ = self.box(entries={'MD3USR': proven(bbs_pw='k3x9qZt7')}, telnet=True)
        self.assertIn('A LO MD5 (recommended)', self.alter(c, 'LO'))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw_type, 'OFF')
        self.assertIn('Prefer MD5', self.alter(c, 'LO BAYCOM'))
        self.assertNotIn('Prefer MD5', self.alter(c, 'LO MD5'))

    def test_show_without_login(self):
        c, _ = self.box(entries={'MD3USR': proven(bbs_pw='k3x9q')}, telnet=False)
        c.set_parameter([])
        self.assertIn('PW: set', c._cmd_box_alter())

    def local_link(self, c, origin_kind, origin_call='MD3USR-2'):
        """ c._connection becomes the BBS side of a local link NODE -> BBS (like core/routing/local_link). """
        origin = SimpleNamespace(to_call_str=origin_call, own_port=SimpleNamespace(port_kind=origin_kind),
                                 is_local_link=None)
        uplink = SimpleNamespace(LINK_Connection=origin)
        c._connection.is_local_link = lambda: True
        c._connection._wire = uplink
        c._connection.own_port.port_kind = ''
        return origin

    def test_local_link_proves_nothing(self):
        """ Review R19 (L18): NODE -> BBS over the local link counts as the way the user came in on. """
        c, _ = self.box(entries={'MD3USR': proven()}, telnet=False)
        self.local_link(c, 'KISS')                                              # radio user via node
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))
        c, _ = self.box(entries={'MD3USR': proven()}, telnet=False)
        self.local_link(c, 'TELNET')                                            # telnet user via node
        self.assertIn('stored', self.alter(c, 'PW k3x9qZt7'))
        c, _ = self.box(entries={'MD3USR': proven()}, telnet=False)
        self.local_link(c, 'TELNET', origin_call='MD9EVL')                      # other call at the origin
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))
        c, _ = self.box(entries={'MD3USR': proven()}, telnet=False)
        c._connection.is_local_link = lambda: True                              # unknown origin
        c._connection._wire = None
        self.assertIn('First password only', self.alter(c, 'PW k3x9qZt7'))

    def test_delete(self):
        for line in ('PW OFF', 'PW'):
            c, _ = self.box(entries={'MD3USR': proven(bbs_pw='k3x9qZt7', bbs_pw_type='BAYCOM')})
            self.assertIn('deleted', self.alter(c, line))
            self.assertEqual((self.db.entries['MD3USR'].bbs_pw, self.db.entries['MD3USR'].bbs_pw_type),
                             ('', 'OFF'))

    def test_limits_and_errors(self):
        c, _ = self.box(entries={'MD3USR': proven(bbs_pw='x' * 35)})
        self.assertIn('too long', self.alter(c, 'PW abcde'))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'x' * 35)          # unchanged
        c, _ = self.box()
        self.assertIn('Set a password first', self.alter(c, 'LO BAYCOM'))
        self.alter(c, 'PW ab cd')
        self.assertIn('at least 5', self.alter(c, 'LO BAYCOM'))
        self.assertIn('LOGINPWTYPE: MD5', self.alter(c, 'LOGINPWTYPE MD5'))   # long form
        c.set_parameter([b'LO', b'MD2'])
        self.assertIn('Invalid Parameter', c._cmd_box_alter())
        c.set_parameter([b'XYZ'])
        self.assertIn('Invalid Parameter', c._cmd_box_alter())

    def test_show(self):
        c, _ = self.box()
        c.set_parameter([])
        out = c._cmd_box_alter()
        self.assertIn('PW: none', out)
        self.assertIn('LOGINPWTYPE: OFF', out)

    def test_a_resolves_to_alter_in_box(self):
        from cli_fake import resolve
        c, _ = make_cli('BOX')
        c._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
        self.assertEqual(resolve(c, 'A'), 'ALTER')


class TestPoptToPopt(unittest.TestCase):
    """ S7: PoPT client (BaycomLogin, auto login) against the PoPT BOX login, both procedures. """
    def test_client_answers_server(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        for pw_type in ('BAYCOM', 'MD5'):
            for parm in ([1, 0, 'SYS'], [1, 40, 'SYS']):            # without and with fill characters
                with self.subTest(pw_type=pw_type, parm=parm):
                    server = ul.UserLogin(pw_type, PW, 'MD1BBS')
                    client = BaycomLogin(sys_pw=PW, sys_pw_parm=parm, pw_type=pw_type, expected_call='MD1BBS')
                    answer = client.step('Connected\r' + server.challenge())
                    self.assertTrue(answer)
                    self.assertEqual(server.feed(answer), (True, ''))

    def test_wrong_client_password_fails(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        for pw_type in ('BAYCOM', 'MD5'):
            server = ul.UserLogin(pw_type, PW, 'MD1BBS', rng=random.Random(5))
            client = BaycomLogin(sys_pw='Q' * 13, sys_pw_parm=[1, 0, 'SYS'], pw_type=pw_type, expected_call='MD1BBS')
            self.assertEqual(server.feed(client.step(server.challenge())), (False, ''))


if __name__ == '__main__':
    unittest.main()
