"""
Testwache PRIO 104 K6 (KOORDINATION): blind tests of the console client against prp.md D.4, D.12, D.13 - the real
ShellClient against the real ShellServer (with /bin/sh), joined by a false admin channel: open / line / poll from
the client's view, answers only with a valid tag for this request (forged, replayed, of another request, unsigned:
dropped, never shown), 3 bad answers end it, a new login, Ctrl-C / close / link gone, control characters in the
output, the password never kept, mixed operation (peer below PRP_VER_SHELL: nothing sent; an old server: NACK).
Server harness of DEV-PRP's test_prp_shell_k3. Calls MD<n>xxx. Linux only.
"""
import cli  # noqa: F401
import copy
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from prp.prp_shell import client as cl
from prp.prp_shell.keys import ShellKeyStore
from tests import test_prp_shell_k3 as k3


class Sig:
    def __init__(self, login):
        self.login = login

    def shell_login(self, side):
        return self.login


class Channel:
    """ the PRP admin client of the console's side: request() goes to the server's handle(); on_done with the
        answer, as PRPAdminClient.poll() would deliver it. tamper(body) may change an answer on its way """

    def __init__(self, server, own, peer, store, login, version='99.0.0'):
        self.server = server
        self.version = version
        self.sent = []
        self.tamper = None
        self.nack = False
        self.got = threading.Event()
        self.answers = []
        auth = SimpleNamespace(_link_calls=lambda: (own, peer, ()), admin_sig=Sig(login))
        self._prp_root = SimpleNamespace(prp_auth=auth)

    def remote_version(self):
        return self.version

    def request(self, sub, data, label='', on_done=None, use_hash=False):
        self.sent.append((sub, copy.deepcopy(data)))

        def reply(body):
            body = copy.deepcopy(body)
            if self.tamper is not None:
                body = self.tamper(body)
            self.answers.append(body)
            on_done(SimpleNamespace(result=body, error=''))
            self.got.set()
        if self.nack:
            reply({'nack': True})
            return
        self.server.handle(dict(data), True, reply)


