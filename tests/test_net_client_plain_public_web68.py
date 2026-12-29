"""
KOORDINATION>WEB-68 (the user's decision 29.12.): the remote GUI may connect without TLS to a public address too,
after a warning (the dialog of DEV-GUI-2, cancel possible, remembered per target). The client side:
plain_is_public (warn?), NetClient(plain_public_ok=True) (only then plain to a public address), PlainConsent (the
remembered targets, 0600, no password, no resolved address). Addresses RFC 5737 / RFC 1918, port 10093.
"""
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from core.ui_port.net import client as nc

PORT = 10093
PUBLIC, LAN = '203.0.113.5', '10.0.0.5'


class Warn(unittest.TestCase):
    def test_public_warns_private_not(self):
        for host, public in ((PUBLIC, True), ('198.51.100.7', True), ('100.64.0.1', True), (LAN, False),
                             ('127.0.0.1', False), ('[::1]', False)):
            with self.subTest(host=host):
                self.assertIs(nc.plain_is_public(host, PORT), public)

    def test_a_name_with_one_public_address_warns(self):
        infos = [(2, 1, 6, '', (LAN, PORT)), (2, 1, 6, '', (PUBLIC, PORT))]
        with mock.patch('socket.getaddrinfo', return_value=infos):
            self.assertTrue(nc.plain_is_public('bbs.example', PORT))

    def test_unresolvable_or_broken_warns(self):
        self.assertTrue(nc.plain_is_public('not a host name!', PORT))
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            self.assertTrue(nc.plain_is_public(LAN, PORT))


class Confirmed(unittest.TestCase):
    def test_plain_address_with_public_ok(self):
        self.assertIsNone(nc.plain_address(PUBLIC, PORT))
        self.assertEqual(nc.plain_address(PUBLIC, PORT, public_ok=True), PUBLIC)
        self.assertIsNone(nc.plain_address(PUBLIC, PORT, public_ok=1))         # only exactly True
        self.assertIsNone(nc.plain_address('not a host name!', PORT, public_ok=True))

    def test_login_goes_out_after_the_warning(self):
        client = nc.NetClient(PUBLIC, PORT, tls=False, plain_public_ok=True)
        with mock.patch('socket.create_connection', side_effect=ConnectionRefusedError('nobody there')) as cc:
            info, error = client._login_steps(0, 'MD1ABC', 'pw')
        self.assertEqual(cc.call_args[0][0], (PUBLIC, PORT))
        self.assertTrue(error.startswith('NoConnection'), error)

    def test_refusal_keeps_the_gui_marker(self):
        """ connect_model.error_kind reads 'without TLS only' (REFUSED_KINDS) - the refusal says it still """
        from gui.remote_connect import connect_model as cm
        info, error = nc.NetClient(PUBLIC, PORT, tls=False)._login_steps(0, 'MD1ABC', 'pw')
        self.assertEqual(cm.error_kind(error), 'refused_plain')

    def test_default_is_no(self):
        self.assertFalse(nc.NetClient(PUBLIC, PORT, tls=False).plain_public_ok)
        self.assertFalse(nc.NetClient(PUBLIC, PORT, tls=False, plain_public_ok='yes').plain_public_ok)


class Consent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'plain_ok.json')
        self.store = nc.PlainConsent(self.path)

    def test_remember_and_forget(self):
        self.assertFalse(self.store.known(PUBLIC, PORT))
        self.assertTrue(self.store.remember(PUBLIC, PORT))
        self.assertTrue(self.store.known(PUBLIC, PORT))
        self.assertFalse(self.store.known(PUBLIC, PORT + 1))          # per target: host and port
        self.assertTrue(nc.PlainConsent(self.path).known(PUBLIC, PORT))    # stored
        self.assertTrue(self.store.forget(PUBLIC, PORT))
        self.assertFalse(self.store.known(PUBLIC, PORT))

    def test_key_as_typed(self):
        self.store.remember('BBS.Example', PORT)
        self.assertTrue(self.store.known('bbs.example', PORT))
        self.store.remember('[2001:db8::5]', PORT)
        self.assertTrue(self.store.known('2001:db8::5', PORT))
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), ['bbs.example:10093', '2001:db8::5:10093'])

    def test_file_0600(self):
        self.store.remember(PUBLIC, PORT)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_a_planted_tmp_file_is_not_used(self):
        """ KANN 1: a file at the old fixed name path + '.tmp' with other rights neither is written nor decides """
        planted = self.path + '.tmp'
        with open(planted, 'w', encoding='utf-8') as f:
            f.write('x')
        os.chmod(planted, 0o644)
        self.store.remember(PUBLIC, PORT)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        with open(planted, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'x')
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ['plain_ok.json', 'plain_ok.json.tmp'])

    def test_broken_file_remembers_nothing(self):
        for text in ('{', '{"a": 1}', '[1, 2]'):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(text)
            self.assertFalse(self.store.known(PUBLIC, PORT), text)
        self.assertTrue(self.store.remember(PUBLIC, PORT))

    def test_bounded(self):
        for i in range(nc.PlainConsent.MAX + 5):
            self.store.remember(f'host{i}.example', PORT)
        with open(self.path, encoding='utf-8') as f:
            keys = json.load(f)
        self.assertEqual(len(keys), nc.PlainConsent.MAX)
        self.assertIn(f'host{nc.PlainConsent.MAX + 4}.example:{PORT}', keys)    # the newest stay

    def test_not_writable(self):
        store = nc.PlainConsent(os.path.join(self.path, 'no', 'dir.json'))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(store.remember(PUBLIC, PORT))


if __name__ == '__main__':
    unittest.main()
