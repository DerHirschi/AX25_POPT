"""
PRIO 104 K6: client side of the shell (prp/prp_shell/client.py, spec prp.md D.12/D.13) against the real server
(prp/prp_shell/server.py) - S7 (unsigned / wrongly signed answers never shown), S22 (below PRP_VER_SHELL nothing
sent), poll rules (more -> at once, else 5 s / 30 s), the facade (prp.shell_client*, CORE_ONLY, raw SHELL refused),
and the console tab's shell mode (gui/prp/admin/tab_console.py).
"""
import os
import queue
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from core.ui_port import COMMANDS, QUERIES
from core.ui_port import net_admin as na
from prp.prp_admin.prpAdmin_sig import AdminSigner
from prp.prp_shell import client as cl
from prp.prp_shell import server as srv
from prp.prp_shell.keys import ShellKeyStore
from test_prp_shell_k3 import ADMIN, KEY, LINUX, NONCE, OWN, PW_HASH, _Admin, isolate


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeAdminClient:
    """ the admin client of the admin's station: request() hands the JSON to the real server of the other end;
    its answers (also later, from the output thread) are delivered by poll() as PRPAdminClient does """

    def __init__(self, server, version='99.0.0'):
        self.server = server
        self.version = version
        self.sent = []
        self.done = queue.Queue()
        self.tamper = None              # answer -> answer (S7)
        auth = SimpleNamespace(admin_sig=AdminSigner(), _link_calls=lambda: (ADMIN, OWN, ()))
        auth.admin_sig.set_tx_key(b'k' * 32, login=(PW_HASH, NONCE))
        self._prp_root = SimpleNamespace(prp_auth=auth)

    def remote_version(self):
        return self.version

    def request(self, sub_op, args=None, label='', on_done=None, use_hash=True, **_kw):
        assert sub_op == 'SHELL' and use_hash is False
        self.sent.append(dict(args))
        job = SimpleNamespace(result=None, error='', is_final=False)

        def reply(body, _job=job):
            _job.result = self.tamper(dict(body)) if self.tamper else dict(body)
            _job.is_final = True
            self.done.put((on_done, _job))
        self.server.handle(dict(args), True, reply)
        return job

    def poll(self, wait=0.0):
        try:
            on_done, job = self.done.get(timeout=wait) if wait else self.done.get_nowait()
        except queue.Empty:
            return False
        on_done(job)
        return True


