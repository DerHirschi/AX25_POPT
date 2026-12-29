""" DEV-Web W2a: BBS-Web account by radio confirmation (web/register.py), password change, HTTP routes. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import math
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import web.auth
from web import register
from web.api_bbs import install_bbs_api
from web.auth import Account, STATE_FULL, STATE_LIMITED, STATE_OFF, UserDBAccounts, verify_web_password
from web.register import (CODE_ALPHABET, CODE_LEN, CODE_TTL, CONF_EXPIRED, CONF_LOCKED, CONF_LOGIN, CONF_NO,
                          CONF_OFF, CONF_OK, MAX_CODE_TRIES, REG_BAD_CALL, REG_OFF, REG_OK, REG_OWNER, REG_WAIT,
                          START_FREE, Registrations, box_text, box_web, clean_code, confirm_code)
from web.server import WebListener
from tests.test_web_server import FakeSec, LOCAL, make_hook

PW = 'korrekt-pferd-42'
PW2 = 'neues-pferd-4711'


class Clock:
    def __init__(self):
        self.t = 1800000000.0

    def __call__(self):
        return self.t


class MemAccounts:
    """ The user DB as far as the web account goes. """

    def __init__(self, **entries):
        self.entries = entries          # call -> dict(web_state, web_pw_hash, blocked)
        self.writes = []

    def lookup(self, call):
        e = self.entries.get(call)
        if e is None:
            return None
        return Account(call, e.get('web_pw_hash') or '', e.get('web_state') or STATE_OFF, e.get('blocked', False))

    def state(self, call):
        e = self.entries.get(call)
        return None if e is None else (e.get('web_state', ''), e.get('blocked', False))

    def write(self, call, add_new=False, **fields):
        if call not in self.entries:
            if not add_new:
                return False
            self.entries[call] = {}
        self.entries[call].update(fields)
        self.writes.append((call, fields))
        return True


class Sec:
    def __init__(self):
        self.audits = []
        self.fails = []

    def audit(self, action, call='', ip='', **detail):
        self.audits.append((action, call, detail))

    def login_fail(self, ip, call, reason='', attempt=0):
        self.fails.append((ip, call, reason))

    def actions(self):
        return [a[0] for a in self.audits]


def fast_hash():
    """ PBKDF2 with few iterations: the tests check the flow, test_web_auth checks the cost. """
    return mock.patch.object(web.auth, 'WEB_ITERATIONS', 1000)


class TestCode(unittest.TestCase):
    def test_alphabet(self):
        for ch in '0O1IL2Z5S8B6GQ':
            self.assertNotIn(ch, CODE_ALPHABET)
        code = register.new_code()
        self.assertEqual(len(code), CODE_LEN)
        self.assertTrue(all(c in CODE_ALPHABET for c in code))

    def test_clean_code(self):
        self.assertEqual(clean_code(' acde-fhjk '), 'ACDEFHJK')
        self.assertEqual(clean_code('ACDEFHJ0'), '')        # 0 never in a code
        self.assertEqual(clean_code('ACDE'), '')
        self.assertEqual(clean_code(None), '')
        self.assertEqual(clean_code('A' * 100), '')


class TestRegistrations(unittest.TestCase):
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.clock = Clock()
        self.sec = Sec()
        self.acc = MemAccounts(MD1ABC={'web_state': ''}, MD2XYZ={'web_state': STATE_FULL, 'web_pw_hash': 'x'},
                               MD3BAD={'web_state': '', 'blocked': True}, MD4OFF={'web_state': STATE_OFF})
        self.notes = []
        self.changed = []
        self.reg = Registrations(self.acc, self.sec, notify=lambda c, e, i: self.notes.append((c, e, i)),
                                 on_change=self.changed.append, clock=self.clock)

    def start(self, call='MD1ABC', pw=PW, ip='192.0.2.10'):
        result, key, code, valid = self.reg.start(call, pw, True, ip)
        self.assertEqual(result, REG_OK, key)
        self.assertEqual(valid, int(CODE_TTL))
        return code

    def test_confirm_new_account_limited(self):
        code = self.start()
        self.assertTrue(self.reg.is_open('MD1ABC'))
        self.assertEqual(self.acc.writes, [])                       # nothing in the user DB before the radio
        self.assertEqual(self.reg.confirm('md1abc-7', code.lower(), channel='port 1'), CONF_OK)   # SSID, case
        entry = self.acc.entries['MD1ABC']
        self.assertEqual(entry['web_state'], STATE_LIMITED)
        self.assertTrue(verify_web_password(PW, entry['web_pw_hash']))
        self.assertNotIn(PW, json.dumps(self.acc.writes))
        self.assertEqual(self.notes[0][:2], ('MD1ABC', 'web_activated'))
        self.assertEqual(self.changed, ['MD1ABC'])
        self.assertIn(('web_confirm', 'MD1ABC', {'new': True, 'state': STATE_LIMITED, 'via': 'port 1'}),
                      self.sec.audits)
        self.assertFalse(self.reg.is_open('MD1ABC'))
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_NO)        # used once

    def test_without_approval_full(self):
        self.reg.approve = False
        self.assertEqual(self.reg.confirm('MD1ABC', self.start()), CONF_OK)
        self.assertEqual(self.acc.entries['MD1ABC']['web_state'], STATE_FULL)

    def test_unknown_call_gets_entry(self):
        self.assertEqual(self.reg.confirm('MD5NEW', self.start('MD5NEW')), CONF_OK)
        self.assertEqual(self.acc.entries['MD5NEW']['web_state'], STATE_LIMITED)

    def test_forgotten_password_keeps_state(self):
        self.assertEqual(self.reg.confirm('MD2XYZ', self.start('MD2XYZ', PW2)), CONF_OK)
        self.assertEqual(self.acc.entries['MD2XYZ']['web_state'], STATE_FULL)
        self.assertTrue(verify_web_password(PW2, self.acc.entries['MD2XYZ']['web_pw_hash']))
        self.assertEqual(self.notes[0][:2], ('MD2XYZ', 'web_pw_reset'))

    def test_code_of_other_call_refused_and_dropped(self):
        code = self.start('MD1ABC')
        self.assertEqual(self.reg.confirm('MD2XYZ', code), CONF_NO)
        self.assertFalse(self.reg.is_open('MD1ABC'))                # the code leaked: gone
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_NO)
        fail = [a for a in self.sec.audits if a[0] == 'web_confirm_fail'][0]
        self.assertEqual(fail[2]['why'], 'code_of_other_call')
        self.assertEqual(self.acc.writes, [])

    def test_expired(self):
        code = self.start()
        self.clock.t += CODE_TTL + 1
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_EXPIRED)
        self.assertEqual(self.acc.writes, [])

    def test_wrong_codes_slow_down_never_drop(self):
        """ SECURITY>WEB-23 W3: wrong WEBCODEs no longer throw the owner's registration away; past
        MAX_CODE_TRIES the call waits (no code is compared), afterwards the right code still works """
        code = self.start()
        wrong = 'A' * CODE_LEN if code != 'A' * CODE_LEN else 'C' * CODE_LEN
        for _ in range(MAX_CODE_TRIES):
            self.assertEqual(self.reg.confirm('MD1ABC', wrong), CONF_NO)
        self.assertTrue(self.reg.is_open('MD1ABC'))
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_NO)                    # waits now
        self.assertEqual(self.sec.audits[-1][2]['why'], 'wait')
        self.clock.t += register.CODE_WAIT_BASE + 1
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_OK)
        self.assertEqual(self.reg.code_wait.wait(('MD1ABC', '')), 0.0)

    def test_guessing_without_open_registration_counts(self):
        """ W-24 NIT: codes guessed by a call without an own open registration also make it wait; the sysop's
        cancel ends the wait (else no way to unlock it) """
        for _ in range(MAX_CODE_TRIES):
            self.assertEqual(self.reg.confirm('MD1ABC', 'A' * CODE_LEN), CONF_NO)
        self.assertGreater(self.reg.code_wait.wait(('MD1ABC', '')), 0)
        code = self.start()
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_NO)                    # waits
        self.reg.cancel('MD1ABC')
        self.assertEqual(self.reg.code_wait.wait(('MD1ABC', '')), 0.0)
        self.assertEqual(self.reg.confirm('MD1ABC', self.start()), CONF_OK)
        self.assertEqual(self.reg.code_wait.wait(('MD2XYZ', '')), 0.0)                       # counter-check

    def test_wrong_codes_lock_only_their_way_and_5_min(self):
        """ O-9 (2) / hunt O-2 (Sec-24: yes): a stranger with the owner's call on another way (port 2, l4,
        telnet) makes only that way wait - the owner confirms on his radio port; a wait is never longer than
        5 min; the right code on one way ends the wait of all ways; cancel ends all. """
        self.assertEqual(register.CODE_WAIT_MAX, 300.0)
        code = self.start()
        wrong = 'A' * CODE_LEN if code != 'A' * CODE_LEN else 'C' * CODE_LEN
        for _ in range(MAX_CODE_TRIES + 20):
            self.reg.confirm('MD1ABC', wrong, channel='port 2')
        self.assertEqual(self.reg.confirm('MD1ABC', code, channel='port 2'), CONF_NO)     # that way waits
        self.assertLessEqual(self.reg.code_wait.wait(('MD1ABC', 'port 2')), 300.0)
        self.assertEqual(self.reg.code_wait.wait(('MD1ABC', 'port 1')), 0.0)
        self.clock.t += 301
        self.assertEqual(self.reg.code_wait.wait(('MD1ABC', 'port 2')), 0.0)              # at most 5 min
        for _ in range(MAX_CODE_TRIES + 1):
            self.reg.confirm('MD1ABC', wrong, channel='telnet')
        self.assertGreater(self.reg.code_wait.wait(('MD1ABC', 'telnet')), 0)
        self.assertEqual(self.reg.confirm('MD1ABC', code, channel='port 1'), CONF_OK)     # the owner on his port
        self.assertEqual(self.reg.code_wait.wait(('MD1ABC', 'telnet')), 0.0)              # all ways free
        for _ in range(MAX_CODE_TRIES + 1):
            self.reg.confirm('MD5XYZ', wrong, channel='l4')
        self.reg.cancel('MD5XYZ')
        self.assertEqual(self.reg.code_wait.wait(('MD5XYZ', 'l4')), 0.0)

    def test_blocked_and_off_never_confirmed(self):
        for call in ('MD3BAD', 'MD4OFF'):
            self.assertEqual(self.reg.confirm(call, self.start(call)), CONF_LOCKED, call)
        self.assertEqual(self.acc.writes, [])
        self.assertEqual(self.notes, [])

    def test_bbs_password_needs_login(self):
        code = self.start()
        self.assertEqual(self.reg.confirm('MD1ABC', code, login_required=True, logged_in=False), CONF_LOGIN)
        self.assertEqual(self.reg.confirm('MD1ABC', code, login_required=True, logged_in=True), CONF_OK)

    def test_new_registration_replaces_old(self):
        old = self.start()
        new = self.start(pw=PW2)
        if old != new:
            self.assertEqual(self.reg.confirm('MD1ABC', old), CONF_NO)
        self.assertEqual(self.reg.confirm('MD1ABC', new), CONF_OK)
        self.assertTrue(verify_web_password(PW2, self.acc.entries['MD1ABC']['web_pw_hash']))

    def test_start_refusals(self):
        self.assertEqual(self.reg.start('nocall', PW, True, '192.0.2.1')[0], REG_BAD_CALL)
        self.assertEqual(self.reg.start('MD1ABC', PW, False, '192.0.2.1')[0], REG_OWNER)
        self.assertEqual(self.reg.start('MD1ABC', PW, 'yes', '192.0.2.1')[0], REG_OWNER)
        self.assertEqual(self.reg.start('MD1ABC', 'kurz', True, '192.0.2.1')[0], 'web_pw_short')
        self.assertEqual(self.reg.start('MD1ABC', 'xx-md1abc-xx', True, '192.0.2.1')[0], 'web_pw_call')
        self.assertFalse(self.reg.is_open('MD1ABC'))
        self.reg.enabled = False
        self.assertEqual(self.reg.start('MD1ABC', PW, True, '192.0.2.1')[0], REG_OFF)
        self.assertEqual(self.reg.confirm('MD1ABC', 'ACDEFHJK'), CONF_OFF)

    def test_starts_per_ip_limited(self):
        for i in range(START_FREE):
            self.start('MD1AB%d' % i, ip='192.0.2.20')
        self.assertEqual(self.reg.start('MD1ABC', PW, True, '192.0.2.20')[0], REG_WAIT)
        self.assertEqual(self.sec.fails[-1], ('192.0.2.20', 'MD1ABC', 'register_wait'))
        self.start('MD1ABC', ip='192.0.2.21')                       # other IP unaffected
        self.clock.t += 61
        self.start('MD1ABD', ip='192.0.2.20')

    def test_starts_per_ipv6_64_and_overall(self):
        """ SECURITY>WEB-23 W2: starts count per /64; and all clients together at most START_GLOBAL per
        START_GLOBAL_S, so many addresses cannot keep the PBKDF2 slots of the login busy """
        for i in range(START_FREE):
            self.start('MD1AB%d' % i, ip='2001:db8:5:6::%x' % (i + 1))
        self.assertEqual(self.reg.start('MD1ABC', PW, True, '2001:db8:5:6::99')[0], REG_WAIT)
        self.clock.t += register.START_MAX + 1
        nets = ('192.0.2.%d', '198.51.100.%d', '203.0.113.%d')       # START_NET each (W-24 S2)
        for i in range(register.START_GLOBAL):                     # the first starts left the window
            self.start('MD2X%02d' % i, ip=nets[i % 3] % (i + 10))
        self.assertEqual(self.reg.start('MD1ABC', PW, True, '203.0.113.7')[0], REG_WAIT)
        self.assertEqual(self.sec.fails[-1], ('203.0.113.7', 'MD1ABC', 'register_wait'))
        self.clock.t += register.START_GLOBAL_S + 1
        self.start('MD1ABC', ip='203.0.113.7')

    def test_one_network_gets_a_third_of_the_quota(self):
        """ SECURITY>WEB-24 S2: one /48 (many /64 with free starts each) or /24 uses at most START_NET of the
        global quota; other networks still start (counter-check). Logged once, audited; REG_BUSY is no start. """
        from web.register import START_NET
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for i in range(START_NET):
                self.start('MD3X%02d' % i, ip='2001:db8:7:%x::1' % i)
            self.assertEqual(self.reg.start('MD1ABC', PW, True, '2001:db8:7:ff::1')[0], REG_WAIT)
            self.assertEqual(self.reg.start('MD1ABC', PW, True, '2001:db8:7:fe::1')[0], REG_WAIT)
        self.assertEqual(len([ln for ln in logs.output if 'registration starts full' in ln]), 1)
        self.assertIn('web_register_quota', self.sec.actions())
        self.start('MD1ABC', ip='2001:db8:8::1')                       # another /48
        self.start('MD1ABD', ip='192.0.2.10')
        # busy (no PBKDF2 slot): not counted
        before = len(self.reg._starts)
        with mock.patch.object(self.reg, '_slots') as slots:
            slots.acquire.return_value = False
            self.assertEqual(self.reg.start('MD1ABE', PW, True, '198.51.100.3')[0], register.REG_BUSY)
        self.assertEqual(len(self.reg._starts), before)

    def test_refund_takes_back_exactly_its_own_start(self):
        """ SECURITY>WEB-26 NIT: a busy start gives back its own entry, not the last one (another network's) """
        mine = self.reg._global_start('198.51.100.0/24')
        other = self.reg._global_start('203.0.113.0/24')                 # came in meanwhile
        same = self.reg._global_start('198.51.100.0/24')                 # equal values, other start
        self.reg._global_refund(mine)
        self.assertEqual([list(e) for e in self.reg._starts], [other, same])
        self.assertIs(self.reg._starts[1], same)
        self.reg._global_refund(mine)                                    # twice: nothing more goes
        self.assertEqual(len(self.reg._starts), 2)

    def test_foreign_start_never_blocks_the_owner(self):
        """ SECURITY>WEB-23 W3: a start for MD1ABC from a stranger leaves the owner's own start possible; both
        codes are open, the one typed on the radio counts and ends the other one """
        foreign = self.start(pw=PW2, ip='198.51.100.66')
        own = self.start(ip='192.0.2.10')
        self.assertEqual([r['ip'] for r in self.reg.list_open()], ['198.51.100.66', '192.0.2.10'])
        self.assertEqual(self.reg.confirm('MD1ABC', own), CONF_OK)
        self.assertTrue(verify_web_password(PW, self.acc.entries['MD1ABC']['web_pw_hash']))
        self.assertFalse(self.reg.is_open('MD1ABC'))
        self.assertEqual(self.reg.confirm('MD1ABC', foreign), CONF_NO)

    def test_per_call_one_per_client_never_pushed_out(self):
        """ SECURITY>WEB-24 W3: starts from further clients (here 4 and more /64) never push the owner's open
        registration out; the same client replaces its own """
        first = self.start(ip='192.0.2.10')
        own = self.start(ip='192.0.2.10')                             # same client: replaces its own
        self.assertEqual(len(self.reg.list_open()), 1)
        self.assertEqual(self.reg.confirm('MD1ABC', first), CONF_NO)
        for n in range(8):                                            # own /64 each, below START_GLOBAL
            self.start(pw=PW2, ip='2001:db8:%x::1' % (n + 1))
        self.assertEqual(len(self.reg.list_open()), 9)
        self.assertIn('192.0.2.10', [r['ip'] for r in self.reg.list_open()])
        self.assertNotIn('web_register_replaced', self.sec.actions())
        self.assertEqual(self.reg.confirm('MD1ABC', own), CONF_OK)  # the owner's code still counts

    def test_per_call_bound_waits_never_replaces(self):
        """ At PER_CALL a further client waits (REG_WAIT, login_fail) - the open ones stay. The bound is above
        what the global start rate opens within a code lifetime, and below MAX_OPEN. """
        from web.register import CODE_TTL, MAX_OPEN, PER_CALL, START_GLOBAL, START_GLOBAL_S
        self.assertGreaterEqual(PER_CALL, START_GLOBAL * math.ceil(CODE_TTL / START_GLOBAL_S))
        self.assertLess(PER_CALL, MAX_OPEN)
        own = self.start(ip='192.0.2.10')
        with mock.patch.object(register, 'PER_CALL', 3):
            self.start(pw=PW2, ip='2001:db8:1::1')
            self.start(pw=PW2, ip='2001:db8:2::1')
            res = self.reg.start('MD1ABC', PW2, True, '2001:db8:3::1')
            self.assertEqual(res[0], REG_WAIT)
            self.assertEqual(self.sec.fails[-1], ('2001:db8:3::1', 'MD1ABC', 'register_full'))
            self.assertEqual(len(self.reg.list_open()), 3)
            self.start(pw=PW, ip='2001:db8:1::5')                     # a client already open replaces its own
        self.assertEqual(self.reg.confirm('MD1ABC', own), CONF_OK)

    def test_other_ip_after_expiry(self):
        self.start(ip='192.0.2.10')
        self.clock.t += CODE_TTL + 1
        code = self.start(pw=PW2, ip='192.0.2.99')
        self.assertEqual(self.reg.confirm('MD1ABC', code), CONF_OK)

    def test_change_password(self):
        self.reg.confirm('MD1ABC', self.start())
        self.changed.clear()
        self.assertEqual(self.reg.change_password('MD1ABC', 'falsch-falsch', PW2, '192.0.2.5'), 'web_pw_old')
        self.assertEqual(self.sec.fails[-1], ('192.0.2.5', 'MD1ABC', 'pw_change_old'))
        self.assertEqual(self.reg.change_password('MD1ABC', PW, 'kurz', '192.0.2.5'), 'web_pw_short')
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '192.0.2.5'), '')
        self.assertTrue(verify_web_password(PW2, self.acc.entries['MD1ABC']['web_pw_hash']))
        self.assertEqual(self.changed, ['MD1ABC'])
        self.assertIn('web_pw_change', self.sec.actions())
        self.assertEqual(self.notes[-1][:2], ('MD1ABC', 'web_pw_changed'))

    def test_change_password_guessing_slowed(self):
        """ Hunt R42 W-H12: wrong old passwords count per call; past BACKOFF_FREE the change waits (no PBKDF2),
        even with the right one, until the wait is over. The login of the owner is not touched. """
        from web.auth import BACKOFF_BASE, BACKOFF_FREE
        self.reg.confirm('MD1ABC', self.start())
        for _ in range(BACKOFF_FREE):
            self.assertEqual(self.reg.change_password('MD1ABC', 'falsch-falsch', PW2, '192.0.2.5'), 'web_pw_old')
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '192.0.2.5'), 'web_pw_wait')
        self.assertEqual(self.sec.fails[-1], ('192.0.2.5', 'MD1ABC', 'pw_change_wait'))
        self.assertTrue(verify_web_password(PW, self.acc.entries['MD1ABC']['web_pw_hash']))     # unchanged
        self.clock.t += BACKOFF_BASE + 1
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '192.0.2.5'), '')
        self.assertEqual(self.reg.pw_backoff.wait('MD1ABC|'), 0.0)                      # success resets

    def test_thief_never_slows_the_owners_change(self):
        """ SECURITY>WEB-24 W1: the wait counts per session. A thief with a stolen session guessing the old
        password waits; the owner in his own session changes the password at once (and so ends the thief's). """
        from web.auth import BACKOFF_FREE
        self.reg.confirm('MD1ABC', self.start())
        for _ in range(BACKOFF_FREE + 3):
            self.reg.change_password('MD1ABC', 'falsch-falsch', PW2, '198.51.100.66', session='thief')
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '198.51.100.66', session='thief'),
                         'web_pw_wait')                                                # counter-check
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '192.0.2.5', session='owner'), '')
        self.assertTrue(verify_web_password(PW2, self.acc.entries['MD1ABC']['web_pw_hash']))

    def test_change_password_needs_login_state(self):
        self.reg.confirm('MD1ABC', self.start())
        self.acc.entries['MD1ABC']['web_state'] = STATE_OFF
        self.assertEqual(self.reg.change_password('MD1ABC', PW, PW2, '192.0.2.5'), 'web_pw_old')

    def test_sysop_state_and_reset(self):
        self.reg.confirm('MD1ABC', self.start())
        self.changed.clear()
        self.assertTrue(self.reg.sysop_set_state('MD1ABC', STATE_FULL, by='MD9SYS'))
        self.assertEqual(self.acc.entries['MD1ABC']['web_state'], STATE_FULL)
        self.assertEqual(self.changed, [])                         # approving keeps the sessions
        self.assertTrue(self.reg.sysop_set_state('MD1ABC', STATE_OFF))
        self.assertEqual(self.changed, ['MD1ABC'])
        self.assertFalse(self.reg.sysop_set_state('MD1ABC', 'admin'))
        self.assertFalse(self.reg.sysop_set_state('MD7NIX', STATE_FULL))
        self.assertFalse(self.reg.sysop_set_state('MD3BAD', STATE_FULL))     # no web account
        self.assertTrue(self.reg.sysop_reset('MD1ABC'))
        self.assertEqual(self.acc.entries['MD1ABC']['web_state'], '')
        self.assertIsNone(self.acc.entries['MD1ABC']['web_pw_hash'])
        self.assertIn('web_sysop_reset', self.sec.actions())

    def test_notify_failure_does_not_undo(self):
        def broken(*_):
            raise RuntimeError('BBS down')
        self.reg.notify = broken
        self.assertEqual(self.reg.confirm('MD1ABC', self.start()), CONF_OK)
        self.assertEqual(self.acc.entries['MD1ABC']['web_state'], STATE_LIMITED)


