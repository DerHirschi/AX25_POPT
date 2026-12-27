"""
PRIO 104 K3: server shell session (prp/prp_shell/session.py, server.py, admin sub-op SHELL 18).
Check order 1-4, tag, 5/7/9 (SECURITY>PRP-29), signed answers, one shell in total, ends (close, idle, login gone,
switched off, wrong tags -> login ends), line checks, process group killed, no other path to the shell.
"""
import contextlib
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP, NO_LOGIN_OPS
from prp.prp_admin.prpAdmin_sig import AdminSigner
from prp.prp_shell import server as srv
from prp.prp_shell import session as sess
from prp.prp_shell import sig
from prp.prp_shell.brake import ShellBrake
from prp.prp_shell.keys import ShellKeyStore
from tests import prp_shell_fake_sec

ADMIN, OWN = 'MD1ABC-2', 'MD2XYZ'
KEY = bytes(range(16))
PW = 'ein-langes-passwort'
PW_HASH = __import__('hashlib').sha256(PW.encode()).digest()
NONCE = b'\x07' * 16
LINUX = sys.platform.startswith('linux') and os.path.exists('/bin/sh')


class _Auth:
    def __init__(self):
        self.admin_sig = AdminSigner()
        self.admin_sig.set_rx_key(b'k' * 32, login=(PW_HASH, NONCE))
        self.revoked = 0

    def _link_calls(self):
        return OWN, ADMIN, ()

    def revoke_admin_login(self):
        self.revoked += 1
        self.admin_sig.set_rx_key(None)


class _Admin:
    def __init__(self, pw=PW):
        rights = SimpleNamespace(get_auth_password=lambda c: pw, prp_pw_len_ok=lambda c: True)
        self.prp_root = SimpleNamespace(prp_auth=_Auth(), prp_rights=rights,
                                        connection=SimpleNamespace(own_port=SimpleNamespace(port_typ='AXIP')))
        self.remote_logged_in = True
        self.has_admin_access = True
        self.remote_key = ADMIN


def isolate(test):
    """ K5: a recording security stand-in and a brake of the test's own """
    sec = prp_shell_fake_sec.use(test)
    p = mock.patch.object(srv, 'get_brake', return_value=ShellBrake())
    p.start()
    test.addCleanup(p.stop)
    return sec


class _Base(unittest.TestCase):
    def setUp(self):
        self.sec = isolate(self)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ShellKeyStore(os.path.join(self.dir, 'k.json'))
        self.store.set_key(OWN, ADMIN, KEY)
        self.cfg = {'admin_shell': True, 'admin_shell_calls': [ADMIN]}
        for name, value in (('platform_ok', True), ('is_root', False)):
            p = mock.patch.object(srv.host, name, return_value=value)
            setattr(self, 'root' if name == 'is_root' else 'plat', p.start())
            self.addCleanup(p.stop)
        self.admin = _Admin()
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store)
        self.addCleanup(self.server.close)
        ks = sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN)
        self.client = sig.ShellSigner(ks, 'client')
        self.answers = []
        self.got = threading.Event()

    def reply(self, body):
        self.answers.append(body)
        self.got.set()

    def req(self, op, signer=None, signed=True, wait=True, **data):
        signer = signer or self.client
        body = dict(data, op=op)
        counter, tag = signer.sign(srv.OPS[op], srv.canonical(body, ('op', 'c', 't')))
        body.update(c=counter, t=tag.hex())
        return self.send(body, signed, wait), counter

    def send(self, body, signed=True, wait=True):
        self.got.clear()
        n = len(self.answers)
        self.server.handle(dict(body), signed, self.reply)
        if wait:
            self.assertTrue(self.got.wait(10))
        return self.answers[n] if len(self.answers) > n else None

    def check_signed(self, answer, op, req_counter):
        """ the client side check of an answer (K6 does the same) """
        tag = bytes.fromhex(answer['t'])
        data = srv.canonical(answer, ('c', 'rc', 't'))
        self.assertEqual(answer['rc'], req_counter)
        self.assertTrue(self.client.verify(srv.OPS[op], answer['c'], data, tag, req_counter=req_counter))


