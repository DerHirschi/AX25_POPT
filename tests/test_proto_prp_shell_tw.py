"""
Testwache PRIO 104 (KOORDINATION): blind spec tests for doc/protokolle/prp.md appendix D (admin console, sub-op 18
SHELL), branch feature/prp-r71-konsole-spec 002976f99. The code (prp/prp_shell/*) is not built: a Testwache
oracle written from the spec runs now (D.2 settings, D.4 keys/tags/counters, D.5 check order and the re-check per
line, D.8 brake, D.9 audit fail-closed, D.3 denied names); ImplTest parts run once prp/prp_shell exists.
Synthetic values only (calls MD<n>xxx, no real keys).
"""
import cli  # noqa: F401
import fnmatch
import hashlib
import hmac
import importlib.util
import json
import os
import posixpath
import unittest

BUILT = importlib.util.find_spec('prp.prp_shell') is not None if importlib.util.find_spec('prp') else False


# ------------------------------------------------------------------------------------------------ oracle
class Oracle:
    DEFAULTS = dict(admin_shell=False, admin_shell_calls=[], admin_shell_root_ok=False, admin_shell_idle_min=60,
                    admin_shell_session_h=8, admin_shell_out_kb=16, admin_shell_rate_pct=30,
                    admin_shell_transcript=False)
    RANGES = dict(admin_shell_idle_min=(10, 480), admin_shell_session_h=(1, 24), admin_shell_out_kb=(1, 256),
                  admin_shell_rate_pct=(10, 50))
    SWITCHES = ('admin_shell', 'admin_shell_root_ok', 'admin_shell_transcript')

    @classmethod
    def normalize(cls, raw):
        out = dict(cls.DEFAULTS)
        raw = raw if isinstance(raw, dict) else {}
        for k in cls.SWITCHES:
            out[k] = raw.get(k) is True
        for k, (lo, hi) in cls.RANGES.items():
            v = raw.get(k)
            out[k] = v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else cls.DEFAULTS[k]
        calls = raw.get('admin_shell_calls')
        out['admin_shell_calls'] = [str(c).upper() for c in calls if str(c).strip().lower() not in ('*', 'all')] \
            if isinstance(calls, list) else []
        return out

    @staticmethod
    def session_key(shell_key, pw, nonce, client, server):
        if len(nonce) != 16 or len(shell_key) != 16:
            return None
        client, server = client.upper(), server.upper()
        if client == server:
            return None
        h = hashlib.sha256(pw.encode()).digest()
        return hmac.new(shell_key, b'PRP-SHELL|v1|' + h + nonce + client.encode() + b'|' + server.encode(),
                        hashlib.sha256).digest()

    @staticmethod
    def canon(msg):
        data = {k: v for k, v in msg.items() if k not in ('op', 'c', 'rc', 't')}
        return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')

    @classmethod
    def tag(cls, ks, direction, op, ctr, msg, rctr=None):
        r = b'\x00' if rctr is None else b'\x01' + rctr.to_bytes(4, 'big')
        return hmac.new(ks, b'PRP-SHELL-TAG|v1|' + direction.encode() + bytes([op]) + ctr.to_bytes(4, 'big') + r
                        + cls.canon(msg), hashlib.sha256).digest()[:6].hex()

    class Verifier:
        """ server side of one login: CTR above the last accepted, 3 wrong tags end shell and login """
        def __init__(self, ks):
            self.ks, self.last, self.bad, self.ended = ks, 0, 0, None

        def accept(self, op, msg):
            if self.ended:
                return False
            c, t = msg.get('c'), msg.get('t')
            ok = (isinstance(c, int) and c > self.last and isinstance(t, str)
                  and hmac.compare_digest(t, Oracle.tag(self.ks, 'C>S', op, c, msg)))
            if ok:
                self.last = c
                return True
            self.bad += 1
            if self.bad >= 3:
                self.ended = 'signature'
            return False

    class Brake:
        """ D.8: per base call 3 counted refusals in 10 min -> 30 min, doubling to 24 h; global > 10/h -> 15 min """
        def __init__(self):
            self.ref, self.block, self.span, self.glob, self.gpause = {}, {}, {}, [], 0.0

        @staticmethod
        def base(call):
            return call.split('-')[0].upper()

        def blocked(self, call, now):
            return self.block.get(self.base(call), 0.0) > now or self.gpause > now

        def refused(self, call, now):
            b = self.base(call)
            if self.block.get(b, 0.0) > now:
                self.span[b] = min(self.span[b] * 2, 24 * 3600)
                self.block[b] = now + self.span[b]
            else:
                lst = [t for t in self.ref.get(b, []) if now - t < 600] + [now]
                self.ref[b] = lst
                if len(lst) >= 3:
                    self.span[b] = 1800
                    self.block[b] = now + 1800
                    self.ref[b] = []
            self.glob = [t for t in self.glob if now - t < 3600] + [now]
            if len(self.glob) > 10:
                self.gpause = now + 900

    @staticmethod
    def check(st, op='open'):
        """ D.5 order -> (reason, signed) ; '' = passed """
        try:
            login_ok = st['login'] and st['signed']
            if st['admin_shell'] is not True:
                return ('shell off' if login_ok else 'refused'), False
            if not (st['platform'].startswith('linux') or st['platform'] == 'darwin'):
                return ('no console on this platform' if login_ok else 'refused'), False
            if st['euid'] == 0 and st['root_ok'] is not True:
                return ('PoPT runs as root, see settings' if login_ok else 'refused'), False
            if not st['login']:
                return 'login required', False
            if not st['signed']:
                return 'signed admin request required', False
            if st['role'] != 'admin':
                return 'refused', False
            if not st['key'] or not st['tag_ok']:
                return 'refused', False
            if st['braked']:
                return 'refused', True
            if op == 'open' and st['call'].upper() not in Oracle.normalize(
                    {'admin_shell_calls': st['calls']})['admin_shell_calls']:
                return 'call not released for the shell', True
            if op == 'open' and st['other_shell']:
                return 'another shell is open', True
            return '', True
        except Exception:       # fail-closed
            return 'refused', False

    @staticmethod
    def run_line(line, audit):
        """ D.9: a line that cannot be written to the audit is not passed to the shell """
        if len(line) > 256:
            return 'line too long', False
        if any(ord(ch) < 32 and ch != '\t' or ord(ch) == 127 for ch in line):
            return 'control characters', False
        try:
            if audit(line) is False:
                raise OSError('audit')
        except Exception:
            return 'audit unavailable', False
        return '', True

    @staticmethod
    def denied(name):
        """ D.3: prp_shell* never listed or downloaded, also with ../ and any letter case """
        n = posixpath.normpath(str(name).replace('\\', '/')).lower()
        return any(fnmatch.fnmatch(part, 'prp_shell*') for part in n.split('/'))