class _Base(unittest.TestCase):
    def setUp(self):
        isolate(self)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ShellKeyStore(os.path.join(self.dir, 'k.json'))
        self.store.set_key(OWN, ADMIN, KEY)
        self.cfg = {'admin_shell': True, 'admin_shell_calls': [ADMIN]}
        for name, value in (('platform_ok', True), ('is_root', False)):
            p = mock.patch.object(srv.host, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.server = srv.ShellServer(_Admin(), cfg_getter=lambda: self.cfg, store=self.store)
        self.addCleanup(self.server.close)
        self.admin = FakeAdminClient(self.server)
        self.clock = Clock()
        self.shell = cl.ShellClient(self.admin, store=self.store, clock=self.clock)

    def kinds(self, since=0):
        return [(k, t) for _n, k, t in self.shell.rows(since)['entries']]

    def answer(self, wait=10.0):
        self.assertTrue(self.admin.poll(wait))


class VersionKeyTest(_Base):
    def test_s22_below_the_version_nothing_is_sent(self):
        self.admin.version = '2.127.90'
        with mock.patch('prp.prp_const.PRP_VER_SHELL', '2.128.0'):
            self.assertTrue(self.shell.too_old())
            with self.assertRaises(ValueError) as cm:
                self.shell.send('open')
        self.assertEqual(str(cm.exception), cl.NO_CONSOLE)
        self.assertEqual(self.admin.sent, [])
        self.admin.version = ''                             # short handshake: the server decides
        self.assertFalse(self.shell.too_old())

    def test_no_key_nothing_sent(self):
        self.store.remove_key(OWN, ADMIN)
        self.assertFalse(self.shell.rows()['key_set'])
        with self.assertRaises(ValueError):
            self.shell.send('open')
        self.assertEqual(self.admin.sent, [])

    def test_ops_need_an_open_shell(self):
        for op in ('line', 'poll', 'intr', 'close'):
            with self.assertRaises(ValueError):
                self.shell.send(op, 'x')
        with self.assertRaises(ValueError):
            self.shell.send('nope')
        self.assertEqual(self.admin.sent, [])

    def test_rows_never_a_key(self):
        rows = self.shell.rows()
        self.assertEqual((rows['own'], rows['peer'], rows['key_set']), (ADMIN, OWN, True))
        self.assertNotIn(KEY.hex(), repr(rows))


@unittest.skipUnless(LINUX, 'needs /bin/sh')
class RoundTripTest(_Base):
    def open(self):
        self.shell.send('open')
        self.assertEqual(self.shell.state, cl.STATE_OPENING)
        self.answer()
        self.assertEqual(self.shell.state, cl.STATE_OPEN, self.kinds())

    def test_line_output_and_close(self):
        self.open()
        self.assertEqual(self.kinds()[-1][0], 'open')
        self.assertIn('rate', self.shell.info)
        self.shell.send('line', 'echo K6-$((40+2))')
        self.assertTrue(self.shell.rows()['busy'])
        with self.assertRaises(ValueError):
            self.shell.send('poll')                         # one line/poll at a time
        out = ''
        for _ in range(10):
            self.answer()
            out += ''.join(t for k, t in self.kinds() if k == 'out')
            if 'K6-42' in out:
                break
            self.clock.now += 6
            self.shell.tick()
        self.assertIn('K6-42', out)
        self.assertIn(('in', 'echo K6-$((40+2))'), self.kinds())
        self.shell.send('close')
        self.answer()
        self.assertEqual((self.shell.state, self.shell.end), (cl.STATE_ENDED, 'close'))
        with self.assertRaises(ValueError):
            self.shell.send('line', 'id')

    def test_s7_wrong_tag_dropped_never_shown(self):
        self.open()
        self.admin.tamper = lambda body: dict(body, d='FORGED', t='00' * 6)
        self.shell.send('line', 'echo real')
        self.answer()
        kinds = self.kinds()
        self.assertEqual(kinds[-1], ('drop', cl.DROPPED))
        self.assertNotIn('FORGED', repr(kinds))

    def test_s7_unsigned_refusal_only_the_hint(self):
        self.cfg['admin_shell_calls'] = []                  # 'call not released' is signed: shown
        self.shell.send('open')
        self.answer()
        self.assertEqual(self.kinds()[-1], ('err', 'call not released for the shell'))
        self.assertEqual(self.shell.state, cl.STATE_IDLE)
        self.cfg['admin_shell'] = False                     # 'shell off' is unsigned: dropped with the hint
        self.shell.send('open')
        self.answer()
        self.assertEqual(self.kinds()[-1], (cl.UNSIGNED, cl.DROPPED))
        self.assertNotIn('shell off', repr(self.kinds()))

    def test_answer_for_another_request_dropped(self):
        self.open()
        self.admin.tamper = lambda body: dict(body, rc=body['rc'] + 1)
        self.shell.send('intr')
        self.answer()
        self.assertEqual(self.kinds()[-1], ('drop', cl.DROPPED))

    def test_poll_rhythm(self):
        self.open()
        self.assertIsNotNone(self.shell._next_poll)         # at once after open
        self.shell.tick()
        self.assertEqual(self.admin.sent[-1]['op'], 'poll')
        self.answer()
        self.shell._schedule(more=True)
        self.assertEqual(self.shell._next_poll, self.clock.now)
        self.shell._schedule(more=False)
        self.assertEqual(self.shell._next_poll, self.clock.now + cl.POLL_S)
        self.clock.now += cl.QUIET_S + 1
        self.shell._schedule(more=False)
        self.assertEqual(self.shell._next_poll, self.clock.now + cl.POLL_SLOW_S)
        n = len(self.admin.sent)
        self.shell.tick()                                   # not due yet
        self.assertEqual(len(self.admin.sent), n)

    def test_end_by_the_server_stops_the_client(self):
        """ A1 (R72 bug hunt): 'exit' - the shell ends by itself (task() at the server), the next poll brings the
        reason; the client ends and sends nothing more (before: open, a poll every 5/30 s for ever) """
        self.open()
        self.server.session.proc.kill()
        self.server.session.proc.wait(5)
        self.server.task()
        self.assertIsNone(self.server.session)
        self.clock.now += 6
        self.shell.tick()
        self.answer()
        self.assertEqual((self.shell.state, self.shell.end), (cl.STATE_ENDED, 'exit'))
        n = len(self.admin.sent)
        for _ in range(3):
            self.clock.now += 60
            self.shell.tick()
        self.assertEqual(len(self.admin.sent), n)

    def test_signed_no_shell_of_an_older_server_ends(self):
        """ A1: a server without the end reason answers 'no shell' (signed): the client ends too """
        self.open()
        self.server.close()
        self.server._last_end = ''                          # as an older server: no reason kept
        self.clock.now += 6
        self.shell.tick()
        self.answer()
        self.assertEqual((self.shell.state, self.shell.end), (cl.STATE_ENDED, 'no shell'))

    def test_link_closed_and_new_login(self):
        self.open()
        self.admin._prp_root.prp_auth.admin_sig.set_tx_key(b'j' * 32, login=(PW_HASH, b'\x08' * 16))
        with self.assertRaises(ValueError):
            self.shell.send('line', 'id')                   # the shell belonged to the old login
        self.assertEqual(self.shell.state, cl.STATE_ENDED)
        self.shell.link_closed()
        self.assertEqual(self.shell.state, cl.STATE_ENDED)


class CleanOutputTest(unittest.TestCase):
    """ SECURITY>PRP-72 SOLL 1: control characters of the peer's output never reach the window as such """

    def test_controls_visible(self):
        text = cl.clean_output('a\r\nb\rc\td\x1b[2J\x08\x7f\x9b\u202eevil\u2066x\n')
        self.assertEqual(text, 'a\nb\nc\td\u241b[2J\\x08\\x7f\\x9b\\u202eevil\\u2066x\n')
        for ch in ('\r', '\x1b', '\x08', '\u202e', '\u2066', '\x9b'):
            self.assertNotIn(ch, text)

    def test_plain_text_and_umlauts_unchanged(self):
        self.assertEqual(cl.clean_output('Grüße ✓ ok\n'), 'Grüße ✓ ok\n')


class FacadeTest(unittest.TestCase):
    def test_registered_local_only_remote_system(self):
        """ R80 (prp.md D.11): the console client from the net only with gui.remote_system on """
        q, c = QUERIES['prp.shell_client'], COMMANDS['prp.shell_client_send']
        for entry in (q, c):
            self.assertTrue(entry.local_only)
            self.assertNotIn(entry.name, na.CORE_ONLY)
            self.assertIn(entry.name, na.REMOTE_SYSTEM)

    def test_raw_shell_request_refused(self):
        from prp import prp_ui_port_admin as pa
        with self.assertRaises(ValueError):
            pa._admin_request(None, 1, 'u', 'tok1', 'SHELL', {}, '', [], 0, False)

    def test_send_refusal_is_job_failed(self):
        from core.ui_port.jobs import JobFailed
        from prp.prp_shell import ui_port as up
        fake = mock.Mock()
        fake.send.side_effect = ValueError('busy')
        with mock.patch.object(up, '_shell_client', return_value=fake), self.assertRaises(JobFailed):
            up.shell_client_send(None, 1, 'u', 'poll', '')

    def test_output_only_secrets_masked_locally(self):
        from prp.prp_shell import ui_port as up
        fake = mock.Mock()
        fake.rows.return_value = {'entries': [[1, 'out', 'inet 192.0.2.7/24'], [2, 'in', 'ip a'],
                                              [3, 'out', 'db password=Geheim99 host=x\n']]}
        with mock.patch.object(up, '_shell_client', return_value=fake):
            rows = up.shell_client(None, 1, 'u', 0)
        self.assertEqual(rows['entries'][0][2], 'inet 192.0.2.7/24')     # coordination decision (D.12)
        self.assertEqual(rows['entries'][1][2], 'ip a')
        self.assertNotIn('Geheim99', rows['entries'][2][2])                 # counter-check: secrets stay masked
        self.assertIn('db password=', rows['entries'][2][2])


class FakeLink:
    def __init__(self, rows):
        self.st = rows
        self.sent = []
        self.keys = []

    def rows(self, since=0):
        return dict(self.st, entries=[e for e in self.st.get('entries', []) if e[0] > since])

    def send(self, op, done, line=''):
        self.sent.append((op, line))
        done(True, '')
        return True

    def set_key(self, own, peer, secret, done):
        self.keys.append((own, peer, secret))
        done(True, '', {'own': own, 'peer': peer})
        return True


class TabTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def make(self, rows):
        from gui.prp.admin import tab_console as tc
        fonts = SimpleNamespace(mono='TkFixedFont', mono_bold='TkFixedFont')
        win = SimpleNamespace(fonts=fonts)
        tab = tc.ConsoleTab(self.root, win)
        link = FakeLink(rows)
        with mock.patch.object(tc, 'ShellLink', lambda _prp: link):
            tab.set_station(SimpleNamespace(ch_id=1, uid='u', to_call_str=OWN), None)
        tab._mode.set('sh')
        tab._mode_changed()
        return tab, link

    def text(self, tab):
        return tab._sh._out.get('1.0', 'end')

    def test_open_line_and_buttons(self):
        rows = {'state': 'idle', 'own': ADMIN, 'peer': OWN, 'key_set': True, 'too_old': False, 'entries': []}
        tab, link = self.make(rows)
        pane = tab._sh
        self.assertTrue(pane._entry.instate(['disabled']))
        self.assertFalse(pane._buttons['open'].instate(['disabled']))
        pane.send('open')
        link.st.update(state='open', rate=180, entries=[[1, 'open', '10|2|16'], [2, 'out', 'hi\n'],
                                                         [3, 'drop', cl.DROPPED]])
        pane.refresh()
        self.assertFalse(pane._entry.instate(['disabled']))
        text = self.text(tab)
        self.assertIn('hi', text)
        self.assertIn('16', text)
        self.assertNotIn(cl.DROPPED + '\n' + cl.DROPPED, text)
        self.assertIn('180', pane._state_lbl.cget('text'))
        pane._var.set('ls -l')
        pane.send_line()
        self.assertEqual(link.sent[-1], ('line', 'ls -l'))
        pane._hist(-1)
        self.assertEqual(pane._var.get(), 'ls -l')

    def test_too_old_greyed(self):
        rows = {'state': 'idle', 'own': ADMIN, 'peer': OWN, 'key_set': False, 'too_old': True, 'entries': []}
        tab, _link = self.make(rows)
        self.assertTrue(tab._sh._buttons['open'].instate(['disabled']))
        from gui.prp.admin.theme import tr
        self.assertEqual(tab._sh._state_lbl.cget('text'), tr('prpa_sh_no_console'))

    def test_key_paste_checked_in_the_window(self):
        rows = {'state': 'idle', 'own': ADMIN, 'peer': OWN, 'key_set': False, 'too_old': False, 'entries': []}
        tab, link = self.make(rows)
        tab._sh._key_var.set('abc')
        self.assertFalse(tab._sh.set_key())
        self.assertEqual(link.keys, [])
        self.assertNotIn('abc', self.text(tab))
        tab._sh._key_var.set(KEY.hex())
        self.assertTrue(tab._sh.set_key())
        self.assertEqual(link.keys, [(ADMIN, OWN, KEY.hex())])
        self.assertEqual(tab._sh._key_var.get(), '')
        self.assertNotIn(KEY.hex(), self.text(tab))

    def test_output_field_keeps_the_newest_lines(self):
        from gui.prp.admin import tab_console as tc
        rows = {'state': 'open', 'own': ADMIN, 'peer': OWN, 'key_set': True, 'too_old': False, 'entries': []}
        tab, _link = self.make(rows)
        with mock.patch.object(tc, 'SHELL_LINES_MAX', 50):
            for n in range(120):
                tab._sh._write(f'line {n}')
        text = self.text(tab)
        self.assertNotIn('line 0\n', text)
        self.assertIn('line 119', text)
        self.assertLessEqual(int(tab._sh._out.index('end-1c').split('.')[0]), 51)

    def test_requests_mode_never_sends_shell(self):
        from gui.prp.admin import tab_console as tc
        self.assertIn('SHELL', tc.DANGEROUS)


if __name__ == '__main__':
    unittest.main()