class CheckOrderTest(_Base):
    def test_off_linux_root_login_unsigned(self):
        self.cfg['admin_shell'] = 'yes'                         # exactly True only
        self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'shell off'})
        self.cfg['admin_shell'] = True
        with mock.patch.object(srv.host, 'platform_ok', return_value=False):
            self.assertEqual(self.req('open')[0]['reason'], 'no console on this platform')
        with mock.patch.object(srv.host, 'is_root', return_value=True):
            self.assertEqual(self.req('open')[0]['reason'], 'PoPT runs as root, see settings')
        self.admin.remote_logged_in = False
        self.assertEqual(self.req('open')[0]['reason'], 'refused')
        self.admin.remote_logged_in = True
        self.assertEqual(self.req('open', signed=False)[0]['reason'], 'refused')
        self.assertIsNone(self.server.session)

    def test_reason_only_after_check_4(self):
        """ SECURITY>PRP-31 SOLL-1: who is not logged in learns nothing (root, Linux, off) """
        self.admin.remote_logged_in = False
        with mock.patch.object(srv.host, 'is_root', return_value=True):
            self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'refused'})
            self.admin.remote_logged_in, self.admin.has_admin_access = True, False
            self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'refused'})
            self.admin.has_admin_access = True
            self.assertEqual(self.req('open', signed=False)[0], {'status': 'error', 'reason': 'refused'})
        self.cfg['admin_shell'] = False
        self.admin.remote_logged_in = False
        self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'refused'})

    def test_no_key_or_wrong_tag_only_refused(self):
        self.store.remove_key(OWN, ADMIN)
        answer = self.req('open')[0]
        self.assertEqual(answer, {'status': 'error', 'reason': 'refused'})       # unsigned, no reason
        self.store.set_key(OWN, ADMIN, KEY)
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store)
        self.assertEqual(self.send({'op': 'open', 'c': 1, 't': '00' * 6}), {'status': 'error', 'reason': 'refused'})
        self.assertEqual(self.send({'op': 'open', 'c': 'x', 't': 'zz'}), {'status': 'error', 'reason': 'refused'})

    def test_three_wrong_tags_end_shell_and_login(self):
        for i in range(sig.SIG_MAX_FAILS):
            self.send({'op': 'line', 'c': i + 1, 't': '00' * 6, 'd': 'ls'})
        self.assertEqual(self.admin.prp_root.prp_auth.revoked, 1)
        self.assertIsNone(self.admin.prp_root.prp_auth.admin_sig.shell_login('server'))

    def test_reasons_after_valid_tag_are_signed(self):
        self.cfg['admin_shell_calls'] = ['MD1ABC']                                # without SSID: not this call
        answer, ctr = self.req('open')
        self.assertEqual(answer['reason'], 'call not released for the shell')
        self.check_signed(answer, 'open', ctr)

    def test_password_short_or_unknown_only_warns(self):
        """ K-4 (spec D.5): the shell opens, the answer carries warn, the log a WARNING """
        for flag, warn in ((False, 'pw_short'), (None, 'pw_unknown'), (True, None)):
            self.admin.prp_root.prp_rights.prp_pw_len_ok = lambda c, f=flag: f
            with self.assertLogs('PoPT', 'WARNING') if warn else contextlib.nullcontext() as cm:
                answer, ctr = self.req('open')
            self.assertEqual(answer['status'], 'ok')
            self.assertEqual(answer.get('warn'), warn)
            self.check_signed(answer, 'open', ctr)
            if warn:
                self.assertTrue(any('PRP password of' in line for line in cm.output))
            self.req('close')

    def test_root_with_switch(self):
        """ K-3: root only with admin_shell_root_ok, exactly True """
        with mock.patch.object(srv.host, 'is_root', return_value=True):
            self.cfg['admin_shell_root_ok'] = 'yes'
            self.assertEqual(self.req('open')[0]['reason'], 'PoPT runs as root, see settings')
            self.cfg['admin_shell_root_ok'] = True
            self.assertEqual(self.req('open')[0]['status'], 'ok')

    def test_replay_of_open_refused(self):
        self.cfg['admin_shell_calls'] = []
        body = {'op': 'open'}
        counter, tag = self.client.sign(srv.OPS['open'], srv.canonical(body, ('op', 'c', 't')))
        body.update(c=counter, t=tag.hex())
        self.assertEqual(self.send(body)['reason'], 'call not released for the shell')
        self.cfg['admin_shell_calls'] = [ADMIN]
        self.assertEqual(self.send(body), {'status': 'error', 'reason': 'refused'})   # same counter again

    def test_handle_error_refused(self):
        with mock.patch.object(srv, 'shell_enabled', side_effect=RuntimeError('x')), \
                mock.patch.object(srv, 'log_throttled') as log:
            self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'refused'})
        self.assertTrue(log.called)


