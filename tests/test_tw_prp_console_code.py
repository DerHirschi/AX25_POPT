"""
Testwache PRIO 104 (KOORDINATION): blind tests of the PRP console against doc/protokolle/prp.md appendix D (D.2
settings, D.3/D.4 key and tags, D.5 checks, D.8 brake, D.9 audit), run against feature/prp-r71-konsole 236184fd6.
Session key from shell key AND password (and a new nonce per login), tags on requests and answers, replay, 3 wrong
tags, the brake (3 in 10 min -> 30 min, doubling to 24 h, global 10/h -> 15 min, lift), audit fail-closed (no
healthy archive -> not written), off by default and local only, root only with its switch, the call list exact
with SSID (no wildcard), password warning under 10 characters (warn, never ban). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import copy
import hashlib
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import prp.prp_shell as ps
from prp.prp_shell import audit as au
from prp.prp_shell import brake as br
from prp.prp_shell import sig

KEY = bytes(range(16))
H = hashlib.sha256(b'korrekt-pferd-42').digest()
NONCE = bytes(range(100, 116))
C, S = 'MD2ADM-1', 'MD3NOD'


class Settings(unittest.TestCase):
    def test_factory_off(self):
        from cfg.default_config import getNew_PRP_cfg
        cfg = getNew_PRP_cfg()
        self.assertIs(cfg.get('admin_shell'), False)
        self.assertEqual(cfg.get('admin_shell_calls'), [])
        self.assertIs(cfg.get('admin_shell_root_ok'), False)
        self.assertFalse(ps.shell_enabled(cfg))

    def test_switches_only_exactly_true(self):
        for v in (True, 'true', 'True', 1, 'on', None, [], {'x': 1}):
            with self.subTest(v=v):
                self.assertIs(ps.shell_enabled({'admin_shell': v}), v is True)
                self.assertIs(ps.root_allowed({'admin_shell_root_ok': v}), v is True)
        for bad in (None, 'x', [], 3):
            self.assertFalse(ps.shell_enabled(bad))
            self.assertFalse(ps.root_allowed(bad))

    def test_limits_clamped_to_the_range(self):
        """ D.2 (decision KOORDINATION 27.12.): a value out of range is cut to the nearest limit; a wrong type
            counts as the default """
        for key, (default, low, high) in ps.LIMITS.items():
            for value, want in ((low - 1, low), (high + 1, high), (-10 ** 6, low), (10 ** 6, high), (low, low),
                                (high, high), ('x', default), (None, default), ([], default)):
                with self.subTest(key=key, value=value):
                    self.assertEqual(ps.limits({key: value})[key], want)
            self.assertEqual(ps.limits({})[key], default)
            self.assertTrue(low <= default <= high)


class Calls(unittest.TestCase):
    def test_exact_with_ssid_no_wildcards(self):
        cfg = {'admin_shell_calls': ['md2adm-1', ' MD4OPR ', '*', 'all', 'ALL', '', None]}
        self.assertEqual(ps.norm_calls(cfg['admin_shell_calls']), ['MD2ADM-1', 'MD4OPR'])
        self.assertTrue(ps.call_allowed(cfg, 'MD2ADM-1'))
        self.assertTrue(ps.call_allowed(cfg, 'md2adm-1'))
        self.assertFalse(ps.call_allowed(cfg, 'MD2ADM'), 'without SSID another call')
        self.assertFalse(ps.call_allowed(cfg, 'MD2ADM-2'))
        self.assertFalse(ps.call_allowed(cfg, 'MD4OPR-1'))
        self.assertFalse(ps.call_allowed({'admin_shell_calls': ['*']}, 'MD5XYZ'))
        self.assertFalse(ps.call_allowed({'admin_shell_calls': ['all']}, 'ALL'))

    def test_broken_list_refuses(self):
        for cfg in ({'admin_shell_calls': 'MD2ADM-1'}, {}, None, {'admin_shell_calls': {'MD2ADM-1': 1}}):
            with self.subTest(cfg=cfg):
                self.assertFalse(ps.call_allowed(cfg, 'MD2ADM-1'))


class Password(unittest.TestCase):
    def test_min_10_warns_never_bans(self):
        self.assertEqual(ps.PASSWORD_MIN, 10)
        for flag, want in ((True, 'ok'), (False, 'short'), (None, 'unknown'), (0, 'unknown'), ('no', 'unknown')):
            with self.subTest(flag=flag):
                self.assertEqual(ps.password_state(SimpleNamespace(prp_pw_len_ok=lambda c, f=flag: f), 'MD2ADM'),
                                 want)
        self.assertEqual(ps.password_state(SimpleNamespace(prp_pw_len_ok=lambda c: 1 / 0), 'MD2ADM'), 'unknown')
        self.assertEqual(ps.password_state(object(), 'MD2ADM'), 'unknown')


class SessionKey(unittest.TestCase):
    def ks(self, **kw):
        a = dict(shell_key=KEY, pw_hash=H, nonce=NONCE, client=C, server=S)
        a.update(kw)
        return sig.derive_session_key(**a)

    def test_needs_key_and_password_and_nonce(self):
        base = self.ks()
        self.assertNotEqual(base, self.ks(shell_key=bytes(16)))
        self.assertNotEqual(base, self.ks(pw_hash=hashlib.sha256(b'other-password').digest()))
        self.assertNotEqual(base, self.ks(nonce=os.urandom(16)), 'new per login')
        self.assertNotEqual(base, self.ks(client='MD2ADM-2'))
        self.assertEqual(base, self.ks(client='md2adm-1', server=' md3nod '))
        for kw in (dict(shell_key=b''), dict(shell_key=KEY[:15]), dict(pw_hash=b''), dict(pw_hash=b'x' * 31),
                   dict(nonce=b''), dict(nonce=NONCE[:15]), dict(nonce=NONCE + b'x'), dict(client=''),
                   dict(client=S), dict(client='md3nod'), dict(shell_key=None), dict(pw_hash=None)):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    self.ks(**kw)

    def test_label_formula(self):
        import hmac
        want = hmac.new(KEY, b'PRP-SHELL|v1|' + H + NONCE + b'MD2ADM-1|MD3NOD', hashlib.sha256).digest()
        self.assertEqual(self.ks(), want)


class Tags(unittest.TestCase):
    def pair(self):
        ks = sig.derive_session_key(KEY, H, NONCE, C, S)
        return sig.ShellSigner(ks, 'client'), sig.ShellSigner(ks, 'server')

    def test_requests_and_answers(self):
        cl, sv = self.pair()
        n, tag = cl.sign(2, b'ls')
        self.assertEqual(len(tag), 6)
        self.assertTrue(sv.verify(2, n, b'ls', tag))
        an, atag = sv.sign(2, b'out', req_counter=n)
        self.assertFalse(cl.verify(2, an, b'out', atag), 'the answer binds its request counter')
        cl2, sv2 = self.pair()
        n, tag = cl2.sign(2, b'ls')
        sv2.verify(2, n, b'ls', tag)
        an, atag = sv2.sign(2, b'out', req_counter=n)
        self.assertTrue(cl2.verify(2, an, b'out', atag, req_counter=n))

    def test_direction_op_data_bound(self):
        cl, sv = self.pair()
        n, tag = cl.sign(2, b'ls')
        self.assertFalse(cl.verify(2, n, b'ls', tag), 'own direction back')
        self.assertFalse(sv.verify(3, n, b'ls', tag), 'other op')
        self.assertFalse(sv.verify(2, n, b'rm', tag), 'other data')

    def test_replay_and_old_counter(self):
        cl, sv = self.pair()
        n1, t1 = cl.sign(2, b'a')
        n2, t2 = cl.sign(2, b'b')
        self.assertTrue(sv.verify(2, n2, b'b', t2))
        self.assertFalse(sv.verify(2, n2, b'b', t2), 'replay')
        self.assertFalse(sv.verify(2, n1, b'a', t1), 'older counter')

    def test_three_wrong_end_the_signer(self):
        cl, sv = self.pair()
        for _ in range(3):
            n, _t = cl.sign(2, b'x')
            self.assertFalse(sv.verify(2, n, b'x', b'\0' * 6))
        n, t = cl.sign(2, b'x')
        self.assertFalse(sv.verify(2, n, b'x', t), 'closed after 3 wrong tags')
        self.assertTrue(sv.closed)

    def test_new_login_old_frames_useless(self):
        cl, _sv = self.pair()
        n, t = cl.sign(2, b'ls')
        other = sig.ShellSigner(sig.derive_session_key(KEY, H, os.urandom(16), C, S), 'server')
        self.assertFalse(other.verify(2, n, b'ls', t))

    def test_bad_types_fail_closed(self):
        cl, sv = self.pair()
        n, t = cl.sign(2, b'x')
        for args in ((2, str(n), b'x', t), (2, None, b'x', t), (2, n, b'x', None), (2, n, None, t)):
            with self.subTest(args=args[1:2]):
                self.assertFalse(sig.ShellSigner(sv._ks, 'server').verify(*args))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Brake(unittest.TestCase):
    def setUp(self):
        self.c = Clock()
        self.b = br.ShellBrake(clock=self.c)

    def test_three_in_10_min_block_30(self):
        self.assertFalse(self.b.refused('MD2ADM-1'))
        self.c.t += 100
        self.assertFalse(self.b.refused('MD2ADM-2'))
        self.c.t += 100
        self.assertTrue(self.b.refused('md2adm'), 'one base call')
        self.assertAlmostEqual(self.b.blocked('MD2ADM-7'), 1800, delta=1)
        self.assertEqual(self.b.blocked('MD5XYZ'), 0.0)
        self.c.t += 1801
        self.assertEqual(self.b.blocked('MD2ADM'), 0.0)

    def test_outside_window_no_block(self):
        for _ in range(3):
            self.assertFalse(self.b.refused('MD2ADM'))
            self.c.t += 301
        self.assertEqual(self.b.blocked('MD2ADM'), 0.0)

    def test_doubling_up_to_24h(self):
        for _ in range(3):
            self.b.refused('MD2ADM')
        lengths = []
        for _ in range(8):
            self.c.t += 1
            self.b.refused('MD2ADM')
            lengths.append(round(self.b.blocked('MD2ADM')))
        self.assertEqual(lengths[0], 3600)
        self.assertEqual(lengths[1], 7200)
        self.assertEqual(max(lengths), 86400)
        self.assertLessEqual(max(lengths), 86400)

    def test_global_pause(self):
        for i in range(10):
            self.b.refused(f'MD{i % 9 + 1}X{i:02d}')
            self.b.lift(f'MD{i % 9 + 1}X{i:02d}')
        self.assertEqual(self.b.blocked('MD7NEW'), 0.0)
        self.b.refused('MD8NEW')
        self.assertAlmostEqual(self.b.blocked('MD7NEW'), 900, delta=1)

    def test_lift(self):
        for _ in range(3):
            self.b.refused('MD2ADM')
        self.b.lift('MD2ADM-3')
        self.assertEqual(self.b.blocked('MD2ADM'), 0.0)
        for _ in range(3):
            self.b.refused('MD2ADM')
        self.b.lift()
        self.assertEqual(self.b.state(), {})

    def test_lift_only_local(self):
        from core.ui_port.commands import COMMANDS
        import core.ui_port  # noqa: F401
        from core.ui_port import areas
        areas.load()
        for name in ('prp.shell_brake_lift', 'prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set',
                     'prp.shell_key_remove', 'prp.shell_check'):
            with self.subTest(name=name):
                self.assertTrue(COMMANDS[name].local_only, name)


class Sec:
    def __init__(self, active=True, healthy=True, errors=0, raise_=False, write_fails=False):
        self.active = active
        self._engine = SimpleNamespace(errors=errors)
        self.written = []
        if healthy is not None:
            self.audit_healthy = (lambda: healthy) if not callable(healthy) else healthy
        self._raise, self._fail = raise_, write_fails

    def audit(self, *a, **k):
        if self._raise:
            raise OSError('disk')
        if self._fail:
            self._engine.errors += 1
            return
        self.written.append((a, k))


class Audit(unittest.TestCase):
    def test_written_only_when_healthy(self):
        ok = Sec()
        self.assertTrue(au.audit('shell_line', 'MD2ADM-1', sec_getter=lambda: ok, line='ls'))
        self.assertEqual(len(ok.written), 1)
        for sec in (Sec(active=False), Sec(healthy=False), Sec(healthy='yes'), Sec(healthy=None),
                    Sec(healthy=lambda: 1 / 0), Sec(raise_=True), Sec(write_fails=True),
                    SimpleNamespace(active=True, audit_healthy=lambda: True, audit=lambda *a, **k: None)):
            with self.subTest(sec=vars(sec) if hasattr(sec, '__dict__') else sec):
                self.assertFalse(au.audit('shell_line', 'MD2ADM-1', sec_getter=lambda s=sec: s, line='ls'))
        self.assertFalse(au.audit('shell_line', 'MD2ADM-1', sec_getter=lambda: 1 / 0))

    def test_actor_and_masks(self):
        self.assertEqual(au.actor('md2adm-1'), 'prp:MD2ADM-1 (admin)')
        for line, secret in (('mysql -pSECRET -e x', 'SECRET'), ('curl -u user:pw http://a.example', 'user:pw'),
                             ('sshpass -p geheim ssh x', 'geheim'), ('wget http://u:pw9@a.example/', 'pw9'),
                             ('tool --password=abc123', 'abc123')):
            with self.subTest(line=line):
                self.assertNotIn(secret, au.mask_line(line))
        self.assertEqual(au.mask_line('ls -la /tmp'), 'ls -la /tmp')


class LocalOnly(unittest.TestCase):
    def test_import_never_switches_on(self):
        from cfg import cfg_transfer as ct
        never = ct.IMPORT_NEVER_SWITCHED_ON.get('prp_cfg', ())
        for key in ('admin_shell', 'admin_shell_root_ok', 'admin_shell_transcript'):
            self.assertIn((key,), never, key)

    def test_net_admin_refused_without_remote_system(self):
        import core.ui_port  # noqa: F401
        from core.ui_port import areas, net_admin as na
        from core.ui_port.commands import COMMANDS
        from cfg.default_config import getNew_PRP_cfg
        areas.load()
        old = getNew_PRP_cfg()
        for change in ({'admin_shell': True}, {'admin_shell_root_ok': True}, {'admin_shell_calls': ['MD2ADM-1']},
                       {'admin_shell_transcript': True}):
            with self.subTest(change=change):
                new = copy.deepcopy(old)
                new.update(change)
                with mock.patch.object(na, '_stored', return_value=old), \
                        mock.patch.object(na, 'remote_system_on', return_value=False):
                    why = na.refusal(COMMANDS['cfg.set'], 'net', 'admin', {'area': 'prp_cfg', 'value': new},
                                     SimpleNamespace(account='MD5ADM'))
                self.assertTrue(why, 'a network admin must not switch the console')


if __name__ == '__main__':
    unittest.main()