class TestBoxCommand(unittest.TestCase):
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(register.set_active, None)

    def test_box_web(self):
        register.set_active(None)
        self.assertEqual(box_web('MD1ABC', 'ACDEFHJK'), CONF_OFF)
        self.assertEqual(box_web('MD1ABC', '  '), 'usage')
        acc = MemAccounts(MD1ABC={'web_state': ''})
        reg = Registrations(acc, Sec())
        register.set_active(reg)
        code = reg.start('MD1ABC', PW, True, '192.0.2.1')[2]
        self.assertEqual(box_web('MD1ABC-3', ' ' + code + ' ', channel='port 0'), CONF_OK)

    def test_confirm_code(self):
        register.set_active(None)
        self.assertEqual(confirm_code('MD1ABC', 'ACDEFHJK', lang='en'), (False, box_text(CONF_OFF, 'en')))
        reg = Registrations(MemAccounts(MD1ABC={'web_state': ''}), Sec())
        register.set_active(reg)
        code = reg.start('MD1ABC', PW, True, '192.0.2.1')[2]
        self.assertEqual(confirm_code('MD1ABC', code, login_required=True), (False, box_text(CONF_LOGIN)))
        self.assertEqual(confirm_code('MD1ABC', code, login_required=True, logged_in=True), (True, box_text(CONF_OK)))
        self.assertIn('WEBCODE', box_text('usage', 'de'))

    def test_texts(self):
        for lang in ('de', 'en', 'nl'):
            for key in (CONF_OK, CONF_NO, CONF_EXPIRED, CONF_LOCKED, CONF_LOGIN, CONF_OFF, 'usage'):
                self.assertTrue(box_text(key, lang))
                box_text(key, lang).encode('ascii')         # goes over the radio: plain ASCII
        self.assertEqual(box_text(CONF_OK, 'fr'), box_text(CONF_OK, 'en'))
        self.assertEqual(box_text('???', 'de'), box_text(CONF_NO, 'de'))


