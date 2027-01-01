"""
V3 (gap report headless, KOORDINATION>PLAN-HEADLESS-18, agreed with DEV-Web WEB>PLAN-HEADLESS-2): bind address and
TLS of a web area without GUI: '--web sys|bbs on|off [--web-host HOST] [--web-tls CERT,KEY|off]'.
Stored only when web_cfg.start_problem() says the listener could start; System-Web stage A: loopback only (TLS allowed since PRIO 100 W3-1);
allow_plain, behind_proxy and allowed_hosts untouched. Example values only (RFC 5737, ports from 10093).
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_web as cw
from tests.test_core_console_access import MAIN, _run
from tests.test_core_console_web_h1 import SHOW


class FakeCfg:
    def __init__(self):
        area = {'enabled': False, 'host': '127.0.0.1', 'tls_cert': '', 'tls_key': '', 'allow_plain': False,
                'behind_proxy': False, 'allowed_hosts': []}
        self.web = {'sys': dict(area, port=10082), 'bbs': dict(area, port=10081)}
        self.stored = []

    def set_web_listener(self, area, enabled=None, port=None):
        raise AssertionError('host/tls go through set_web_cfg')

    def set_web_cfg(self, web):
        self.stored.append(web)
        self.web = json.loads(json.dumps(web))

    def get_web_cfg(self):
        return json.loads(json.dumps(self.web))

    def save_MAIN_CFG_to_file(self):
        pass

    def flush_saves(self, timeout):
        return True


class TestUnits(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cw, 'FileWatch', watch), mock.patch.object(cw, 'check_writable', return_value=''),
                  mock.patch.object(cw, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.cert = self._file('cert.pem', 0o644)
        self.key = self._file('key.pem', 0o600)

    def _file(self, name, mode):
        path = os.path.join(self.tmp, name)
        with open(path, 'w') as f:
            f.write('-----BEGIN TEST-----\n')
        os.chmod(path, mode)
        return path

    def run_web(self, cfg, *args, **kw):
        return cw.run_web(cfg, *args, out=self.out.append, login_exists=lambda: True, in_use=lambda h, p: False, **kw)

    def test_bbs_open_with_tls(self):
        cfg = FakeCfg()
        rc = self.run_web(cfg, 'bbs', 'on', port=10094, host='0.0.0.0', tls=f'{self.cert},{self.key}')
        self.assertEqual(rc, 0, self.out)
        bbs = cfg.web['bbs']
        self.assertEqual((bbs['enabled'], bbs['host'], bbs['port'], bbs['tls_cert'], bbs['tls_key']),
                         (True, '0.0.0.0', 10094, self.cert, self.key))
        self.assertEqual((bbs['allow_plain'], bbs['behind_proxy']), (False, False))
        self.assertEqual(cfg.web['sys']['host'], '127.0.0.1')                      # other area untouched
        (args, kw), = self.audit
        self.assertEqual((args, kw['host'], kw['tls'], kw['port']), (('web_bbs', 'enabled'), '0.0.0.0', True, 10094))
        self.assertNotIn(self.tmp, json.dumps(kw))                                   # no file paths in the audit
        self.assertIn('0.0.0.0:10094', self.out[0])

    def test_open_without_tls_refused(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', host='192.0.2.10'), 2)
        self.assertIn('would not start (listener outside loopback needs TLS or behind_proxy)', self.out[-1])
        self.assertEqual((cfg.stored, self.audit), ([], []))
        # switched off, the address may be prepared
        self.assertEqual(self.run_web(cfg, 'bbs', 'off', host='192.0.2.10'), 0)
        self.assertEqual(cfg.web['bbs']['host'], '192.0.2.10')

    def test_tls_off_clears_the_files(self):
        cfg = FakeCfg()
        cfg.web['bbs'].update(tls_cert=self.cert, tls_key=self.key)
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', tls='off'), 0)
        self.assertEqual((cfg.web['bbs']['tls_cert'], cfg.web['bbs']['tls_key']), ('', ''))
        self.assertFalse(self.audit[0][1]['tls'])
        self.assertTrue(os.path.exists(self.cert))                                   # files stay on the disk
        cfg.web['bbs'].update(host='0.0.0.0', tls_cert=self.cert, tls_key=self.key)
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', tls='off'), 2)               # would leave it open plain

    def test_sys_stage_a(self):
        with mock.patch.object(cw, '_sys_stage_a', return_value=True):
            for kw, text in ((dict(host='0.0.0.0'), 'loopback'), (dict(host='192.0.2.10'), 'loopback'),
                             (dict(host='0.0.0.0', tls=f'{self.cert},{self.key}'), 'loopback')):
                cfg = FakeCfg()
                with self.subTest(kw=kw):
                    self.assertEqual(self.run_web(cfg, 'sys', 'on', **kw), 2)
                    self.assertIn(text, self.out[-1])
                    self.assertEqual(cfg.stored, [])
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, 'sys', 'on', host='::1'), 0)
            self.assertEqual(cfg.web['sys']['host'], '::1')
            # PRIO 100 W3-1: stage A keeps TLS - stored as for the other areas, and taken off again
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, 'sys', 'on', tls=f'{self.cert},{self.key}'), 0, self.out)
            self.assertEqual((cfg.web['sys']['tls_cert'], cfg.web['sys']['tls_key']), (self.cert, self.key))
            self.assertEqual(self.run_web(cfg, 'sys', 'on', tls='off'), 0, self.out)
            self.assertEqual((cfg.web['sys']['tls_cert'], cfg.web['sys']['tls_key']), ('', ''))

    def test_host_stored_as_a_socket_binds_it(self):
        """ review DEV-Web MUSS: '[::1]' would be stored with brackets and never bind """
        for given, stored in (('[::1]', '::1'), ('[2001:db8::1]', '2001:db8::1'), ('LocalHost', 'localhost'),
                              ('2001:DB8:0::1', '2001:db8::1'), (' 192.0.2.10 ', '192.0.2.10')):
            cfg = FakeCfg()
            with self.subTest(given=given):
                self.assertEqual(self.run_web(cfg, 'bbs', 'off', host=given), 0, self.out)
                self.assertEqual(cfg.web['bbs']['host'], stored)
                import socket
                if ':' in stored and socket.has_ipv6:
                    socket.getaddrinfo(stored, 0, socket.AF_INET6)      # resolvable as it is stored
        with mock.patch.object(cw, '_sys_stage_a', return_value=True):
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, 'sys', 'on', host='[::1]'), 0)
            self.assertEqual(cfg.web['sys']['host'], '::1')

    def test_sys_stage_a_same_loopback_rule_as_the_web_server(self):
        """ bug hunt 22.12.: the console took 'localhost' for stage A and stored it, web.service refuses it at the
        start (only a loopback IP literal: the name resolves through the hosts file) - System-Web stayed off.
        Every host the console accepts for stage A must start, every other is refused before it is stored. """
        from web import service
        with mock.patch.object(cw, '_sys_stage_a', return_value=True):
            for host in ('localhost', 'LocalHost', '0.0.0.0', '::', '::ffff:0.0.0.0', '127.0.0.1.nip.io'):
                cfg = FakeCfg()
                with self.subTest(host=host):
                    self.assertEqual(self.run_web(cfg, 'sys', 'on', host=host), 2, self.out)
                    self.assertEqual(cfg.stored, [])
            for host in ('127.0.0.1', '127.0.0.2', '::1', '[::1]'):
                cfg = FakeCfg()
                with self.subTest(host=host):
                    self.assertEqual(self.run_web(cfg, 'sys', 'on', host=host), 0, self.out)
                    self.assertTrue(service._is_loopback(cfg.web['sys']['host']), host)      # the server starts it

    def test_behind_proxy_noted(self):
        cfg = FakeCfg()
        cfg.web['bbs']['behind_proxy'] = True
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', host='192.0.2.10'), 0)
        self.assertTrue(any('trusted_proxies' in line for line in self.out), self.out)

    def test_bad_values(self):
        cases = ((dict(host='popt.example'), 'no IP address'), (dict(host='1.2.3'), 'no IP address'),
                 (dict(tls='only-one.pem'), 'CERT,KEY'), (dict(tls=f'{self.cert},'), 'CERT,KEY'),
                 (dict(tls=f'{self.cert},{self.tmp}/none.pem'), 'key file not found'))
        for kw, text in cases:
            cfg = FakeCfg()
            with self.subTest(kw=kw):
                self.assertEqual(self.run_web(cfg, 'bbs', 'on', **kw), 2)
                self.assertIn(text, self.out[-1])
                self.assertIn('nothing changed', self.out[-1])
                self.assertEqual(cfg.stored, [])

    def test_key_readable_by_others_noted(self):
        os.chmod(self.key, 0o644)
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', host='0.0.0.0', tls=f'{self.cert},{self.key}'), 0)
        self.assertTrue(any('chmod 600' in line for line in self.out), self.out)

    def test_tls_folder_anyone_may_write_noted(self):
        """ review DEV-Security NIT: a folder anyone may write to without the sticky bit """
        folder = os.path.join(self.tmp, 'open')
        os.makedirs(folder)
        cert, key = os.path.join(folder, 'c.pem'), os.path.join(folder, 'k.pem')
        for path in (cert, key):
            with open(path, 'w') as f:
                f.write('x')
            os.chmod(path, 0o600)
        os.chmod(folder, 0o777)
        self.assertEqual(len(cw.tls_folder_notes((cert, key))), 1)
        # one folder by two names (macOS: /var is a link to /private/var): still one note
        alias = os.path.join(self.tmp, 'alias')
        os.symlink(folder, alias)
        self.assertEqual(len(cw.tls_folder_notes((os.path.join(alias, 'c.pem'), cert, key))), 1)
        # counter check: a link into another open folder is a second folder, a second note
        other = os.path.join(self.tmp, 'open2')
        os.makedirs(other)
        os.chmod(other, 0o777)
        os.symlink(cert, os.path.join(other, 'c.pem'))
        self.assertEqual(len(cw.tls_folder_notes((os.path.join(other, 'c.pem'), key))), 2)
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', host='0.0.0.0', tls=f'{cert},{key}'), 0)
        self.assertTrue(any('could be swapped' in line for line in self.out), self.out)
        os.chmod(folder, 0o1777)                                                     # sticky bit: fine
        self.assertEqual(cw.tls_folder_notes((cert, key)), [])
        os.chmod(folder, 0o755)
        self.assertEqual(cw.tls_folder_notes((cert, key)), [])
        self.assertEqual(cw.tls_folder_notes((cert, key), name='nt'), [])

    def test_relative_tls_paths_made_absolute(self):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            # the code takes abspath (no realpath); getcwd gives the real folder - on macOS /private/var for /var
            got = cw.parse_tls('cert.pem, key.pem')
            self.assertTrue(all(os.path.isabs(p) for p in got), got)
            self.assertEqual(tuple(os.path.realpath(p) for p in got),
                             (os.path.realpath(self.cert), os.path.realpath(self.key)))
        finally:
            os.chdir(cwd)

    def test_stage_a_from_the_web_server(self):
        from web.service import SYS_STAGE_A
        self.assertEqual(cw._sys_stage_a(), bool(SYS_STAGE_A))


class TestOptions(unittest.TestCase):
    def test_only_with_web(self):
        import io
        import PoPT
        for argv in (['--web-host', '0.0.0.0'], ['--web-tls', 'off'], ['--add-port', 'x', '--web-host', '::1']):
            err = io.StringIO()
            with self.subTest(argv=argv), mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:
                PoPT.parse_args(argv)
            self.assertEqual(cm.exception.code, 2)
            self.assertIn('only goes with --web', err.getvalue())
        args = PoPT.parse_args(['--web', 'bbs', 'on', '--web-host', '::1', '--web-tls', 'off'])
        self.assertEqual((args.web_host, args.web_tls), ('::1', 'off'))
        self.assertTrue(PoPT.has_console_tool(args))


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('WEB ')][0]
        return json.loads(line[4:])

    def test_bbs_host_and_tls(self):
        cert, key = os.path.join(self.dir, 'c.pem'), os.path.join(self.dir, 'k.pem')
        for path in (cert, key):
            with open(path, 'w') as f:
                f.write('x')
            os.chmod(path, 0o600)
        before = self.show()
        res = _run(MAIN, self.dir, ['--web', 'bbs', 'on', '--web-host', '0.0.0.0', '--web-port', '10096'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)                 # no TLS: refused
        self.assertEqual(self.show(), before)
        res = _run(MAIN, self.dir, ['--web', 'bbs', 'on', '--web-host', '0.0.0.0', '--web-port', '10096',
                                    '--web-tls', f'{cert},{key}'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        after = self.show()['bbs']
        self.assertEqual((after['enabled'], after['host'], after['port'], after['tls_cert']),
                         (True, '0.0.0.0', 10096, cert))
        self.assertEqual((after['allow_plain'], after['allowed_hosts']),
                         (before['bbs']['allow_plain'], before['bbs']['allowed_hosts']))
        res = _run(MAIN, self.dir, ['--web', 'sys', 'on', '--web-host', '0.0.0.0'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(self.show()['sys'], before['sys'])
        res = _run(MAIN, self.dir, ['--web-host', '::1'])                             # without --web
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