@unittest.skipUnless(LINUX, 'needs /bin/sh')
class ShellTest(_Base):
    def _open(self):
        answer, ctr = self.req('open')
        self.assertEqual(answer['status'], 'ok', answer)
        self.check_signed(answer, 'open', ctr)

    def test_line_output_close(self):
        self._open()
        answer, ctr = self.req('line', d='echo hallo; umask; ulimit -c')
        self.check_signed(answer, 'line', ctr)
        out = answer['d']
        while answer.get('more') or out.count('\n') < 3:
            answer = self.req('poll')[0]
            out += answer['d']
        self.assertEqual(out.split(), ['hallo', '0077', '0'])
        answer, ctr = self.req('close')
        self.assertEqual(answer['end'], 'close')
        self.check_signed(answer, 'close', ctr)
        self.assertIsNone(srv.active_server())
        answer, ctr = self.req('line', d='ls')                     # A1: the ended shell says why, signed
        self.assertEqual((answer['status'], answer['end']), ('ok', 'close'))
        self.check_signed(answer, 'line', ctr)

    def test_forged_frame_does_not_end_the_shell(self):
        """ SECURITY>PRP-31 SOLL-2: one unsigned or wrongly signed frame leaves the admin's shell running. The
        login itself gone is local state: that ends the shell (SECURITY>PRP-64 SOLL 1, end 'logout') """
        self._open()
        self.assertEqual(self.req('line', signed=False, d='ls')[0]['reason'], 'refused')
        forged = sig.ShellSigner(sig.derive_session_key(bytes(16), PW_HASH, NONCE, ADMIN, OWN), 'client')
        self.assertEqual(self.req('poll', signer=forged)[0]['reason'], 'refused')
        self.assertIsNotNone(self.server.session)
        self.admin.remote_logged_in = False
        self.assertEqual(self.req('poll')[0]['reason'], 'refused')
        self.assertIsNone(self.server.session)
        self.admin.remote_logged_in = True
        self._open()
        self.cfg['admin_shell'] = False                             # the local switch does end it
        self.req('poll')
        self.assertIsNone(self.server.session)

    def test_environment_small(self):
        self._open()
        with mock.patch.dict(os.environ, {'POPT_GEHEIM': 'x'}):
            out = ''
            answer = self.req('line', d='env')[0]
            out += answer['d']
            while answer.get('more'):
                answer = self.req('poll')[0]
                out += answer['d']
        names = {line.split('=', 1)[0] for line in out.splitlines() if '=' in line}
        self.assertNotIn('POPT_GEHEIM', names)
        self.assertLessEqual(names - {'PWD', 'SHLVL', '_', 'OLDPWD'}, {'PATH', 'HOME', 'TERM', 'USER', 'LANG'})

    def test_refused_lines(self):
        self._open()
        for line in ('su', 'ls; su root', 'passwd', 'sudo ls', 'echo $(su -c id)', 'x' * 300, 'ls\x1b[A'):
            self.assertEqual(self.req('line', d=line)[0]['status'], 'error', line)
        self.assertEqual(self.req('line', d='sudo -n true; echo ok')[0]['status'], 'ok')

    def test_one_shell_in_total(self):
        self._open()
        other = srv.ShellServer(_Admin(), cfg_getter=lambda: self.cfg, store=self.store)
        self.server, first = other, self.server
        self.client = sig.ShellSigner(sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN), 'client')
        self.assertEqual(self.req('open')[0]['reason'], 'another shell is open')
        first.close()
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        other.close()

    def test_interrupt_keeps_shell(self):
        self._open()
        self.req('line', d='sleep 30', wait=True)
        deadline = time.time() + 5
        n = 0
        while not n and time.time() < deadline:
            n = self.req('intr')[0]['n']
        self.assertGreaterEqual(n, 1)
        answer = self.req('line', d='echo weiter')[0]
        out = answer['d']
        while 'weiter' not in out:
            out += self.req('poll')[0]['d']

    def test_close_kills_the_group(self):
        self._open()
        out = self.req('line', d='sleep 300 & echo $!')[0]['d']
        for _ in range(5):
            if out.strip():
                break
            out += self.req('poll')[0]['d']
        pid = int(out.split()[0])
        self.server.close()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            self.fail('background process still alive')

    def test_ends_idle_off_login(self):
        clock = [1000.0]
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store,
                                      clock=lambda: clock[0])
        self._open()
        clock[0] += 60 * 60 - 1
        self.server.task()
        self.assertIsNotNone(self.server.session)
        clock[0] += 2
        self.server.task()
        self.assertIsNone(self.server.session)                      # idle 60 min
        self.assertIsNone(srv.active_server())
        self._open()
        self.cfg['admin_shell'] = False
        self.server.task()
        self.assertIsNone(self.server.session)                      # switched off locally
        self.cfg['admin_shell'] = True
        self._open()
        self.admin.prp_root.prp_auth.admin_sig.set_rx_key(b'n' * 32, login=(PW_HASH, b'\x08' * 16))
        self.server.task()
        self.assertIsNone(self.server.session)                      # login replaced

    def test_end_between_requests_reaches_the_client(self):
        """ A1 (R72 bug hunt): the shell ends by task() (idle) between two requests: the next poll, line and intr
        get the reason as 'end' (signed), close gets end 'close'; before: 'no shell' and the client polled on """
        clock = [1000.0]
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store,
                                      clock=lambda: clock[0])
        self._open()
        clock[0] += 60 * 60 + 1
        self.server.task()
        self.assertIsNone(self.server.session)
        for op, data in (('poll', {}), ('line', {'d': 'ls'}), ('intr', {})):
            answer, ctr = self.req(op, **data)
            self.assertEqual((answer['status'], answer.get('end')), ('ok', 'idle'), op)
            self.check_signed(answer, op, ctr)
        self.assertEqual(self.req('close')[0]['end'], 'close')
        # a new login has no ended shell: 'no shell' as before
        self.admin.prp_root.prp_auth.admin_sig.set_rx_key(b'n' * 32, login=(PW_HASH, b'\x08' * 16))
        ks = sig.derive_session_key(KEY, PW_HASH, b'\x08' * 16, ADMIN, OWN)
        self.client = sig.ShellSigner(ks, 'client')
        self.assertEqual(self.req('poll')[0].get('reason'), 'no shell')

    def test_open_again_by_the_owner_replaces(self):
        """ A5: the open answer got lost; the same signed-in owner opens again: the old shell ends, a fresh one
        runs (before: 'shell already open' and the client could not close what it did not know) """
        self._open()
        first = self.server.session
        self._open()
        self.assertIsNot(self.server.session, first)
        self.assertTrue(first.ended)
        self.assertIs(srv.active_server(), self.server)
        self.assertIn('close', [d.get('end') for a, _c, _i, d in self.sec.audits if a == 'shell_end'])

    def test_start_error_frees_the_slot(self):
        """ A9: an error other than OSError at the start leaves no slot taken """
        with mock.patch.object(sess.ShellSession, 'start', side_effect=RuntimeError('no thread')):
            with self.assertLogs(level='WARNING'):
                self.assertEqual(self.req('open')[0]['reason'], 'shell not started')
        self.assertIsNone(srv.active_server())
        self._open()

    def test_answers_signed_in_send_order(self):
        """ A8: two threads answer (output thread, receive thread): signing and handing over are one step, so
        the counters leave in rising order """
        self._open()
        order, entered = [], []
        gate = threading.Event()

        def slow_reply(body):
            entered.append(body['c'])
            if len(entered) == 1:
                gate.wait(0.5)                                      # only the first answer is slow to hand over
            order.append(body['c'])
        signer = self.server._signer
        answers = [self.server._signed_reply(signer, srv.OPS['poll'], 1, slow_reply) for _ in range(2)]
        t = threading.Thread(target=answers[0], args=({'status': 'ok'},))
        t.start()
        time.sleep(0.05)
        answers[1]({'status': 'ok'})
        gate.set()
        t.join(5)
        self.assertEqual(order, sorted(order))

    def test_conditions_checked_again_before_each_line(self):
        """ SECURITY>PRP-64 SOLL 1 (spec D.5, test S27): a condition gone ends the shell before the next line """
        def call_out():
            self.cfg['admin_shell_calls'] = ['MD9ZZZ']

        def role_down():
            self.admin.has_admin_access = False

        def key_changed():
            self.store.set_key(OWN, ADMIN, bytes(16))

        def key_removed():
            self.store.remove_key(OWN, ADMIN)

        def pw_changed():
            self.admin.remote_logged_in = False     # login_valid: the stored password hash changed

        def root_now():
            self.root.return_value = True

        for change, end in ((call_out, 'revoked'), (role_down, 'revoked'), (key_changed, 'revoked'),
                            (key_removed, 'revoked'), (root_now, 'revoked'), (pw_changed, 'logout')):
            with self.subTest(change.__name__):
                self.cfg['admin_shell_calls'] = [ADMIN]
                self.admin.has_admin_access, self.admin.remote_logged_in = True, True
                self.store.set_key(OWN, ADMIN, KEY)
                self.root.return_value = False
                self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store)
                self.addCleanup(self.server.close)
                self.client = sig.ShellSigner(sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN), 'client')
                self._open()
                change()
                if change is pw_changed:            # without a login there is no tag check: the task ends it
                    self.server.task()
                    self.assertIsNone(self.server.session)
                    continue
                answer = self.req('poll')[0]
                if change is role_down:             # check 5 refuses first (only 'refused'), the shell ends anyway
                    self.assertEqual(answer, {'status': 'error', 'reason': 'refused'})
                elif change is root_now:            # check 3 refuses first, with its reason (after check 4)
                    self.assertEqual(answer, {'status': 'error', 'reason': 'PoPT runs as root, see settings'})
                else:
                    self.assertEqual(answer.get('end'), end, answer)
                self.assertIsNone(self.server.session)
                self.assertIsNone(srv.active_server())

    def test_task_checks_again_every_5_s(self):
        clock = [1000.0]
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store,
                                      clock=lambda: clock[0])
        self._open()
        self.server.task()                          # first check now
        self.cfg['admin_shell_calls'] = []
        clock[0] += srv.RECHECK_S - 1
        self.server.task()
        self.assertIsNotNone(self.server.session)
        clock[0] += 2
        self.server.task()
        self.assertIsNone(self.server.session)

    def test_recheck_error_ends(self):
        self._open()
        with mock.patch.object(self.server, '_shell_key_fp', side_effect=RuntimeError('x')), \
                mock.patch.object(srv, 'log_throttled') as log:
            self.assertEqual(self.req('poll')[0].get('end'), 'revoked')
        self.assertTrue(log.called)
        self.assertIsNone(self.server.session)

    def test_output_capped_per_line(self):
        self.cfg['admin_shell_out_kb'] = 1
        self._open()
        answer = self.req('line', d='head -c 5000 /dev/zero | tr "\\0" a; echo')[0]
        got, drops = len(answer['d']), [answer.get('drop', 0)]
        while answer.get('more') or got < 1024:
            answer = self.req('poll')[0]
            got += len(answer['d'])
            drops.append(answer.get('drop', 0))
        time.sleep(0.3)
        answer = self.req('poll')[0]
        drops.append(answer.get('drop', 0))
        self.assertEqual(got + len(answer['d']), 1024)
        self.assertGreater(sum(drops), 3900)                        # A2: each dropped byte reported once
        self.assertEqual(self.req('poll')[0].get('drop', 0), 0)     # and not again in the next answer


