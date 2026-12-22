"""
Audit P11 (KOORDINATION>TELNET-25): on Windows SO_REUSEADDR lets a second socket bind a port that is in use, without
an error - two PoPT listeners (or PoPT and another program) on one port, connections land at random. Every TCP
listener now calls fnc.socket_fnc.set_listen_reuse: SO_EXCLUSIVEADDRUSE on Windows, SO_REUSEADDR elsewhere.

Windows is simulated (sys.platform 'win32', fcntl missing, the constant patched in): the tests run on Linux.
Example values only: loopback, ports chosen by the OS.
"""
import os
import socket
import sys
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from fnc import socket_fnc
from fnc.socket_fnc import set_listen_reuse

WIN_EXCLUSIVE = -5          # value of SO_EXCLUSIVEADDRUSE on Windows (~SO_REUSEADDR)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(socket_fnc.__file__)))
LISTENERS = ('ax25/ax25_ports/telnet/telnet_server.py', 'ax25/ax25_ports/tnc_emu/transport.py',
             'ax25aprs/aprs_server.py', 'cli/converse_tcp.py', 'core/pipe/backends/tcp_server.py', 'web/server.py')


class FakeSock:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def setsockopt(self, level, option, value):
        if self.fail:
            raise OSError('not supported')
        self.calls.append((level, option, value))


def windows():
    """ Windows as far as the helper can see: platform, no fcntl, the Windows-only constant. """
    return [mock.patch.object(socket_fnc.sys, 'platform', 'win32'),
            mock.patch.dict(sys.modules, {'fcntl': None}),
            mock.patch.object(socket, 'SO_EXCLUSIVEADDRUSE', WIN_EXCLUSIVE, create=True)]


class TestHelper(unittest.TestCase):
    def test_linux_and_macos_reuseaddr(self):
        for platform in ('linux', 'darwin'):
            with self.subTest(platform=platform), mock.patch.object(socket_fnc.sys, 'platform', platform):
                s = FakeSock()
                self.assertEqual(set_listen_reuse(s), 'SO_REUSEADDR')
                self.assertEqual(s.calls, [(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)])

    def test_windows_exclusive_never_reuseaddr(self):
        patches = windows()
        for p in patches:
            p.start()
        try:
            s = FakeSock()
            self.assertEqual(set_listen_reuse(s), 'SO_EXCLUSIVEADDRUSE')
            self.assertEqual(s.calls, [(socket.SOL_SOCKET, WIN_EXCLUSIVE, 1)])
            self.assertNotIn(socket.SO_REUSEADDR, [c[1] for c in s.calls])
        finally:
            for p in reversed(patches):
                p.stop()

    def test_windows_without_the_constant_sets_nothing(self):
        with mock.patch.object(socket_fnc.sys, 'platform', 'win32'), mock.patch.dict(sys.modules, {'fcntl': None}):
            had = hasattr(socket, 'SO_EXCLUSIVEADDRUSE')
            if had:
                self.skipTest('real Windows constant present')
            s = FakeSock()
            self.assertEqual(set_listen_reuse(s), '')
            self.assertEqual(s.calls, [])                    # no fallback to REUSEADDR

    def test_error_is_logged_not_raised(self):
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(set_listen_reuse(FakeSock(fail=True)), '')

    def test_real_socket_linux_second_listener_fails(self):
        if sys.platform == 'win32':
            self.skipTest('Linux/macOS behaviour')
        a = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        b = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            set_listen_reuse(a)
            a.bind(('127.0.0.1', 0))
            a.listen(1)
            self.assertEqual(a.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 1)
            set_listen_reuse(b)
            with self.assertRaises(OSError):
                b.bind(a.getsockname())                       # a port in use is reported
        finally:
            a.close()
            b.close()


class TestEveryListenerUsesTheHelper(unittest.TestCase):
    def test_no_listener_sets_reuseaddr_itself(self):
        found = []
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in ('tests', '.git', '__pycache__', 'data')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
                if rel == 'fnc/socket_fnc.py':
                    continue
                with open(path, encoding='utf-8', errors='replace') as f:
                    for n, line in enumerate(f, 1):
                        code = line.split('#', 1)[0]
                        if 'SO_REUSEADDR' in code or 'allow_reuse_address = True' in code:
                            found.append(f'{rel}:{n}')
        self.assertEqual(found, [], 'set_listen_reuse() instead (Windows: SO_EXCLUSIVEADDRUSE)')

    def test_each_listener_calls_the_helper(self):
        for rel in LISTENERS:
            with self.subTest(rel), open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                self.assertIn('set_listen_reuse(', f.read())

    def test_web_server_bind_uses_the_helper_on_windows(self):
        from web.server import AreaHTTPServer
        server = AreaHTTPServer.__new__(AreaHTTPServer)
        server.socket = FakeSock()
        server.server_address = ('127.0.0.1', 0)
        patches = windows()
        for p in patches:
            p.start()
        try:
            with mock.patch('http.server.HTTPServer.server_bind') as base_bind:
                server.server_bind()
            base_bind.assert_called_once()
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertFalse(AreaHTTPServer.allow_reuse_address)
        self.assertEqual(server.socket.calls, [(socket.SOL_SOCKET, WIN_EXCLUSIVE, 1)])


if __name__ == '__main__':
    unittest.main()
