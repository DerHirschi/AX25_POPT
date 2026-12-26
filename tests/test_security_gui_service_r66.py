"""
R66 S3.1, order D (KOORDINATION, plan DEV-Core/berichte/BAUPLAN_S3_1_GUI_LISTENER.md): the security service 'gui' of
the remote GUI listener (doc/protokolle/fern_gui.md 2, 4.1-4.3, 9).

- login_fail bans an address after 3 per hour, like web_sys; addresses on the protect list (127.0.0.1, SSH tunnel)
  are never banned - there the brake per account waits after 3 failures, also for an unknown call;
- token_reuse and ticket_bad: rule gui_misuse, warn;
- never behind a reverse proxy: a trusted proxy entry for 'gui' is dropped, X-Forwarded-For is never believed;
- the brake per account never gives way: a full table of waiting calls does not push out a real account, the new
  call waits too, with one notice.
Calls MD<n>xxx, IPs RFC 5737 and loopback.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from core.security import lines, rules, stats
from core.security.config import getNew_security_cfg, normalize_security_cfg
from core.security.login_guard import IPLoginGuard, LoginGuard
from core.security.proxy import client_ip
from tests.test_security_core import Clock, make_engine

CALL = 'MD1GUI'
OTHER = 'MD2GUI'
IP_A = '203.0.113.31'
LOOP = '127.0.0.1'
PROXY = '198.51.100.7'


class TestRules(unittest.TestCase):
    def test_service_known_and_tcp(self):
        self.assertIn('gui', rules.KNOWN_SERVICES)
        self.assertIn('gui', rules.TCP_SERVICES)
        self.assertIn('gui', rules.NO_PROXY_SERVICES)
        self.assertEqual(rules.LOGIN_FREE['gui'], 3)
        self.assertIn('gui', rules.LOGIN_STRICT)

    def test_defaults(self):
        built = rules.build_rules(rules.default_rules_cfg())
        self.assertEqual(rules.RULE_DEFS['login_fail']['per_service']['gui'],
                         {'count': 3, 'window': 3600, 'mode': 'ban'})
        login = built['login_fail'].at('gui')
        self.assertEqual((login.count, login.window, login.mode), (3, 3600, 'ban'))
        token = built['gui_misuse']
        self.assertEqual((set(token.events), set(token.services), token.mode),
                         ({'token_reuse', 'ticket_bad'}, {'gui'}, 'warn'))
        self.assertIn('gui', built['http_abuse'].services)

    def test_event_kinds_line_and_group(self):
        for kind in ('token_reuse', 'ticket_bad'):
            self.assertIn(kind, rules.EVENT_KINDS)
            self.assertIn(kind, lines.SERVICE_EVENTS['gui'])
            self.assertEqual(stats.group_of(kind), 'login')

    def test_texts_in_every_language(self):
        from cfg import string_tab_security as tab
        for key in ('sec_svc_gui', 'sec_kind_token_reuse', 'sec_kind_ticket_bad', 'sec_rule_gui_misuse',
                    'sec_rule_help_gui_misuse', 'sec_ntc_login_table_full'):
            self.assertIn(key, tab._DE_EN, key)
            self.assertEqual(len(tab._OTHER.get(key, ())), 9, key)          # nl .. es: no English stand-ins
            texts = tab.STR_TABLE_SECURITY[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)


class TestNoProxy(unittest.TestCase):
    def test_config_drops_a_gui_proxy(self):
        cfg = getNew_security_cfg()
        cfg['trusted_proxies'] = {'gui': [{'net': PROXY, 'note': ''}], 'web_sys': [{'net': PROXY, 'note': ''}]}
        new = normalize_security_cfg(cfg)
        self.assertNotIn('gui', new['trusted_proxies'])
        self.assertIn('web_sys', new['trusted_proxies'])                 # counter-check

    def test_xff_never_read_for_gui(self):
        sec = SimpleNamespace(is_trusted_proxy=lambda service, ip: True)    # even if something says "trusted"
        self.assertEqual(client_ip('gui', PROXY, IP_A, sec=sec), PROXY)
        self.assertEqual(client_ip('web_sys', PROXY, IP_A, sec=sec), IP_A)  # counter-check: web believes it

    def test_engine_never_trusts_a_proxy_for_gui(self):
        clock, path = Clock(), tempfile.mkdtemp(prefix='popt_sec_')
        try:
            eng = make_engine(clock, path)
            eng._proxies['gui'] = eng._proxies.get('web_sys') or SimpleNamespace(contains=lambda ip: True)
            self.assertFalse(eng.is_trusted_proxy('gui', PROXY))
        finally:
            eng.f2b.set_enabled(False)
            shutil.rmtree(path, ignore_errors=True)


class TestBrakePerAccount(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.guard = LoginGuard(clock=self.clock)

    def waits(self, service, call, num):
        out = []
        for _ in range(num):
            self.guard.fail(service, call)
            out.append(self.guard.wait(service, call))
        return out

    def test_gui_waits_after_three(self):
        self.assertEqual(self.waits('gui', CALL, 5), [0, 0, 30, 60, 120])
        self.assertEqual(self.waits('web_sys', CALL, 5), [0, 0, 0, 0, 30])   # counter-check: other services keep 5

    def test_unknown_call_waits_the_same(self):
        # the guard never asks the user DB: a made-up call is counted like a real one (no account oracle)
        self.assertEqual(self.waits('gui', 'MD9ZZZ', 4), self.waits('gui', CALL, 4))

    def test_ip_brake_keeps_its_own_free(self):
        guard = IPLoginGuard(clock=self.clock)
        for _ in range(9):
            guard.fail('gui', IP_A)
        self.assertEqual(guard.wait('gui', IP_A), 0)                        # 10 free per address


class TestStrictTable(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.told = []
        self.guard = LoginGuard(max_entries=3, clock=self.clock, on_saturated=self.told.append)

    def fill_waiting(self, service, calls):
        for call in calls:
            for _ in range(4):
                self.guard.fail(service, call)

    def test_flood_does_not_free_a_victim(self):
        self.fill_waiting('gui', (CALL, 'MD3AAA', 'MD3AAB'))
        victim = self.guard.wait('gui', CALL)
        self.assertGreater(victim, 0)
        for n in range(20):                                          # many made-up calls
            self.guard.fail('gui', f'MD4{n:03d}'[:6])
        self.assertEqual(self.guard.wait('gui', CALL), victim)             # still waits, entry kept
        self.assertGreater(self.guard.wait('gui', 'MD5NEW'), 0)            # a new call waits too (fail closed)
        self.assertEqual(set(self.told), {'gui'})

    def test_saturation_ends(self):
        self.fill_waiting('gui', (CALL, 'MD3AAA', 'MD3AAB'))
        self.guard.fail('gui', 'MD5NEW')
        self.assertGreater(self.guard.wait('gui', 'MD5NEW'), 0)
        self.clock.add(rules_base() + 1)
        self.assertEqual(self.guard.wait('gui', 'MD5NEW'), 0)

    def test_other_service_flood_keeps_gui_waits(self):
        self.fill_waiting('gui', (CALL,))
        self.fill_waiting('prp', ('MD3AAA', 'MD3AAB'))
        for n in range(20):
            self.fill_waiting('prp', (f'MD6{n:03d}'[:6],))
        self.assertGreater(self.guard.wait('gui', CALL), 0)                # never pushed out by prp

    def test_non_strict_service_keeps_old_eviction(self):
        guard = LoginGuard(max_entries=3, clock=self.clock)
        for call in ('MD3AAA', 'MD3AAB', 'MD3AAC', 'MD3AAD'):
            for _ in range(6):
                guard.fail('prp', call)
        self.assertEqual(len(guard), 3)                                    # counter-check: prp evicts as before

    def test_notice_callback_error_is_harmless(self):
        guard = LoginGuard(max_entries=1, clock=self.clock, on_saturated=lambda svc: 1 / 0)
        for _ in range(4):
            guard.fail('gui', CALL)
        self.assertEqual(guard.fail('gui', OTHER), 4)
        self.assertGreater(guard.wait('gui', OTHER), 0)


def rules_base():
    from core.security.login_guard import BASE
    return BASE


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()

    def tearDown(self):
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def fails(self, ip, num, call=CALL):
        for _ in range(num):
            self.eng.report('gui', ip, 'login_fail', call=call)
            self.clock.add(1)
        self.eng.pump()

    def test_bans_after_three(self):
        self.eng = make_engine(self.clock, self.dir)
        self.fails(IP_A, 2)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.fails(IP_A, 1)
        ban = self.eng.bans.get(IP_A)
        self.assertEqual((ban['rule'], ban['service']), ('login_fail', 'gui'))

    def test_loopback_never_banned_account_waits(self):
        self.eng = make_engine(self.clock, self.dir, protect_private=True)
        self.fails(LOOP, 3)
        self.assertFalse(self.eng.bans.is_banned(LOOP))
        self.assertEqual(self.eng.login_wait_ip('gui', LOOP), 0.0)          # protect list: no address brake
        self.assertGreater(self.eng.login_wait('gui', CALL), 0)             # the account brake holds
        self.assertEqual(self.eng.login_wait('gui', OTHER), 0)              # per account

    def test_token_misuse_warns_only(self):
        self.eng = make_engine(self.clock, self.dir)
        for kind in ('token_reuse', 'ticket_bad', 'token_reuse'):
            self.eng.report('gui', IP_A, kind)
            self.clock.add(1)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertTrue(any(a.get('rule') == 'gui_misuse' for a in self.eng._alerts))

    def test_full_table_raises_one_notice(self):
        self.eng = make_engine(self.clock, self.dir)
        self.eng.logins.max_entries = 2
        for call in (CALL, OTHER):
            for _ in range(4):
                self.eng.logins.fail('gui', call)
        for n in range(5):
            self.eng.logins.fail('gui', f'MD7{n:03d}'[:6])
        found = [n for n in self.eng.notices.list() if n.get('kind') == 'login_table_full']
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['args'].get('service'), 'gui')


if __name__ == '__main__':
    unittest.main()