@unittest.skipUnless(k3.LINUX, 'a real /bin/sh')
class Client(k3._Base):
    def setUp(self):
        super().setUp()
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, True))
        self.cstore = ShellKeyStore(os.path.join(d, 'c.json'))
        self.cstore.set_key(k3.ADMIN, k3.OWN, k3.KEY)
        self.ch = Channel(self.server, k3.ADMIN, k3.OWN, self.cstore, (k3.PW_HASH, k3.NONCE))
        self.sh = cl.ShellClient(self.ch, store=self.cstore)

    def do(self, op, line=''):
        self.ch.got.clear()
        self.sh.send(op, line)
        self.assertTrue(self.ch.got.wait(10), op)
        return self.ch.answers[-1]

    def kinds(self):
        return [(k, t) for _n, k, t in self.sh.rows()['entries']]

    def opened(self):
        self.do('open')
        self.assertEqual(self.sh.state, cl.STATE_OPEN, self.kinds())

    def output_of(self, line, want, tries=20):
        self.do('line', line)
        for _ in range(tries):
            if any(k == 'out' and want in t for k, t in self.kinds()):
                return True
            if not self.sh._busy:
                self.do('poll')
            time.sleep(0.1)
        return False

    # -------------------------------------------------- flow
    def test_open_line_output(self):
        self.opened()
        self.assertTrue(self.output_of('echo tw-hallo', 'tw-hallo'), self.kinds())
        self.assertIn(('in', 'echo tw-hallo'), self.kinds())

    def test_requests_are_signed_and_counted(self):
        self.opened()
        self.do('poll')
        counters = [d['c'] for _s, d in self.ch.sent]
        self.assertEqual(counters, sorted(set(counters)))
        self.assertTrue(all(s == 'SHELL' and len(d['t']) == 12 for s, d in self.ch.sent))

    # -------------------------------------------------- answers
    def test_forged_answer_dropped_not_shown(self):
        self.opened()
        self.ch.tamper = lambda b: dict(b, d='rm -rf / done') if 'd' in b else b
        self.do('line', 'echo tw-echt')
        time.sleep(0.3)
        texts = [t for k, t in self.kinds() if k == 'out']
        self.assertFalse(any('rm -rf' in t for t in texts), texts)
        self.assertIn(('drop', cl.DROPPED), self.kinds())

    def test_replayed_answer_dropped(self):
        self.opened()
        self.do('poll')
        old = copy.deepcopy(self.ch.answers[-1])
        n = len(self.kinds())
        self.ch.tamper = lambda b: old
        self.do('poll')
        new = self.kinds()[n:]
        self.assertIn(('drop', cl.DROPPED), new)

    def test_answer_of_another_request_dropped(self):
        self.opened()
        self.ch.tamper = lambda b: dict(b, rc=(b.get('rc') or 0) + 1)
        self.do('poll')
        self.assertIn(('drop', cl.DROPPED), self.kinds())

    def test_unsigned_refusal_only_a_local_hint(self):
        self.opened()
        self.ch.tamper = lambda b: {'status': 'error', 'reason': 'evil text from the air'}
        self.do('poll')
        rows = self.kinds()
        self.assertIn((cl.UNSIGNED, cl.DROPPED), rows)
        self.assertFalse(any('evil text' in str(t) for _k, t in rows))

    def test_three_bad_answers_end(self):
        self.opened()
        self.ch.tamper = lambda b: dict(b, t='00' * 6)
        for _ in range(3):
            if self.sh.state != cl.STATE_OPEN:
                break
            self.do('poll')
        self.assertEqual((self.sh.state, self.sh.end), (cl.STATE_ENDED, 'signature'))
        with self.assertRaises(ValueError):
            self.sh.send('poll')

    # -------------------------------------------------- login, abort
    def test_new_login_ends_and_reopens(self):
        self.opened()
        new = (k3.PW_HASH, os.urandom(16))
        self.ch._prp_root.prp_auth.admin_sig.login = new
        self.admin.prp_root.prp_auth.admin_sig.set_rx_key(b'k' * 32, login=new)
        with self.assertRaises(ValueError):
            self.sh.send('line', 'echo x')
        self.assertEqual((self.sh.state, self.sh.end), (cl.STATE_ENDED, 'logout'))
        self.server.close()
        self.do('open')
        self.assertEqual(self.sh.state, cl.STATE_OPEN, self.kinds())

    def test_ctrl_c_close_link(self):
        self.opened()
        ans = self.do('intr')
        self.assertEqual(ans.get('status'), 'ok', ans)
        self.assertTrue(any(k == 'intr' for k, _t in self.kinds()))
        self.do('close')
        self.assertEqual((self.sh.state, self.sh.end), (cl.STATE_ENDED, 'close'))
        self.assertIsNone(self.server.session)
        self.do('open')
        self.sh.link_closed()
        self.assertEqual((self.sh.state, self.sh.end), (cl.STATE_ENDED, 'link closed'))
        with self.assertRaises(ValueError):
            self.sh.send('line', 'echo x')

    def test_line_rules_before_sending(self):
        self.opened()
        n = len(self.ch.sent)
        with self.assertRaises(ValueError):
            self.sh.send('line', 'x' * 257)
        self.assertEqual(len(self.ch.sent), n, 'nothing sent')
        self.sh.state = cl.STATE_IDLE
        with self.assertRaises(ValueError):
            self.sh.send('line', 'echo x')

    # -------------------------------------------------- output, secrets
    def test_control_characters_in_the_output(self):
        """ D.1 no terminal: escape sequences of a program must not reach the window as such """
        from prp.prp_shell import ui_port
        self.opened()
        self.assertTrue(self.output_of("printf 'A\\033[2J\\033]0;x\\007B\\bC\\n'", 'A'), self.kinds())
        with mock.patch.object(ui_port, '_shell_client', return_value=self.sh):
            rows = ui_port.shell_client(None, 1, 'u', 0)
        out = ''.join(t for _n, k, t in rows['entries'] if k == 'out')
        bad = sorted({hex(ord(ch)) for ch in out if ord(ch) < 32 and ch not in '\n\t' or ord(ch) == 127})
        self.assertEqual(bad, [], f'control characters reach the window: {out!r}')

    def test_password_never_kept(self):
        """ the plain password nowhere in the client's state, neither password nor H in the key file """
        self.opened()
        self.do('poll')

        def walk(obj, seen, depth=0):
            if id(obj) in seen or depth > 6:
                return
            seen.add(id(obj))
            if isinstance(obj, (bytes, bytearray)):
                self.assertNotIn(k3.PW.encode(), bytes(obj))     # H = SHA256(pw) is login material in memory (D.3)
                return
            if isinstance(obj, str):
                self.assertNotIn(k3.PW, obj)
                return
            if isinstance(obj, dict):
                for v in obj.values():
                    walk(v, seen, depth + 1)
            elif isinstance(obj, (list, tuple, set)) or obj.__class__.__name__ == 'deque':
                for v in obj:
                    walk(v, seen, depth + 1)
            elif hasattr(obj, '__dict__') and obj.__class__.__module__.startswith('prp.'):
                walk(vars(obj), seen, depth + 1)
        state = {k: v for k, v in vars(self.sh).items() if k not in ('_client', '_store')}
        walk(state, set())
        with open(self.cstore._path if hasattr(self.cstore, '_path') else os.devnull, 'rb') as f:
            raw = f.read()
        self.assertNotIn(k3.PW.encode(), raw)
        self.assertNotIn(k3.PW_HASH.hex().encode(), raw)

    # -------------------------------------------------- mixed operation
    def test_old_peer_nothing_sent(self):
        for ver in ('2.127.88', '98.9.9'):
            with self.subTest(ver=ver):
                self.ch.version = ver
                n = len(self.ch.sent)
                with self.assertRaises(ValueError) as cm:
                    self.sh.send('open')
                self.assertEqual(str(cm.exception), cl.NO_CONSOLE)
                self.assertEqual(len(self.ch.sent), n)
                self.assertTrue(self.sh.rows()['too_old'])

    def test_version_unknown_server_decides_old_server_nack(self):
        self.ch.version = None
        self.ch.nack = True
        self.do('open')
        self.assertEqual(self.sh.state, cl.STATE_IDLE)
        self.assertIn(('err', cl.NO_CONSOLE), self.kinds())
        self.ch.nack = False
        self.do('open')
        self.assertEqual(self.sh.state, cl.STATE_OPEN)


if __name__ == '__main__':
    unittest.main()