OK_STATE = dict(admin_shell=True, platform='linux', euid=1000, root_ok=False, login=True, signed=True, role='admin',
                key=True, tag_ok=True, braked=False, call='MD2ADM-1', calls=['MD2ADM-1'], other_shell=False)


class OracleRules(unittest.TestCase):
    O = Oracle
    KEY = bytes(range(16))
    NONCE = bytes(range(100, 116))

    # ---- D.2 settings: only exactly True, ranges, '*'/'all'
    def test_switches_only_exactly_true(self):
        for v in (1, 'True', 'true', 'on', [True], None):
            with self.subTest(v=v):
                self.assertFalse(self.O.normalize({'admin_shell': v})['admin_shell'])
        self.assertTrue(self.O.normalize({'admin_shell': True})['admin_shell'])

    def test_out_of_range_is_default(self):
        for k, (lo, hi) in self.O.RANGES.items():
            with self.subTest(k=k):
                self.assertEqual(self.O.normalize({k: lo - 1})[k], self.O.DEFAULTS[k])
                self.assertEqual(self.O.normalize({k: hi + 1})[k], self.O.DEFAULTS[k])
                self.assertEqual(self.O.normalize({k: True})[k], self.O.DEFAULTS[k])
                self.assertEqual(self.O.normalize({k: hi})[k], hi)

    def test_star_and_all_are_no_entry(self):
        self.assertEqual(self.O.normalize({'admin_shell_calls': ['*', 'ALL', 'all', 'MD2ADM-1']})
                         ['admin_shell_calls'], ['MD2ADM-1'])

    # ---- D.4 keys and tags
    def test_session_key_needs_16_byte_nonce_and_distinct_calls(self):
        for n in (15, 17, 0, 32):
            self.assertIsNone(self.O.session_key(self.KEY, 'pw', bytes(n), 'MD2ADM-1', 'MD1SRV'))
        self.assertIsNone(self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'md2adm-1'))
        self.assertIsNotNone(self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV'))

    def test_session_key_needs_key_and_password(self):
        base = self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV')
        self.assertNotEqual(base, self.O.session_key(bytes(16), 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV'))
        self.assertNotEqual(base, self.O.session_key(self.KEY, 'pw2', self.NONCE, 'MD2ADM-1', 'MD1SRV'))
        self.assertNotEqual(base, self.O.session_key(self.KEY, 'pw', bytes(16), 'MD2ADM-1', 'MD1SRV'))
        self.assertNotEqual(base, self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD1SRV', 'MD2ADM-1'))

    def test_tag_binds_direction_op_counters_and_data(self):
        ks = self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV')
        msg = {'op': 2, 'c': 5, 'd': 'ls'}
        t = self.O.tag(ks, 'C>S', 2, 5, msg)
        self.assertEqual(len(t), 12)
        for other in (self.O.tag(ks, 'S>C', 2, 5, msg), self.O.tag(ks, 'C>S', 5, 5, msg),
                      self.O.tag(ks, 'C>S', 2, 6, msg), self.O.tag(ks, 'C>S', 2, 5, {'d': 'ls '}),
                      self.O.tag(ks, 'C>S', 2, 5, msg, rctr=5)):
            self.assertNotEqual(t, other)
        self.assertEqual(t, self.O.tag(ks, 'C>S', 2, 5, {'d': 'ls', 'c': 99, 't': 'x', 'op': 7}),
                         'op, c, rc, t are not in DATA')

    def signed(self, ks, c, d='ls', op=2):
        m = {'c': c, 'd': d}
        m['t'] = self.O.tag(ks, 'C>S', op, c, m)
        return m

    def test_replay_and_old_counter_refused(self):
        ks = self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV')
        v = self.O.Verifier(ks)
        m1 = self.signed(ks, 1)
        self.assertTrue(v.accept(2, m1))
        self.assertFalse(v.accept(2, m1), 'replay of the same frame')
        self.assertTrue(v.accept(2, self.signed(ks, 3)))
        self.assertFalse(v.accept(2, self.signed(ks, 2)), 'older CTR')

    def test_three_wrong_tags_end_the_session(self):
        ks = self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV')
        v = self.O.Verifier(ks)
        for i in range(3):
            v.accept(2, {'c': 10 + i, 'd': 'x', 't': '000000000000'})
        self.assertEqual(v.ended, 'signature')
        self.assertFalse(v.accept(2, self.signed(ks, 20)))

    def test_new_login_new_key_old_frames_useless(self):
        ks1 = self.O.session_key(self.KEY, 'pw', self.NONCE, 'MD2ADM-1', 'MD1SRV')
        ks2 = self.O.session_key(self.KEY, 'pw', bytes(range(16)), 'MD2ADM-1', 'MD1SRV')
        self.assertFalse(self.O.Verifier(ks2).accept(2, self.signed(ks1, 1)))

    # ---- D.8 brake: listener tags do not lock the admin out
    def test_wrong_tags_in_a_session_count_once(self):
        b = self.O.Brake()
        b.refused('MD2ADM-1', 0)            # one session ended by forged tags = one refusal
        b.refused('MD2ADM-1', 100)          # another session the same
        self.assertFalse(b.blocked('MD2ADM-1', 200), 'two forged sessions do not block')

    def test_three_refused_opens_block_30_min_doubling_to_24h(self):
        b = self.O.Brake()
        for t in (0, 60, 120):
            b.refused('MD2ADM-1', t)
        self.assertTrue(b.blocked('MD2ADM-7', 130), 'per base call')
        self.assertFalse(b.blocked('MD2ADM-1', 120 + 1801))
        spans = []
        for i in range(10):
            b.refused('MD2ADM', 130 + i)
            spans.append(b.span['MD2ADM'])
        self.assertEqual(spans[:3], [3600, 7200, 14400])
        self.assertEqual(max(spans), 24 * 3600)

    def test_three_refusals_outside_10_min_no_block(self):
        b = self.O.Brake()
        for t in (0, 400, 800):
            b.refused('MD2ADM-1', t)
        self.assertFalse(b.blocked('MD2ADM-1', 801))

    def test_global_pause(self):
        b = self.O.Brake()
        for i in range(11):
            b.refused(f'MD{i % 9 + 1}X{i:02d}', i * 300)
        self.assertTrue(b.blocked('MD9NEW', 11 * 300))

    # ---- D.5 order, role AND call list, root switch, re-check per line
    def test_all_pass(self):
        self.assertEqual(self.O.check(OK_STATE), ('', True))

    def test_role_and_call_list_both_needed(self):
        self.assertEqual(self.O.check(dict(OK_STATE, role='operator'))[0], 'refused')
        self.assertEqual(self.O.check(dict(OK_STATE, calls=['MD2ADM']))[0], 'call not released for the shell',
                         'list entries carry the SSID')
        self.assertEqual(self.O.check(dict(OK_STATE, calls=['*']))[0], 'call not released for the shell')
        self.assertEqual(self.O.check(dict(OK_STATE, calls=['all']))[0], 'call not released for the shell')
        self.assertEqual(self.O.check(dict(OK_STATE, role='operator', calls=['MD2ADM-1']))[0], 'refused')

    def test_root_switch(self):
        self.assertEqual(self.O.check(dict(OK_STATE, euid=0))[0], 'PoPT runs as root, see settings')
        self.assertEqual(self.O.check(dict(OK_STATE, euid=0, root_ok=True))[0], '')
        self.assertEqual(self.O.check(dict(OK_STATE, euid=0, root_ok=1))[0], 'PoPT runs as root, see settings')

    def test_reasons_1_3_hidden_without_login(self):
        for st in (dict(OK_STATE, admin_shell=False), dict(OK_STATE, platform='win32'), dict(OK_STATE, euid=0)):
            self.assertEqual(self.O.check(dict(st, login=False))[0], 'refused')
            self.assertEqual(self.O.check(dict(st, signed=False))[0], 'refused')

    def test_checks_5_to_7_say_refused_only(self):
        for st in (dict(OK_STATE, role='viewer'), dict(OK_STATE, key=False), dict(OK_STATE, tag_ok=False),
                   dict(OK_STATE, braked=True)):
            self.assertEqual(self.O.check(st)[0], 'refused')

    def test_broken_state_fail_closed(self):
        self.assertEqual(self.O.check({'admin_shell': True})[0], 'refused')

    def test_recheck_per_line(self):
        """ before every line/poll: switch, platform/root, login, role, key, call list (not 'another shell') """
        for change in (dict(admin_shell=False), dict(euid=0), dict(login=False), dict(role='operator'),
                       dict(key=False), dict(calls=[])):
            with self.subTest(change=change):
                st = dict(OK_STATE, **change)
                reason = self.O.check(st, op='open')[0]
                self.assertNotEqual(reason, '')
        self.assertEqual(self.O.check(dict(OK_STATE, other_shell=True), op='line')[0], '')

    # ---- D.9 audit fail-closed, D.6 line rules
    def test_audit_fail_closed(self):
        self.assertEqual(self.O.run_line('ls', lambda l: True), ('', True))
        self.assertEqual(self.O.run_line('ls', lambda l: False), ('audit unavailable', False))
        self.assertEqual(self.O.run_line('ls', lambda l: 1 / 0), ('audit unavailable', False))

    def test_line_rules(self):
        self.assertEqual(self.O.run_line('x' * 257, lambda l: True)[0], 'line too long')
        self.assertEqual(self.O.run_line('ls\x1b[2J', lambda l: True)[0], 'control characters')
        self.assertEqual(self.O.run_line('ls\tx', lambda l: True)[0], '')

    # ---- D.3 never readable
    def test_denied_names(self):
        for name in ('prp_shell_keys.json', 'PRP_SHELL_KEYS.JSON', '../prp_shell_keys.json',
                     'data/../prp_shell_keys.json', 'prp_shell/2026-12-27.log', 'Prp_Shell/x.log',
                     'sub\\..\\prp_shell_keys.json', './prp_shell_keys.json.bak'):
            with self.subTest(name=name):
                self.assertTrue(self.O.denied(name))
        self.assertFalse(self.O.denied('prp_users.json'))


@unittest.skipUnless(BUILT, 'prp/prp_shell not built yet (spec appendix D, R71)')
class ImplNames(unittest.TestCase):
    """ D.2/D.3 names the code must carry - checked once prp/prp_shell exists """

    def test_denied_names_cover_prp_shell(self):
        from prp.prp_admin.prp_admin_modules import prpAdminMod_files as f
        denied = getattr(f, 'DENIED_NAMES')
        for name in ('prp_shell_keys.json', 'PRP_SHELL_KEYS.JSON', 'prp_shell'):
            self.assertTrue(any(fnmatch.fnmatch(name.lower(), str(d).lower()) for d in denied), name)

    def test_protected_prefix_and_remote_system(self):
        from prp.prp_admin.prp_admin_modules import prpAdminMod_config as c   # noqa: F401  (module name per spec D.2)
        self.assertTrue(any('admin_shell' in str(p) for p in getattr(c, '_PROTECTED_PRP_PREFIX', ())))
        from core.ui_port import net_admin
        for name in ('prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove',
                     'prp.shell_brake_lift'):           # spec D.2/D.11 (R80): at the core or with remote_system
            self.assertNotIn(name, net_admin.CORE_ONLY, name)
            self.assertIn(name, net_admin.REMOTE_SYSTEM, name)


if __name__ == '__main__':
    unittest.main()