class FakeDB:
    def __init__(self):
        self._lock = threading.RLock()
        self.entries = {'MD1ABC': SimpleNamespace(web_state='', web_pw_hash=None, gui_role='', Encoding='')}
        self.saved = 0

    def get_entry(self, call, add_new=True):
        if call not in self.entries and add_new:
            self.entries[call] = SimpleNamespace(web_state='', web_pw_hash=None, gui_role='', Encoding='')
        return self.entries.get(call)

    def save_data(self):
        self.saved += 1


class TestUserDBWrite(unittest.TestCase):
    def test_write_only_web_fields(self):
        db = FakeDB()
        acc = UserDBAccounts(user_db=db, global_rights={'block_list': ['MD3BAD']})
        self.assertEqual(acc.state('MD1ABC'), ('', False))
        self.assertIsNone(acc.state('MD7NIX'))
        self.assertTrue(acc.write('MD1ABC', web_state=STATE_LIMITED, web_pw_hash='h'))
        self.assertEqual(db.entries['MD1ABC'].web_state, STATE_LIMITED)
        self.assertEqual(db.saved, 1)
        self.assertFalse(acc.write('MD1ABC', gui_role='admin'))         # never the role
        self.assertFalse(acc.write('MD1ABC', web_state=STATE_FULL, rights='admin'))
        self.assertEqual(db.entries['MD1ABC'].gui_role, '')
        self.assertFalse(acc.write('MD7NIX', web_state=STATE_FULL))     # no new entry unless asked
        self.assertTrue(acc.write('MD7NIX', add_new=True, web_state=STATE_LIMITED))
        db.entries['MD3BAD'] = SimpleNamespace(web_state='')
        self.assertEqual(acc.state('MD3BAD'), ('', True))