class SessionTest(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_check_line(self):
        self.assertEqual(sess.check_line('ls -l\t/tmp'), '')
        self.assertEqual(sess.check_line('sudo -n systemctl status x'), '')
        self.assertNotEqual(sess.check_line(None), '')
        self.assertNotEqual(sess.check_line('a\x00'), '')
        self.assertNotEqual(sess.check_line('a\x7f'), '')
        self.assertNotEqual(sess.check_line('true && passwd'), '')
        self.assertEqual(sess.check_line('echo supasswd'), '')

    def test_shell_env(self):
        with mock.patch.dict(os.environ, {'POPT_GEHEIM': 'x', 'LANG': 'de_DE.UTF-8'}):
            env = sess.shell_env()
        self.assertEqual(set(env), {'PATH', 'HOME', 'TERM', 'USER', 'LANG'})
        self.assertEqual(env['TERM'], 'dumb')

    def test_start_failure_releases(self):
        cfg = {'admin_shell': True, 'admin_shell_calls': [ADMIN]}
        with mock.patch.object(sess.subprocess, 'Popen', side_effect=OSError('x')), \
                mock.patch.object(srv.host, 'is_linux', return_value=True), \
                mock.patch.object(srv.host, 'is_root', return_value=False):
            tmp = tempfile.mkdtemp()
            try:
                store = ShellKeyStore(os.path.join(tmp, 'k.json'))
                store.set_key(OWN, ADMIN, KEY)
                server = srv.ShellServer(_Admin(), cfg_getter=lambda: cfg, store=store)
                client = sig.ShellSigner(sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN), 'client')
                body = {'op': 'open'}
                c, t = client.sign(1, srv.canonical(body, ('op', 'c', 't')))
                out = []
                server.handle(dict(body, c=c, t=t.hex()), True, out.append)
            finally:
                shutil.rmtree(tmp)
        self.assertEqual(out[0]['reason'], 'shell not started')
        self.assertIsNone(srv.active_server())

    def _session(self, out_max=100):
        clock = [1000.0]
        s = sess.ShellSession('X', 600, 3600, out_max, clock=lambda: clock[0])
        return s, clock

    def test_drop_reported_once(self):
        """ A2 (R72 bug hunt): the bytes dropped over out_kb are reported in one answer, not in every one up to
        the next line; a new drop later is reported again """
        s, _clock = self._session(out_max=4)
        s._line_out, s.dropped, s._buf = 4, 10, bytearray(b'abcd')
        self.assertEqual(s.take(2), (b'ab', True, 10))
        self.assertEqual(s.take(2), (b'cd', False, 0))
        self.assertEqual(s.take(2), (b'', False, 0))
        s.dropped += 3
        self.assertEqual(s.take(2)[2], 3)

    def test_output_taken_counts_for_idle(self):
        """ A3 (KOORDINATION, D.10): output taken is activity; a poll without output is not """
        s, clock = self._session()
        clock[0] += 500
        s.take(10)                                                  # nothing: no activity
        self.assertEqual(s.last_input, 1000.0)
        s._buf = bytearray(b'x')
        s.take(10)
        self.assertEqual(s.last_input, 1500.0)
        clock[0] += 599
        s.proc = None
        self.assertEqual(s.timeouts(), '')
        clock[0] += 2
        self.assertEqual(s.timeouts(), sess.END_IDLE)

    def test_interrupt_drops_buffered_output(self):
        """ A4: ctrl-C ends what is still to send of the interrupted command; counted as dropped """
        s, _clock = self._session()
        s.proc = mock.Mock(pid=4711)
        s._buf = bytearray(b'x' * 50)
        with mock.patch.object(sess, 'group_members', return_value=[]):
            self.assertEqual(s.interrupt(), 0)
        self.assertEqual(s.buffered(), 0)
        self.assertEqual(s.take(10)[2], 50)

    def test_group_members_without_proc(self):
        """ A6: no /proc (macOS): the members come from ps; ps failing: none (fail closed, the shell not hit) """
        listing = SimpleNamespace(stdout=b'  1 1\n 200 200\n 201 200\n 202 300\n')
        with mock.patch.object(sess.os, 'listdir', side_effect=FileNotFoundError('/proc')), \
                mock.patch.object(sess.subprocess, 'run', return_value=listing):
            self.assertEqual(sess.group_members(200, exclude=200), [201])
        with mock.patch.object(sess.os, 'listdir', side_effect=FileNotFoundError('/proc')), \
                mock.patch.object(sess.subprocess, 'run', side_effect=OSError('no ps')), \
                self.assertLogs(level='WARNING'):
            self.assertEqual(sess.group_members(200, exclude=200), [])

    @unittest.skipUnless(LINUX, 'needs /bin/sh')
    def test_input_never_blocks(self):
        """ A7: a command that never reads its input: the pipe fills, write_line answers at once instead of
        blocking the receive thread (and with it close and task) """
        s = sess.ShellSession('X', 600, 3600, 1024).start()
        self.addCleanup(s.close)
        self.assertEqual(s.write_line('sleep 30'), '')
        reasons = set()
        started = time.monotonic()
        for _ in range(400):                                        # 400 x 257 B > a 64 KiB pipe
            reasons.add(s.write_line('x' * 256))
            if 'input not read' in reasons:
                break
        self.assertIn('input not read', reasons)
        self.assertLess(time.monotonic() - started, 5)

    @unittest.skipUnless(LINUX, 'needs /bin/sh')
    def test_line_over_pipe_buf_refused_whole(self):
        """ SECURITY>PRP-79 SOLL 1: PIPE_BUF 512 (macOS): 200 characters of 3-byte UTF-8 (601 bytes) are refused
        as a whole, nothing of them reaches the shell; within PIPE_BUF the line goes """
        s = sess.ShellSession('X', 600, 3600, 1024).start()
        self.addCleanup(s.close)
        with mock.patch.object(sess.os, 'fpathconf', return_value=512), \
                mock.patch.object(sess.os, 'write', wraps=os.write) as write:
            self.assertEqual(s.write_line('echo ' + '€' * 200), 'line too long')
            write.assert_not_called()
            self.assertEqual(s.write_line('echo ' + 'ä' * 200), '')        # 406 bytes: fits
        with mock.patch.object(sess.os, 'fpathconf', side_effect=OSError('no pathconf')):
            self.assertEqual(sess.pipe_buf(0), sess.PIPE_BUF_MIN)
        with mock.patch.object(sess.os, 'fpathconf', return_value=4096):
            self.assertEqual(sess.pipe_buf(0), 4096)

    @unittest.skipUnless(LINUX, 'needs /bin/sh')
    def test_part_write_ends_the_shell(self):
        """ never half a line left: a write in part ends the shell (fail closed) """
        s = sess.ShellSession('X', 600, 3600, 1024).start()
        self.addCleanup(s.close)
        with mock.patch.object(sess.os, 'write', return_value=3), self.assertLogs(level='WARNING'):
            self.assertEqual(s.write_line('echo hallo'), 'shell ended')
        self.assertEqual(s.ended, sess.END_ERROR)

    def test_close_kill_error_falls_back(self):
        s = sess.ShellSession('X', 60, 60, 100)
        s.proc = mock.Mock(pid=999999)
        with mock.patch.object(sess.os, 'killpg', side_effect=PermissionError('x')), \
                mock.patch.object(sess, 'log_throttled') as log:
            s.close()
        self.assertTrue(s.proc.kill.called and log.called)


