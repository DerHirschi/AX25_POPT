"""
PRIO 104 K8: mixed operation (spec prp.md D.13) - an older server answers sub-op 18 with NACK and the client shows
"the peer has no console"; below PRP_VER_SHELL the client sends nothing; every other sub-op keeps its code on the
wire; the help topic HELP PRP SHELL exists in every language.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp.prp_admin.admin_const import ADMIN_SUB_OP
from prp.prp_shell import client as cl
from test_prp_shell_k6 import FakeAdminClient, _Base

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BEFORE = {'GET_CONFIG': 0, 'SET_CONFIG': 1, 'GET_USERDB': 2, 'SET_USERDB': 3, 'GET_STATS': 4, 'CLEAR_STATS': 5,
          'GET_LOGS': 6, 'CLEAR_LOGS': 7, 'DISCONNECT_ALL': 8, 'RESTART_POPT': 9, 'REBOOT': 10, 'SHUTDOWN': 11,
          'FILE_DOWNLOAD': 12, 'FILE_CHUNK_REQ': 13, 'SYS_INFO': 14, 'PING': 15, 'RUN_COMMAND': 16, 'CANCEL': 17}
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')


class OldServer(FakeAdminClient):
    """ a station before PRIO 104: it has no sub-op 18 and answers NACK """

    def request(self, sub_op, args=None, label='', on_done=None, use_hash=True, **_kw):
        self.sent.append(dict(args))
        job = SimpleNamespace(result={'status': 'error', 'nack': True}, error='', is_final=True)
        self.done.put((on_done, job))
        return job


class MixedTest(_Base):
    def test_old_server_nack_no_console(self):
        old = OldServer(self.server, version='')            # short handshake: no version, so it is asked
        shell = cl.ShellClient(old, store=self.store, clock=self.clock)
        shell.send('open')
        self.assertTrue(old.poll(1))
        self.assertEqual(shell.state, cl.STATE_IDLE)
        self.assertEqual([k for _n, k, t in shell.rows()['entries']], ['err'])
        self.assertEqual(shell.rows()['entries'][-1][2], cl.NO_CONSOLE)

    def test_known_old_version_never_asked(self):
        old = OldServer(self.server, version='2.127.90')
        shell = cl.ShellClient(old, store=self.store, clock=self.clock)
        with self.assertRaises(ValueError):
            shell.send('open')
        self.assertEqual(old.sent, [])

    def test_placeholder_until_the_ver(self):
        from prp.prp_const import PRP_VER_SHELL
        self.assertEqual(PRP_VER_SHELL, '99.0.0')           # the coordination sets it with the VER (D.13)

    def test_new_peer_asked(self):
        with mock.patch('prp.prp_const.PRP_VER_SHELL', '2.127.90'):
            self.admin.version = '2.127.90'
            self.assertFalse(self.shell.too_old())


class WireTest(unittest.TestCase):
    def test_other_sub_ops_unchanged(self):
        self.assertEqual({k: v for k, v in ADMIN_SUB_OP.items() if k != 'SHELL'}, BEFORE)
        self.assertEqual(ADMIN_SUB_OP['SHELL'], 18)


class HelpTest(unittest.TestCase):
    def test_help_prp_shell_every_language(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                path = os.path.join(ROOT, 'data', 'help', lang, 'topics', 'prp.txt')
                with open(path, encoding='utf-8') as f:
                    lines = f.read().split('\n')
                self.assertIn('@sub SHELL', lines)
                self.assertTrue(all(len(line) <= 79 for line in lines))


if __name__ == '__main__':
    unittest.main()