class TestSysopLists(unittest.TestCase):
    def test_list_accounts(self):
        db = FakeDB()
        db.db = db.entries
        db.entries['MD1ABC'].web_state = STATE_LIMITED
        db.entries['MD1ABC'].web_pw_set = '2026-12-20'
        db.entries['MD1ABC'].web_pw_hash = 'secret-hash'
        db.entries['MD2XYZ'] = SimpleNamespace(web_state='')
        db.entries['MD3BAD'] = SimpleNamespace(web_state=STATE_FULL)
        db.entries['MD1ABC-5'] = SimpleNamespace(web_state=STATE_FULL)      # SSID entries carry no account
        acc = UserDBAccounts(user_db=db, global_rights={'block_list': ['MD3BAD']})
        rows = acc.list_accounts()
        self.assertEqual(rows, [{'call': 'MD1ABC', 'state': STATE_LIMITED, 'pw_set': '2026-12-20', 'blocked': False},
                                {'call': 'MD3BAD', 'state': STATE_FULL, 'pw_set': '', 'blocked': True}])
        self.assertNotIn('secret-hash', json.dumps(rows))

    def test_list_open_without_code(self):
        with fast_hash():
            clock = Clock()
            reg = Registrations(MemAccounts(), Sec(), clock=clock)
            code = reg.start('MD1ABC', PW, True, '192.0.2.9')[2]
            clock.t += 60 * 10
            rows = reg.list_open()
        self.assertEqual(rows, [{'call': 'MD1ABC', 'minutes': 20, 'ip': '192.0.2.9', 'target': 'web'}])  # target: PRIO 175
        self.assertNotIn(code, json.dumps(rows))