class AdminWiringTest(unittest.TestCase):
    def setUp(self):
        isolate(self)

    def test_sub_op_needs_login(self):
        self.assertEqual(ADMIN_SUB_OP['SHELL'], srv.SUB_OP_SHELL)
        self.assertFalse(any(sub == srv.SUB_OP_SHELL for sub, _op in NO_LOGIN_OPS))

    def test_without_login_no_shell(self):
        from tests.test_prp_phase1 import _admin, _last_response
        admin, root = _admin(logged_in=False)
        admin.execute_sub_op('u', 18, b'{"op":"open"}', request_seq=5, signed=True)
        self.assertEqual(_last_response(root)['json']['reason'], 'login required')

    def test_close_shell_hooks(self):
        from prp.prp_admin.prpAdmin_handler import PRPAdminHandler
        admin = PRPAdminHandler.__new__(PRPAdminHandler)
        admin._prp_root = SimpleNamespace(uid='u')
        admin._shell = mock.Mock()
        admin.close_shell('link')
        admin._shell.close.assert_called_once_with('link')
        admin.close_shell('logout')
        admin._shell.logout.assert_called_once_with()
        admin._shell.task.side_effect = RuntimeError('x')
        admin._shell_task()                                         # never raises, shell ends
        admin._shell.close.assert_called_with('error')

    def test_only_the_admin_handler_reaches_the_shell(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        allowed = {os.path.join('prp', 'prp_admin', 'prpAdmin_handler.py'),
                   os.path.join('prp', 'prp_admin', 'prp_admin_modules', 'prpAdminMod_shell.py')}
        found = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ('tests', '.git', '__pycache__', 'prp_shell')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, root)
                with open(path, encoding='utf-8', errors='replace') as f:
                    text = f.read()
                if ('prp_shell.server' in text or 'ShellServer' in text or 'shell_server' in text) \
                        and rel not in allowed:
                    found.append(rel)
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