class TestRegisterHttp(unittest.TestCase):
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(register.set_active, None)
        self.sec = FakeSec()
        self.acc = MemAccounts(MD1ABC={'web_state': ''})
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.notes = []
        self.api = install_bbs_api(self.listener, self.acc, notify=lambda c, e, i: self.notes.append((c, e)))
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)

    def req(self, method, path, body=None, cookie='', csrf=''):
        headers = {'Host': self.host}
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-CSRF'] = csrf
        self.c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        r = self.c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None), r.getheader('Set-Cookie')

    def anon(self):
        _, data, set_cookie = self.req('GET', '/api/session')
        return set_cookie.split(';')[0], data['csrf']

    def login(self, pw=PW):
        cookie, csrf = self.anon()
        status, data, set_cookie = self.req('POST', '/api/login', {'call': 'MD1ABC', 'password': pw}, cookie, csrf)
        return status, (set_cookie.split(';')[0] if set_cookie else ''), (data or {}).get('csrf', '')

    def test_register_confirm_login(self):
        cookie, csrf = self.anon()
        self.assertEqual(self.req('POST', '/api/register', {'call': 'MD1ABC', 'password': PW, 'owner': True},
                                  cookie)[0], 403)              # CSRF
        status, data, _ = self.req('POST', '/api/register', {'call': 'MD1ABC', 'password': PW, 'owner': True},
                                   cookie, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(data['cmd'], 'WEBCODE ' + data['code'])
        self.assertEqual(self.login()[0], 401)                  # not yet confirmed
        self.assertEqual(box_web('MD1ABC', data['code']), CONF_OK)
        status, user_cookie, _ = self.login()
        self.assertEqual(status, 200)
        self.assertEqual(self.req('GET', '/api/me', cookie=user_cookie)[1], {'user': 'MD1ABC', 'state': STATE_LIMITED, 'converse': False, 'aprs_map': False,
                                                                   'mail': {'manage': False, 'send': False, 'send_bulletins': False}})
        self.assertEqual(self.notes, [('MD1ABC', 'web_activated')])

    def test_register_errors(self):
        cookie, csrf = self.anon()
        status, data, _ = self.req('POST', '/api/register', {'call': 'MD1ABC', 'password': 'kurz', 'owner': True},
                                   cookie, csrf)
        self.assertEqual((status, data['key']), (400, 'web_pw_short'))
        status, data, _ = self.req('POST', '/api/register', {'call': 'MD1ABC', 'password': PW}, cookie, csrf)
        self.assertEqual((status, data['key']), (400, REG_OWNER))
        self.api.registrations.enabled = False
        self.assertEqual(self.req('POST', '/api/register', {'call': 'MD1ABC', 'password': PW, 'owner': True},
                                  cookie, csrf)[0], 404)

    def test_password_change_ends_other_sessions(self):
        reg = self.api.registrations
        box_web('MD1ABC', reg.start('MD1ABC', PW, True, '192.0.2.1')[2])
        _, first, _ = self.login()
        _, second, csrf2 = self.login()
        status, data, set_cookie = self.req('POST', '/api/password', {'old': PW, 'new': PW2}, second, csrf2)
        self.assertEqual(status, 200)
        third = set_cookie.split(';')[0]
        self.assertEqual(self.req('GET', '/api/me', cookie=first)[0], 401)     # other session ended
        self.assertEqual(self.req('GET', '/api/me', cookie=second)[0], 401)    # old token replaced
        self.assertEqual(self.req('GET', '/api/me', cookie=third)[0], 200)
        self.assertEqual(self.login(PW)[0], 401)
        self.assertEqual(self.login(PW2)[0], 200)

    def test_password_change_thief_cannot_block_owner(self):
        """ SECURITY>WEB-24 W1 over the API: wrong old passwords in a stolen session make only that session wait;
        the owner's change in his own session goes through and ends the thief's session """
        from web.auth import BACKOFF_FREE
        reg = self.api.registrations
        box_web('MD1ABC', reg.start('MD1ABC', PW, True, '192.0.2.1')[2])
        _, thief, csrf_t = self.login()
        _, owner, csrf_o = self.login()
        for _ in range(BACKOFF_FREE):
            self.assertEqual(self.req('POST', '/api/password', {'old': 'falsch-falsch', 'new': PW2}, thief,
                                      csrf_t)[1]['key'], 'web_pw_old')
        self.assertEqual(self.req('POST', '/api/password', {'old': PW, 'new': PW2}, thief, csrf_t)[1]['key'],
                         'web_pw_wait')                                         # counter-check: the thief waits
        status, _, _ = self.req('POST', '/api/password', {'old': PW, 'new': PW2}, owner, csrf_o)
        self.assertEqual(status, 200)
        self.assertEqual(self.req('GET', '/api/me', cookie=thief)[0], 401)

    def test_password_change_db_not_writable_503(self):
        """ R21c NIT: a user DB write error is temporary for the user (503, old password stays), logged. """
        reg = self.api.registrations
        box_web('MD1ABC', reg.start('MD1ABC', PW, True, '192.0.2.1')[2])
        _, cookie, csrf = self.login()
        with mock.patch.object(reg.accounts, 'write', return_value=False), \
                self.assertLogs('PoPT', level='ERROR') as logs:
            status, _, _ = self.req('POST', '/api/password', {'old': PW, 'new': PW2}, cookie, csrf)
        self.assertEqual(status, 503)
        self.assertIn('MD1ABC', '\n'.join(logs.output))
        self.assertNotIn(PW2, '\n'.join(logs.output))
        self.assertEqual(self.req('GET', '/api/me', cookie=cookie)[0], 200)       # session kept
        self.assertEqual(self.login(PW)[0], 200)

    def test_password_change_session_end_fails_recheck_ends_old(self):
        """ CLEANUP>WEB-2 B10: ending the sessions at once fails -> ERROR line, and the account recheck
        ends the old session by its password fingerprint. """
        reg = self.api.registrations
        box_web('MD1ABC', reg.start('MD1ABC', PW, True, '192.0.2.1')[2])
        _, first, _ = self.login()
        _, second, csrf2 = self.login()

        def broken(call):
            raise RuntimeError('store gone')
        reg.on_change = broken
        with self.assertLogs('PoPT', level='ERROR') as logs:
            status, _, set_cookie = self.req('POST', '/api/password', {'old': PW, 'new': PW2}, second, csrf2)
        self.assertEqual(status, 200)
        self.assertIn('sessions of MD1ABC not ended after an account change', logs.output[0])
        third = set_cookie.split(';')[0]
        # at once, not after SESSION_RECHECK: every request of the call rechecks now (fail closed)
        self.assertEqual(self.req('GET', '/api/me', cookie=first)[0], 401)         # old password: ended
        self.assertEqual(self.req('GET', '/api/me', cookie=third)[0], 200)         # new one lives
        self.assertEqual(self.req('GET', '/api/me', cookie=third)[0], 200)

    def test_changed_hook_raises_switches_recheck_on(self):
        failed = []

        def broken(call):
            raise RuntimeError('x')
        reg = register.Registrations(MemAccounts(), SimpleNamespace(), on_change=broken,
                                     on_change_failed=failed.append)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            reg._changed('MD1ABC')
        self.assertEqual((failed, len(logs.output)), (['MD1ABC'], 1))
        reg.on_change_failed = broken
        with self.assertLogs('PoPT', level='ERROR') as logs:
            reg._changed('MD1ABC')                                  # never raises
        self.assertEqual(len(logs.output), 2)

    def test_recheck_error_fail_closed_logged(self):
        reg = self.api.registrations
        box_web('MD1ABC', reg.start('MD1ABC', PW, True, '192.0.2.1')[2])
        _, cookie, _ = self.login()
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()
        with mock.patch('web.server.SESSION_RECHECK', 0.0), \
                mock.patch.object(self.api.accounts, 'lookup', side_effect=OSError('db gone')), \
                self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(self.req('GET', '/api/me', cookie=cookie)[0], 401)
        self.assertIn('account recheck failed (OSError)', '\n'.join(logs.output))

    def test_password_change_needs_login(self):
        cookie, csrf = self.anon()
        self.assertEqual(self.req('POST', '/api/password', {'old': PW, 'new': PW2}, cookie, csrf)[0], 401)


if __name__ == '__main__':
    unittest.main()
